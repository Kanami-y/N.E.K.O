"""Bounded client for the control center's newline-delimited JSON pipe."""

from __future__ import annotations

import asyncio
import ctypes
import json
import os
import socket
import stat
import time
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any, Protocol

from .manager import current_platform

DEFAULT_PIPE_NAMES = (
    r"\\.\pipe\NekoControlCenter.Native.Settings.v1",
    r"\\.\pipe\LyricIsland.Native.Settings.v1",
)
UNIX_SOCKET_NAME = "neko-control-center.sock"
MAX_UNIX_SOCKET_PATH_BYTES = 103
MAX_REQUEST_BYTES = 16 * 1024
MAX_RESPONSE_BYTES = 1024 * 1024
LEGACY_PROTOCOL = "legacy-windows-v1"
TAURI_PROTOCOL = "tauri-v1"
KNOWN_PROTOCOLS = frozenset({LEGACY_PROTOCOL, TAURI_PROTOCOL})
PROTOCOL_COMMANDS = {
    LEGACY_PROTOCOL: frozenset({"state", "settings", "moduleRefresh", "checkUpdate"}),
    TAURI_PROTOCOL: frozenset(
        {
            "get_state",
            "get_capabilities",
            "show_main_window",
            "check_updates",
        }
    ),
}


class PipeError(Exception):
    """A pipe failure with a stable, non-sensitive error code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class PipeTransport(Protocol):
    """Small injectable transport seam used by tests and Windows."""

    def wait_and_open(self, path: str, timeout_seconds: float) -> int: ...

    def write(self, fd: int, data: bytes) -> int: ...

    def peek(self, fd: int) -> int: ...

    def read(self, fd: int, size: int) -> bytes: ...

    def close(self, fd: int) -> None: ...


class WindowsPipeTransport:
    """Named-pipe transport built only from the Python standard library."""

    def __init__(self) -> None:
        if os.name != "nt":
            raise RuntimeError("Windows named pipes are only available on Windows")
        import msvcrt

        self._msvcrt = msvcrt
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._kernel32.WaitNamedPipeW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32]
        self._kernel32.WaitNamedPipeW.restype = ctypes.c_int
        self._kernel32.PeekNamedPipe.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        self._kernel32.PeekNamedPipe.restype = ctypes.c_int

    @staticmethod
    def _windows_error_code(error: int) -> str:
        if error in {2, 3}:
            return "pipe_not_found"
        if error in {231, 536}:
            return "pipe_busy"
        if error == 121:
            return "pipe_timeout"
        if error in {109, 233, 232}:
            return "pipe_disconnected"
        return "pipe_unavailable"

    def wait_and_open(self, path: str, timeout_seconds: float) -> int:
        timeout_ms = max(1, int(timeout_seconds * 1000))
        if not self._kernel32.WaitNamedPipeW(path, timeout_ms):
            raise PipeError(self._windows_error_code(ctypes.get_last_error()))
        flags = os.O_RDWR | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0)
        try:
            return os.open(path, flags)
        except OSError as exc:
            raise PipeError(self._windows_error_code(getattr(exc, "winerror", 0))) from exc

    def write(self, fd: int, data: bytes) -> int:
        try:
            return os.write(fd, data)
        except OSError as exc:
            raise PipeError(self._windows_error_code(getattr(exc, "winerror", 0))) from exc

    def peek(self, fd: int) -> int:
        available = ctypes.c_ulong()
        handle = self._msvcrt.get_osfhandle(fd)
        if not self._kernel32.PeekNamedPipe(handle, None, 0, None, ctypes.byref(available), None):
            raise PipeError(self._windows_error_code(ctypes.get_last_error()))
        return int(available.value)

    def read(self, fd: int, size: int) -> bytes:
        try:
            return os.read(fd, size)
        except OSError as exc:
            raise PipeError(self._windows_error_code(getattr(exc, "winerror", 0))) from exc

    def close(self, fd: int) -> None:
        os.close(fd)


def default_pipe_candidates(*, env: dict[str, str] | None = None, platform_name: str | None = None) -> tuple[str, ...]:
    """Select the OS-local IPC endpoint without importing Windows-only modules."""

    name = current_platform() if platform_name is None else platform_name
    if name == "windows":
        return DEFAULT_PIPE_NAMES
    environment = os.environ if env is None else env

    def endpoint(directory: str) -> str | None:
        if not os.path.isabs(directory):
            return None
        candidate = os.path.join(directory, UNIX_SOCKET_NAME)
        # Rust's sockaddr_un limit is 104 bytes including the trailing NUL.
        return candidate if len(os.fsencode(candidate)) < 104 else None

    if name == "macos":
        private_tmp = endpoint(environment.get("TMPDIR", "").strip())
        if private_tmp is not None:
            return (private_tmp,)
        import tempfile

        return (os.path.join(tempfile.gettempdir(), UNIX_SOCKET_NAME),)
    runtime = endpoint(environment.get("XDG_RUNTIME_DIR", "").strip())
    if runtime is not None:
        return (runtime,)
    home = environment.get("HOME", "").strip()
    cache = endpoint(os.path.join(home, ".cache")) if home else None
    if cache is not None:
        return (cache,)
    import tempfile

    directory = tempfile.gettempdir()
    return (os.path.join(directory, UNIX_SOCKET_NAME),)


class UnixSocketTransport:
    """Blocking-bounded AF_UNIX client used inside worker threads."""

    def __init__(self) -> None:
        self._uid = os.getuid() if hasattr(os, "getuid") else None

    @staticmethod
    def _validate_path(path: str) -> bytes:
        if not path or "\x00" in path:
            raise PipeError("pipe_unavailable")
        encoded = os.fsencode(path)
        if len(encoded) > MAX_UNIX_SOCKET_PATH_BYTES:
            raise PipeError("pipe_path_too_long")
        return encoded

    def _validate_socket(self, path: str) -> None:
        self._validate_path(path)
        try:
            info = os.stat(path, follow_symlinks=False)
        except OSError as exc:
            raise PipeError("pipe_not_found") from exc
        if not stat.S_ISSOCK(info.st_mode):
            raise PipeError("pipe_unavailable")
        if self._uid is not None and info.st_uid != self._uid:
            raise PipeError("pipe_permission_denied")
        if info.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            raise PipeError("pipe_permission_denied")

    def wait_and_open(self, path: str, timeout_seconds: float) -> int:
        encoded = self._validate_path(path)
        deadline = time.monotonic() + max(0.01, timeout_seconds)
        while True:
            try:
                self._validate_socket(path)
                sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                try:
                    sock.settimeout(max(0.01, deadline - time.monotonic()))
                    sock.connect(encoded)
                    fd = sock.detach()
                    os.set_blocking(fd, False)
                    return fd
                finally:
                    sock.close()
            except PipeError:
                raise
            except OSError as exc:
                if time.monotonic() >= deadline:
                    raise PipeError("pipe_not_found") from exc
                time.sleep(min(0.05, max(0.0, deadline - time.monotonic())))

    def write(self, fd: int, data: bytes) -> int:
        try:
            return os.write(fd, data)
        except BlockingIOError:
            return 0
        except OSError as exc:
            raise PipeError("pipe_disconnected") from exc

    def peek(self, fd: int) -> int:
        try:
            return len(socket.socket(fileno=os.dup(fd)).recv(4096, socket.MSG_PEEK | socket.MSG_DONTWAIT))
        except BlockingIOError:
            return 0
        except OSError as exc:
            raise PipeError("pipe_disconnected") from exc

    def read(self, fd: int, size: int) -> bytes:
        try:
            return os.read(fd, size)
        except BlockingIOError:
            return b""
        except OSError as exc:
            raise PipeError("pipe_disconnected") from exc

    def close(self, fd: int) -> None:
        os.close(fd)


@dataclass(frozen=True)
class PipeConfig:
    pipe_name: str = ""
    attempt_timeout_seconds: float = 1.0
    total_timeout_seconds: float = 4.0
    retry_delay_seconds: float = 0.12
    env: dict[str, str] | None = None
    platform_name: str | None = None

    @property
    def candidates(self) -> tuple[str, ...]:
        if self.pipe_name:
            return (self.pipe_name,)
        return default_pipe_candidates(env=self.env, platform_name=self.platform_name)


@dataclass(frozen=True)
class PipeResult:
    delivered: bool
    response: dict[str, Any] | None
    pipe_name: str | None
    error_code: str | None
    attempts: int


@dataclass(frozen=True)
class NativeState:
    available: bool
    pipe_name: str | None = None
    version: str | int | None = None
    native_process_id: int | None = None
    module_ready: bool | None = None
    data_directory: str | None = None
    island_visible: bool | None = None
    timers: Any = None
    module_errors: Any = None
    software_update: Any = None
    probed_at: str = ""
    error_code: str | None = None
    platform: str = "windows"
    transport: str = "named_pipe"
    protocol: str | None = None
    protocol_version: int | None = None
    overlay: dict[str, Any] | None = None
    capabilities: dict[str, str] | None = None
    ui_visible: bool | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "available": self.available,
            "pipe_name": self.pipe_name,
            "version": self.version,
            "native_process_id": self.native_process_id,
            "module_ready": self.module_ready,
            "data_directory": self.data_directory,
            "island_visible": self.island_visible,
            "timers": self.timers,
            "module_errors": self.module_errors,
            "software_update": self.software_update,
            "probed_at": self.probed_at,
            "error_code": self.error_code,
            "platform": self.platform,
            "transport": self.transport,
            "protocol": self.protocol,
            "protocol_version": self.protocol_version,
            "overlay": self.overlay,
            "capabilities": self.capabilities,
            "ui_visible": self.ui_visible,
        }

    @property
    def overlay_status(self) -> str:
        if self.protocol == TAURI_PROTOCOL and isinstance(self.overlay, dict):
            status = self.overlay.get("status")
            if status in {"disabled", "hidden", "visible", "unsupported", "error"}:
                return str(status)
        return "unsupported"

    def supports_command(self, command: str) -> bool:
        return self.available and command in PROTOCOL_COMMANDS.get(self.protocol or "", ())

    def capability_status(self, capability_id: str) -> str | None:
        if not self.capabilities:
            return None
        status = self.capabilities.get(capability_id)
        return status if isinstance(status, str) else None


@dataclass(frozen=True)
class CommandResult:
    ok: bool
    command: str
    pipe_name: str | None = None
    message: str | None = None
    error_code: str | None = None
    attempts: int = 0
    value: Any = None
    protocol: str | None = None


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _state_details(pipe_name: str | None, platform_name: str | None) -> dict[str, Any]:
    platform = current_platform() if platform_name is None else platform_name
    return {
        "pipe_name": pipe_name,
        "platform": platform,
        "transport": "unix_socket" if platform != "windows" else "named_pipe",
    }


def _invalid_state(
    details: dict[str, Any],
    *,
    protocol: str | None = "unknown",
    protocol_version: int | None = None,
    message: str | None = None,
) -> NativeState:
    return NativeState(
        False,
        **details,
        probed_at=_utc_now(),
        error_code="protocol_error",
        protocol=protocol,
        protocol_version=protocol_version,
        software_update={"message": message} if isinstance(message, str) else None,
    )


def _valid_version(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return False
    return not isinstance(value, str) or bool(value.strip())


def _parse_module_errors(value: Any) -> Any:
    if isinstance(value, dict):
        return dict(list(value.items())[:10])
    if isinstance(value, list):
        return tuple(value[:10])
    return {}


def _count(value: Any) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    if isinstance(value, (list, dict)):
        return len(value)
    return None


def _first_count(source: dict[str, Any], *keys: str) -> int | None:
    for key in keys:
        count = _count(source.get(key))
        if count is not None:
            return count
    return None


def _parse_overlay(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    overlay = dict(value)
    config = value.get("config") if isinstance(value.get("config"), dict) else {}
    runtime = value.get("runtime") if isinstance(value.get("runtime"), dict) else {}
    enabled = value.get("enabled", config.get("enabled"))
    visible = value.get("visible", runtime.get("visible"))
    enabled = enabled if isinstance(enabled, bool) else None
    visible = visible if isinstance(visible, bool) else None
    explicit_status = value.get("status")
    if value.get("supported") is False or explicit_status == "unsupported":
        status = "unsupported"
    elif explicit_status == "error" or value.get("error") not in (None, False, "", {}, []):
        status = "error"
    elif enabled is False:
        status = "disabled"
    elif visible is True:
        status = "visible"
    elif visible is False:
        status = "hidden"
    else:
        status = "unsupported"
    displays = value.get("displays", runtime.get("displays"))
    component_count = _first_count(value, "component_count", "componentCount", "components")
    if component_count is None:
        component_count = _first_count(runtime, "component_count", "componentCount", "components")
    desktop_component_count = _first_count(
        value, "desktop_component_count", "desktopComponentCount", "desktop_components", "desktopComponents"
    )
    if desktop_component_count is None:
        desktop_component_count = _first_count(
            runtime, "desktop_component_count", "desktopComponentCount", "desktop_components", "desktopComponents"
        )
    overlay.update(
        {
            "enabled": enabled,
            "visible": visible,
            "status": status,
            "component_count": component_count,
            "desktop_component_count": desktop_component_count,
            "displays": [item for item in displays[:16] if isinstance(item, dict)]
            if isinstance(displays, list)
            else [],
        }
    )
    return overlay


def parse_capabilities(value: Any) -> dict[str, str] | None:
    """Read a Tauri get_state/get_capabilities report without inventing support."""

    report = value.get("capabilities") if isinstance(value, dict) else None
    if report is None and isinstance(value, dict):
        report = value
    if not isinstance(report, dict) or not isinstance(report.get("items"), list):
        return None
    capabilities: dict[str, str] = {}
    for item in report["items"][:128]:
        if not isinstance(item, dict):
            continue
        capability_id = item.get("id")
        status = item.get("status")
        if isinstance(capability_id, str) and capability_id and isinstance(status, str):
            capabilities[capability_id] = status.lower()
    return capabilities


def _parse_legacy_state(
    response: dict[str, Any],
    *,
    details: dict[str, Any],
    unix: bool,
) -> NativeState:
    if response.get("success") is not True:
        return _invalid_state(
            details,
            protocol=LEGACY_PROTOCOL,
            protocol_version=1,
            message=response.get("message"),
        )
    version = response.get("version")
    process_id = response.get("processId")
    module_ready = response.get("moduleReady")
    if not _valid_version(version):
        return _invalid_state(details, protocol=LEGACY_PROTOCOL, protocol_version=1)
    if not isinstance(process_id, int) or isinstance(process_id, bool) or process_id <= 0:
        return _invalid_state(details, protocol=LEGACY_PROTOCOL, protocol_version=1)
    if not isinstance(module_ready, bool) and not (unix and module_ready is None):
        return _invalid_state(details, protocol=LEGACY_PROTOCOL, protocol_version=1)
    data_directory = response.get("dataDirectory")
    island_visible = response.get("islandVisible")
    return NativeState(
        available=True,
        **details,
        version=version,
        native_process_id=process_id,
        module_ready=module_ready,
        data_directory=data_directory if isinstance(data_directory, str) else None,
        island_visible=island_visible if isinstance(island_visible, bool) else None,
        timers=response.get("timers"),
        module_errors=_parse_module_errors(response.get("moduleErrors")),
        software_update=response.get("softwareUpdate"),
        probed_at=_utc_now(),
        protocol=LEGACY_PROTOCOL,
        protocol_version=1,
    )


def _parse_tauri_state(response: dict[str, Any], *, details: dict[str, Any]) -> NativeState:
    protocol_version = response.get("version")
    if set(response) - {"version", "ok", "value", "error"}:
        return _invalid_state(
            details,
            protocol_version=protocol_version
            if isinstance(protocol_version, int) and not isinstance(protocol_version, bool)
            else None,
        )
    if not isinstance(protocol_version, int) or isinstance(protocol_version, bool) or protocol_version != 1:
        return _invalid_state(details, protocol_version=protocol_version if isinstance(protocol_version, int) else None)
    ok = response.get("ok")
    if not isinstance(ok, bool):
        return _invalid_state(details, protocol=TAURI_PROTOCOL, protocol_version=1)
    if ok and response.get("error") is not None:
        return _invalid_state(details, protocol=TAURI_PROTOCOL, protocol_version=1)
    if not ok and response.get("value") is not None:
        return _invalid_state(details, protocol=TAURI_PROTOCOL, protocol_version=1)
    if not ok:
        error = response.get("error")
        if (
            not isinstance(error, dict)
            or not isinstance(error.get("code"), str)
            or not isinstance(error.get("message"), str)
        ):
            return _invalid_state(details, protocol=TAURI_PROTOCOL, protocol_version=1)
        return _invalid_state(details, protocol=TAURI_PROTOCOL, protocol_version=1, message=error["message"])
    value = response.get("value")
    if not isinstance(value, dict) or not _valid_version(value.get("version")):
        return _invalid_state(details, protocol=TAURI_PROTOCOL, protocol_version=1)
    if not isinstance(value.get("settings"), dict):
        return _invalid_state(details, protocol=TAURI_PROTOCOL, protocol_version=1)
    process_id = value.get("processId")
    if process_id is not None and (not isinstance(process_id, int) or isinstance(process_id, bool) or process_id <= 0):
        return _invalid_state(details, protocol=TAURI_PROTOCOL, protocol_version=1)
    module_ready = value.get("moduleReady")
    if module_ready is not None and not isinstance(module_ready, bool):
        return _invalid_state(details, protocol=TAURI_PROTOCOL, protocol_version=1)
    overlay = _parse_overlay(value.get("overlay"))
    data_directory = value.get("dataDirectory", value.get("data_directory"))
    ui_visible = value.get("uiVisible", value.get("ui_visible"))
    return NativeState(
        available=True,
        **details,
        version=value["version"],
        native_process_id=process_id,
        module_ready=module_ready,
        data_directory=data_directory if isinstance(data_directory, str) else None,
        island_visible=overlay.get("visible") if overlay is not None else None,
        timers=value.get("timers"),
        module_errors=_parse_module_errors(value.get("moduleErrors", value.get("module_errors"))),
        software_update=value.get("softwareUpdate", value.get("software_update")),
        probed_at=_utc_now(),
        protocol=TAURI_PROTOCOL,
        protocol_version=1,
        overlay=overlay,
        capabilities=parse_capabilities(value.get("capabilities")),
        ui_visible=ui_visible if isinstance(ui_visible, bool) else None,
    )


def parse_native_state(response: Any, *, pipe_name: str | None = None, platform_name: str | None = None) -> NativeState:
    """Validate legacy or Tauri state without accepting mixed envelopes."""

    details = _state_details(pipe_name, platform_name)
    if not isinstance(response, dict):
        return _invalid_state(details)
    if "ok" in response or "value" in response:
        return _parse_tauri_state(response, details=details)
    return _parse_legacy_state(response, details=details, unix=details["platform"] != "windows")


def _tauri_error_code(error: dict[str, Any]) -> str:
    code = error.get("code")
    if code in {"unknown_command", "command_not_found", "unsupported", "not_supported", "overlay_unsupported"}:
        return "unsupported"
    return "command_failed"


def _parse_command_response(
    response: Any,
    *,
    expected_protocol: str | None,
) -> tuple[bool, Any, str | None, str | None, str | None]:
    if not isinstance(response, dict):
        return False, None, "protocol_error", None, "unknown"
    if "ok" in response or "value" in response:
        if expected_protocol not in (None, TAURI_PROTOCOL):
            return False, None, "protocol_error", None, "unknown"
        if set(response) - {"version", "ok", "value", "error"}:
            return False, None, "protocol_error", None, "unknown"
        if (
            not isinstance(response.get("version"), int)
            or isinstance(response.get("version"), bool)
            or response.get("version") != 1
        ):
            return False, None, "protocol_error", None, "unknown"
        ok = response.get("ok")
        if not isinstance(ok, bool):
            return False, None, "protocol_error", None, "unknown"
        if ok:
            if response.get("error") is not None:
                return False, None, "protocol_error", None, TAURI_PROTOCOL
            return True, response.get("value"), None, None, TAURI_PROTOCOL
        error = response.get("error")
        if response.get("value") is not None or not isinstance(error, dict):
            return False, None, "protocol_error", None, TAURI_PROTOCOL
        if not isinstance(error.get("code"), str) or not isinstance(error.get("message"), str):
            return False, None, "protocol_error", None, TAURI_PROTOCOL
        return False, None, _tauri_error_code(error), error["message"], TAURI_PROTOCOL
    if expected_protocol not in (None, LEGACY_PROTOCOL):
        return False, None, "protocol_error", None, "unknown"
    if response.get("success") is True:
        return True, response.get("value"), None, None, LEGACY_PROTOCOL
    message = response.get("message")
    return False, None, "protocol_error", message if isinstance(message, str) else None, LEGACY_PROTOCOL


class NamedPipeClient:
    """Send one JSON line and read one JSON line with bounded retries."""

    def __init__(self, transport: PipeTransport | None = None, *, platform_name: str | None = None) -> None:
        self._transport = transport
        self._platform_name = platform_name or current_platform()

    def _get_transport(self) -> PipeTransport:
        if self._transport is None:
            self._transport = WindowsPipeTransport() if self._platform_name == "windows" else UnixSocketTransport()
        return self._transport

    async def request(
        self,
        command: str,
        value: Any = None,
        *,
        config: PipeConfig | None = None,
        read_only: bool = False,
    ) -> PipeResult:
        cfg = config or PipeConfig()
        payload = (
            json.dumps(
                {"version": 1, "command": command, "value": value},
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8")
            + b"\n"
        )
        if len(payload) > MAX_REQUEST_BYTES:
            return PipeResult(False, None, None, "request_too_large", 0)

        deadline = time.monotonic() + max(0.05, cfg.total_timeout_seconds)
        max_attempts_per_pipe = 4 if read_only else 2
        attempts = 0
        last_error = "pipe_unavailable"
        last_pipe: str | None = None

        request_platform = cfg.platform_name or self._platform_name
        candidates = (
            (cfg.pipe_name,) if cfg.pipe_name else default_pipe_candidates(env=cfg.env, platform_name=request_platform)
        )
        if not candidates:
            return PipeResult(False, None, None, "pipe_unavailable", 0)
        for pipe_name in candidates:
            for _ in range(max_attempts_per_pipe):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return PipeResult(False, None, last_pipe, "pipe_timeout", attempts)
                attempts += 1
                last_pipe = pipe_name
                fd: int | None = None
                transport: PipeTransport | None = None
                delivered = False
                try:
                    transport = self._get_transport()
                    fd = await asyncio.to_thread(
                        transport.wait_and_open,
                        pipe_name,
                        min(max(0.01, cfg.attempt_timeout_seconds), remaining),
                    )
                    await self._write_all(fd, payload, deadline)
                    delivered = True
                    response = await self._read_response(fd, deadline)
                    if not isinstance(response, dict):
                        raise PipeError("protocol_error")
                    return PipeResult(delivered, response, pipe_name, None, attempts)
                except PipeError as exc:
                    last_error = exc.code
                except (OSError, ValueError, UnicodeError):
                    last_error = "protocol_error"
                finally:
                    if fd is not None and transport is not None:
                        try:
                            transport.close(fd)
                        except OSError:
                            pass

                if delivered and (not read_only or last_error == "protocol_error"):
                    return PipeResult(True, None, pipe_name, last_error, attempts)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return PipeResult(delivered, None, pipe_name, last_error, attempts)
                await asyncio.sleep(min(max(0.0, cfg.retry_delay_seconds), remaining))

        return PipeResult(False, None, last_pipe, last_error, attempts)

    async def _write_all(self, fd: int, payload: bytes, deadline: float) -> None:
        view = memoryview(payload)
        while view:
            if time.monotonic() >= deadline:
                raise PipeError("pipe_timeout")
            written = await asyncio.to_thread(self._get_transport().write, fd, view)
            if written <= 0:
                raise PipeError("write_failed")
            view = view[written:]

    async def _read_response(self, fd: int, deadline: float) -> Any:
        buffer = bytearray()
        while True:
            if time.monotonic() >= deadline:
                raise PipeError("pipe_timeout")
            available = await asyncio.to_thread(self._get_transport().peek, fd)
            if available <= 0:
                await asyncio.sleep(0.02)
                continue
            chunk = await asyncio.to_thread(self._get_transport().read, fd, min(available, 65536))
            if not chunk:
                raise PipeError("pipe_disconnected")
            buffer.extend(chunk)
            if len(buffer) > MAX_RESPONSE_BYTES:
                raise PipeError("response_too_large")
            newline = buffer.find(b"\n")
            if newline >= 0:
                line = bytes(buffer[:newline])
                try:
                    return json.loads(line.decode("utf-8"))
                except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                    raise PipeError("protocol_error") from exc

    async def probe_state(self, config: PipeConfig | None = None) -> NativeState:
        platform_name = (config.platform_name if config else None) or self._platform_name
        commands = ("get_state", "state") if platform_name != "windows" else ("state", "get_state")
        base_config = config or PipeConfig(platform_name=platform_name)
        deadline = time.monotonic() + max(0.05, base_config.total_timeout_seconds)
        recognized_failure: NativeState | None = None
        unknown_failure: NativeState | None = None
        transport_failure: NativeState | None = None
        for command in commands:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            request_config = replace(base_config, total_timeout_seconds=remaining)
            result = await self.request(command, config=request_config, read_only=True)
            if result.response is not None:
                state = parse_native_state(result.response, pipe_name=result.pipe_name, platform_name=platform_name)
                if state.available:
                    return state
                if state.protocol in KNOWN_PROTOCOLS:
                    recognized_failure = recognized_failure or state
                else:
                    unknown_failure = unknown_failure or state
                continue
            transport_failure = NativeState(
                False,
                pipe_name=result.pipe_name,
                platform=platform_name,
                transport="unix_socket" if platform_name != "windows" else "named_pipe",
                probed_at=_utc_now(),
                error_code=result.error_code or "pipe_unavailable",
            )
        if recognized_failure is not None:
            return recognized_failure
        if unknown_failure is not None:
            return unknown_failure
        if transport_failure is not None:
            return transport_failure
        return NativeState(
            False,
            platform=platform_name,
            transport="unix_socket" if platform_name != "windows" else "named_pipe",
            probed_at=_utc_now(),
            error_code="pipe_timeout",
        )

    async def wake(
        self,
        config: PipeConfig | None = None,
        *,
        native: NativeState | None = None,
    ) -> CommandResult:
        """Ask an attached center to show its main window without relaunching it."""

        state = native if native is not None else await self.probe_state(config)
        if state.protocol == TAURI_PROTOCOL:
            command = "show_main_window"
            value = None
        elif state.protocol == LEGACY_PROTOCOL:
            command = "settings"
            value = {"page": ""}
        else:
            return CommandResult(False, "", error_code="unsupported", protocol=state.protocol)
        if not state.available:
            return CommandResult(
                False,
                command,
                error_code=state.error_code or "unsupported",
                protocol=state.protocol,
            )
        if native is not None and native.pipe_name:
            config = replace(config or PipeConfig(), pipe_name=native.pipe_name)
        return await self.send_command(
            command,
            value=value,
            config=config,
            protocol=state.protocol,
            allowed_commands=(command,),
            read_only=False,
        )

    async def send_command(
        self,
        command: str,
        value: Any = None,
        *,
        config: PipeConfig | None = None,
        protocol: str | None = None,
        allowed_commands: tuple[str, ...] | frozenset[str] | None = None,
        read_only: bool = False,
    ) -> CommandResult:
        if not read_only and protocol not in PROTOCOL_COMMANDS:
            return CommandResult(False, command, error_code="unsupported", protocol=protocol)
        if protocol is not None and command not in PROTOCOL_COMMANDS.get(protocol, ()):
            return CommandResult(False, command, error_code="unsupported", protocol=protocol)
        if allowed_commands is not None and command not in allowed_commands:
            return CommandResult(False, command, error_code="unsupported", protocol=protocol)
        result = await self.request(command, value=value, config=config, read_only=read_only)
        if result.response is None:
            return CommandResult(
                False,
                command,
                pipe_name=result.pipe_name,
                error_code=result.error_code or "pipe_unavailable",
                attempts=result.attempts,
            )
        ok, response_value, error_code, message, response_protocol = _parse_command_response(
            result.response,
            expected_protocol=protocol,
        )
        return CommandResult(
            ok,
            command,
            pipe_name=result.pipe_name,
            message=message if isinstance(message, str) else None,
            error_code=error_code,
            attempts=result.attempts,
            value=response_value,
            protocol=response_protocol,
        )
