"""Bounded client for the control center's newline-delimited JSON pipe."""

from __future__ import annotations

import asyncio
import ctypes
import json
import os
import socket
import stat
import time
from dataclasses import dataclass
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
    if name == "macos":
        # Darwin's libc sockaddr_un is 104 bytes including the NUL terminator.
        private_tmp = environment.get("TMPDIR", "").strip()
        if private_tmp:
            directory = private_tmp
        else:
            import tempfile

            directory = tempfile.gettempdir()
        return (os.path.join(directory, UNIX_SOCKET_NAME),)
    runtime = environment.get("XDG_RUNTIME_DIR", "").strip()
    if runtime:
        return (os.path.join(runtime, UNIX_SOCKET_NAME),)
    home = environment.get("HOME", "").strip()
    if home:
        return (os.path.join(home, ".cache", UNIX_SOCKET_NAME),)
    return ()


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
        }


@dataclass(frozen=True)
class CommandResult:
    ok: bool
    command: str
    pipe_name: str | None = None
    message: str | None = None
    error_code: str | None = None
    attempts: int = 0


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_native_state(response: Any, *, pipe_name: str | None = None, platform_name: str | None = None) -> NativeState:
    """Validate a state response without inventing missing process identity."""

    probed_at = _utc_now()
    platform_name = current_platform() if platform_name is None else platform_name
    unix = platform_name != "windows"
    details = {"pipe_name": pipe_name, "platform": platform_name, "transport": "unix_socket" if unix else "named_pipe"}
    if not isinstance(response, dict):
        return NativeState(False, probed_at=probed_at, error_code="protocol_error", **details)
    if response.get("success") is not True:
        message = response.get("message")
        return NativeState(
            False,
            pipe_name=pipe_name,
            **details,
            probed_at=probed_at,
            error_code="protocol_error",
            software_update={"message": message} if isinstance(message, str) else None,
        )

    version = response.get("version")
    process_id = response.get("processId")
    module_ready = response.get("moduleReady")
    if isinstance(version, bool) or not isinstance(version, (str, int)):
        return NativeState(False, probed_at=probed_at, error_code="protocol_error", **details)
    if isinstance(version, str) and not version.strip():
        return NativeState(False, probed_at=probed_at, error_code="protocol_error", **details)
    if not isinstance(process_id, int) or isinstance(process_id, bool) or process_id <= 0:
        return NativeState(False, pipe_name=pipe_name, probed_at=probed_at, error_code="protocol_error")
    if not isinstance(module_ready, bool) and not (unix and module_ready is None):
        return NativeState(False, pipe_name=pipe_name, probed_at=probed_at, error_code="protocol_error")

    raw_module_errors = response.get("moduleErrors")
    if isinstance(raw_module_errors, dict):
        module_errors = dict(list(raw_module_errors.items())[:10])
    elif isinstance(raw_module_errors, list):
        module_errors = tuple(raw_module_errors[:10])
    else:
        module_errors = {}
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
        module_errors=module_errors,
        software_update=response.get("softwareUpdate"),
        probed_at=probed_at,
    )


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

                if delivered and not read_only:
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
        result = await self.request("state", config=config, read_only=True)
        platform_name = (config.platform_name if config else None) or self._platform_name
        if result.response is not None:
            state = parse_native_state(result.response, pipe_name=result.pipe_name, platform_name=platform_name)
            if state.available or result.delivered:
                return state
        return NativeState(
            False,
            pipe_name=result.pipe_name,
            platform=platform_name,
            transport="unix_socket" if platform_name != "windows" else "named_pipe",
            probed_at=_utc_now(),
            error_code=result.error_code or "pipe_unavailable",
        )

    async def send_command(
        self,
        command: str,
        *,
        config: PipeConfig | None = None,
    ) -> CommandResult:
        result = await self.request(command, config=config, read_only=False)
        if result.response is None:
            return CommandResult(
                False,
                command,
                pipe_name=result.pipe_name,
                error_code=result.error_code or "pipe_unavailable",
                attempts=result.attempts,
            )
        if result.response.get("success") is True:
            return CommandResult(True, command, pipe_name=result.pipe_name, attempts=result.attempts)
        message = result.response.get("message")
        return CommandResult(
            False,
            command,
            pipe_name=result.pipe_name,
            message=message if isinstance(message, str) else None,
            error_code="protocol_error",
            attempts=result.attempts,
        )
