from __future__ import annotations

import json
import os
import socket
import stat
import sys
import threading
import time
from pathlib import Path

import pytest
from plugin.plugins.neko_control_center.pipe import (
    DEFAULT_PIPE_NAMES,
    LEGACY_PROTOCOL,
    TAURI_PROTOCOL,
    NamedPipeClient,
    NativeState,
    PipeConfig,
    PipeError,
    UnixSocketTransport,
    default_pipe_candidates,
    parse_capabilities,
    parse_native_state,
)


class FakeTransport:
    def __init__(self, behaviors: dict[str, list[object]]) -> None:
        self.behaviors = {key: list(value) for key, value in behaviors.items()}
        self.opens: list[str] = []
        self.writes: list[bytes] = []
        self.buffers: dict[int, bytearray] = {}
        self.closed: list[int] = []
        self.next_fd = 100

    def wait_and_open(self, path: str, timeout_seconds: float) -> int:
        self.opens.append(path)
        queue = self.behaviors.get(path, [])
        behavior = queue.pop(0) if queue else PipeError("pipe_not_found")
        if isinstance(behavior, Exception):
            raise behavior
        fd = self.next_fd
        self.next_fd += 1
        if behavior is None:
            self.buffers[fd] = bytearray()
        elif isinstance(behavior, bytes):
            self.buffers[fd] = bytearray(behavior)
        else:
            self.buffers[fd] = bytearray(json.dumps(behavior).encode("utf-8") + b"\n")
        return fd

    def write(self, fd: int, data: bytes) -> int:
        self.writes.append(bytes(data))
        return len(data)

    def peek(self, fd: int) -> int:
        return len(self.buffers[fd])

    def read(self, fd: int, size: int) -> bytes:
        data = bytes(self.buffers[fd][:size])
        del self.buffers[fd][:size]
        return data

    def close(self, fd: int) -> None:
        self.closed.append(fd)
        self.buffers.pop(fd, None)


def state_response() -> dict[str, object]:
    return {
        "success": True,
        "version": "5.4.0",
        "bundleVersion": "5.4.0",
        "processId": 1234,
        "moduleReady": True,
        "moduleErrors": {"audio": "not ready"},
        "dataDirectory": "C:\\fake\\data",
        "islandVisible": True,
        "timers": [],
    }


def tauri_response(value: dict[str, object] | None = None) -> dict[str, object]:
    return {
        "version": 1,
        "ok": True,
        "value": value
        if value is not None
        else {
            "version": "0.1.0",
            "settings": {},
            "processId": None,
            "moduleReady": None,
            "overlay": {
                "config": {"enabled": True},
                "runtime": {
                    "visible": True,
                    "componentCount": 3,
                    "desktopComponentCount": 1,
                    "displays": [{"id": "screen-1", "width": 1920, "height": 1080}],
                },
            },
        },
        "error": None,
    }


@pytest.mark.asyncio
async def test_state_request_is_one_json_line_and_parses_display_version() -> None:
    transport = FakeTransport({DEFAULT_PIPE_NAMES[0]: [state_response()]})
    client = NamedPipeClient(transport, platform_name="windows")

    state = await client.probe_state(PipeConfig(pipe_name=DEFAULT_PIPE_NAMES[0], total_timeout_seconds=0.5))

    assert transport.writes == [b'{"version":1,"command":"state","value":null}\n']
    assert state.available is True
    assert state.version == "5.4.0"
    assert state.native_process_id == 1234
    assert state.module_ready is True
    assert state.module_errors == {"audio": "not ready"}
    assert state.protocol == LEGACY_PROTOCOL
    assert state.protocol_version == 1
    assert transport.closed == [100]


@pytest.mark.asyncio
async def test_wake_probes_and_sends_tauri_show_main_window() -> None:
    path = "/run/user/1000/neko-control-center.sock"
    transport = FakeTransport(
        {
            path: [
                tauri_response(),
                {"version": 1, "ok": True, "value": None, "error": None},
            ]
        }
    )
    client = NamedPipeClient(transport, platform_name="linux")

    result = await client.wake(PipeConfig(pipe_name=path, total_timeout_seconds=0.5, retry_delay_seconds=0))

    assert result.ok is True
    assert result.command == "show_main_window"
    assert result.protocol == TAURI_PROTOCOL
    assert [json.loads(line) for line in transport.writes] == [
        {"version": 1, "command": "get_state", "value": None},
        {"version": 1, "command": "show_main_window", "value": None},
    ]


@pytest.mark.asyncio
async def test_wake_sends_legacy_settings_page() -> None:
    path = DEFAULT_PIPE_NAMES[1]
    transport = FakeTransport(
        {
            DEFAULT_PIPE_NAMES[0]: [b"not-json\n"],
            path: [{"success": True}],
        }
    )
    client = NamedPipeClient(transport, platform_name="windows")
    native = parse_native_state(state_response(), pipe_name=path, platform_name="windows")

    result = await client.wake(native=native)

    assert result.ok is True
    assert result.command == "settings"
    assert result.protocol == LEGACY_PROTOCOL
    assert transport.opens == [path]
    assert transport.writes == [b'{"version":1,"command":"settings","value":{"page":""}}\n']


@pytest.mark.asyncio
async def test_wake_never_replays_a_delivered_mutation() -> None:
    path = "/run/user/1000/neko-control-center.sock"
    transport = FakeTransport({path: [b"not-json\n"]})
    client = NamedPipeClient(transport, platform_name="linux")
    native = parse_native_state(tauri_response(), platform_name="linux")

    result = await client.wake(
        PipeConfig(pipe_name=path, total_timeout_seconds=0.5, retry_delay_seconds=0),
        native=native,
    )

    assert result.ok is False
    assert result.error_code == "protocol_error"
    assert result.attempts == 1
    assert transport.writes == [b'{"version":1,"command":"show_main_window","value":null}\n']


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "native",
    [
        NativeState(False, protocol=LEGACY_PROTOCOL, error_code="pipe_timeout"),
        NativeState(False, protocol=TAURI_PROTOCOL, error_code="pipe_timeout"),
        NativeState(True, protocol="unknown"),
    ],
)
async def test_wake_rejects_unavailable_or_unknown_protocol_without_writing(native: NativeState) -> None:
    transport = FakeTransport({})
    client = NamedPipeClient(transport, platform_name="windows")

    result = await client.wake(native=native)

    assert result.ok is False
    assert transport.opens == []
    assert transport.writes == []


@pytest.mark.asyncio
async def test_state_falls_back_to_legacy_pipe() -> None:
    transport = FakeTransport(
        {
            DEFAULT_PIPE_NAMES[0]: [PipeError("pipe_not_found")],
            DEFAULT_PIPE_NAMES[1]: [state_response()],
        }
    )
    client = NamedPipeClient(transport, platform_name="windows")

    state = await client.probe_state(PipeConfig(total_timeout_seconds=0.5, retry_delay_seconds=0))

    assert state.available is True
    assert transport.opens[-1] == DEFAULT_PIPE_NAMES[1]
    assert set(transport.opens) == set(DEFAULT_PIPE_NAMES)
    assert state.pipe_name == DEFAULT_PIPE_NAMES[1]


@pytest.mark.asyncio
async def test_pipe_timeout_is_bounded_and_returns_unknown() -> None:
    transport = FakeTransport({DEFAULT_PIPE_NAMES[0]: [None]})
    client = NamedPipeClient(transport, platform_name="windows")
    started = time.monotonic()

    state = await client.probe_state(
        PipeConfig(
            pipe_name=DEFAULT_PIPE_NAMES[0],
            total_timeout_seconds=0.08,
            attempt_timeout_seconds=0.02,
            retry_delay_seconds=0,
        )
    )

    assert state.available is False
    assert state.error_code == "pipe_timeout"
    assert time.monotonic() - started < 1.0
    assert len(transport.opens) <= 4


@pytest.mark.asyncio
async def test_delivered_mutation_is_never_replayed() -> None:
    transport = FakeTransport({DEFAULT_PIPE_NAMES[0]: [b"not-json\n"]})
    client = NamedPipeClient(transport)

    result = await client.send_command(
        "moduleRefresh",
        config=PipeConfig(pipe_name=DEFAULT_PIPE_NAMES[0], total_timeout_seconds=0.5, retry_delay_seconds=0),
        protocol=LEGACY_PROTOCOL,
        allowed_commands=("moduleRefresh",),
    )

    assert result.ok is False
    assert result.error_code == "protocol_error"
    assert result.attempts == 1
    assert transport.opens == [DEFAULT_PIPE_NAMES[0]]
    assert transport.writes == [b'{"version":1,"command":"moduleRefresh","value":null}\n']


def test_parse_state_rejects_missing_process_identity() -> None:
    response = state_response()
    response.pop("processId")
    state = parse_native_state(response)
    assert state.available is False
    assert state.error_code == "protocol_error"


def test_parse_state_accepts_legacy_integer_version() -> None:
    response = state_response()
    response["version"] = 1
    assert parse_native_state(response).available is True


def test_parse_tauri_state_accepts_nullable_identity_and_maps_overlay() -> None:
    state = parse_native_state(tauri_response(), platform_name="linux")

    assert state.available is True
    assert state.protocol == TAURI_PROTOCOL
    assert state.protocol_version == 1
    assert state.version == "0.1.0"
    assert state.native_process_id is None
    assert state.module_ready is None
    assert state.island_visible is True
    assert state.overlay_status == "visible"
    assert state.overlay is not None
    assert state.overlay["component_count"] == 3
    assert state.overlay["desktop_component_count"] == 1
    assert state.overlay["displays"] == [{"id": "screen-1", "width": 1920, "height": 1080}]


def test_parse_old_tauri_state_without_overlay_remains_available() -> None:
    response = tauri_response({"version": "0.1.0", "settings": {}, "processId": None, "moduleReady": None})
    state = parse_native_state(response, platform_name="linux")

    assert state.available is True
    assert state.protocol == TAURI_PROTOCOL
    assert state.overlay is None
    assert state.island_visible is None
    assert state.overlay_status == "unsupported"


@pytest.mark.parametrize(
    "response",
    [
        {"version": 2, "ok": True, "value": {"version": "0.1.0"}, "error": None},
        {"version": True, "ok": True, "value": {"version": "0.1.0"}, "error": None},
        {"version": 1, "value": {"version": "0.1.0"}, "error": None},
        {"version": 1, "ok": True, "value": {"version": "0.1.0"}, "error": {"code": "bad", "message": "bad"}},
        {"version": 1, "ok": False, "value": {"version": "0.1.0"}, "error": {"code": "bad", "message": "bad"}},
        {"version": 1, "ok": True, "value": {"version": ""}, "error": None},
        {"version": 1, "ok": True, "value": {"version": "0.1.0", "settings": []}, "error": None},
        {"version": 1, "ok": True, "value": {"version": "0.1.0"}, "error": None},
        {"version": 1, "ok": True, "value": {"version": "0.1.0"}, "error": None, "success": True},
    ],
)
def test_parse_tauri_state_rejects_malformed_or_mixed_envelopes(response: dict[str, object]) -> None:
    state = parse_native_state(response, platform_name="linux")
    assert state.available is False
    assert state.error_code == "protocol_error"


def test_parse_legacy_state_still_requires_windows_module_flag() -> None:
    response = state_response()
    response.pop("moduleReady")
    assert parse_native_state(response, platform_name="windows").available is False
    assert parse_native_state(response, platform_name="linux").available is True


@pytest.mark.asyncio
async def test_unix_probe_uses_get_state_before_legacy_state() -> None:
    path = "/run/user/1000/neko-control-center.sock"
    transport = FakeTransport({path: [b"not-json\n", state_response()]})
    client = NamedPipeClient(transport, platform_name="linux")

    state = await client.probe_state(PipeConfig(pipe_name=path, total_timeout_seconds=0.5, retry_delay_seconds=0))

    assert state.available is True
    assert state.protocol == LEGACY_PROTOCOL
    assert [json.loads(line)["command"] for line in transport.writes] == ["get_state", "state"]


@pytest.mark.asyncio
async def test_windows_probe_uses_legacy_state_before_get_state() -> None:
    transport = FakeTransport({DEFAULT_PIPE_NAMES[0]: [tauri_response()]})
    client = NamedPipeClient(transport, platform_name="windows")

    state = await client.probe_state(PipeConfig(total_timeout_seconds=0.5, retry_delay_seconds=0))

    assert state.available is True
    assert state.protocol == TAURI_PROTOCOL
    assert json.loads(transport.writes[0])["command"] == "state"


@pytest.mark.asyncio
async def test_disallowed_command_never_writes_to_pipe() -> None:
    transport = FakeTransport({DEFAULT_PIPE_NAMES[0]: [state_response()]})
    client = NamedPipeClient(transport, platform_name="windows")

    result = await client.send_command(
        "set_overlay_visible",
        config=PipeConfig(pipe_name=DEFAULT_PIPE_NAMES[0]),
        protocol=LEGACY_PROTOCOL,
        allowed_commands=("state", "moduleRefresh", "checkUpdate"),
    )

    assert result.ok is False
    assert result.error_code == "unsupported"
    assert transport.writes == []


@pytest.mark.asyncio
async def test_command_without_known_protocol_never_writes_to_pipe() -> None:
    transport = FakeTransport({DEFAULT_PIPE_NAMES[0]: [state_response()]})
    client = NamedPipeClient(transport, platform_name="windows")

    result = await client.send_command("moduleRefresh", config=PipeConfig(pipe_name=DEFAULT_PIPE_NAMES[0]))

    assert result.ok is False
    assert result.error_code == "unsupported"
    assert transport.writes == []


@pytest.mark.asyncio
async def test_tauri_command_accepts_null_value_and_maps_unknown_command() -> None:
    path = "/run/user/1000/neko-control-center.sock"
    transport = FakeTransport(
        {
            path: [
                {"version": 1, "ok": True, "value": None, "error": None},
                {"version": 1, "ok": False, "value": None, "error": {"code": "unknown_command", "message": "missing"}},
            ]
        }
    )
    client = NamedPipeClient(transport, platform_name="linux")
    config = PipeConfig(pipe_name=path, total_timeout_seconds=0.5, retry_delay_seconds=0)

    success = await client.send_command(
        "get_capabilities", config=config, protocol=TAURI_PROTOCOL, allowed_commands=("get_capabilities",)
    )
    failure = await client.send_command(
        "check_updates", config=config, protocol=TAURI_PROTOCOL, allowed_commands=("check_updates",)
    )

    assert success.ok is True
    assert success.value is None
    assert success.protocol == TAURI_PROTOCOL
    assert failure.ok is False
    assert failure.error_code == "unsupported"


def test_default_ipc_candidates_are_platform_specific() -> None:
    assert default_pipe_candidates(platform_name="windows") == DEFAULT_PIPE_NAMES
    assert default_pipe_candidates(env={"XDG_RUNTIME_DIR": "/run/user/1000"}, platform_name="linux") == (
        "/run/user/1000/neko-control-center.sock",
    )


@pytest.mark.parametrize("platform_name", ["linux", "macos"])
def test_unix_candidates_ignore_relative_and_overlong_environment_paths(monkeypatch, platform_name: str) -> None:
    monkeypatch.setattr("tempfile.gettempdir", lambda: "/tmp/control-center")
    env = {"HOME": "/home/tester"}
    if platform_name == "linux":
        env["XDG_RUNTIME_DIR"] = "relative/runtime"
        expected = "/home/tester/.cache/neko-control-center.sock"
    else:
        env["TMPDIR"] = "/" + "x" * 120
        expected = "/tmp/control-center/neko-control-center.sock"
    assert default_pipe_candidates(env=env, platform_name=platform_name) == (expected,)


def test_unix_candidates_require_absolute_paths_before_temp_fallback(monkeypatch) -> None:
    monkeypatch.setattr("tempfile.gettempdir", lambda: "/tmp/control-center")
    assert default_pipe_candidates(
        env={"HOME": "relative/home", "XDG_RUNTIME_DIR": "/" + "x" * 120},
        platform_name="linux",
    ) == ("/tmp/control-center/neko-control-center.sock",)
    assert default_pipe_candidates(env={"TMPDIR": "relative/tmp"}, platform_name="macos") == (
        "/tmp/control-center/neko-control-center.sock",
    )


def test_parse_tauri_capability_report_and_ui_visibility_without_fabrication() -> None:
    response = tauri_response()
    value = response["value"]
    assert isinstance(value, dict)
    value["uiVisible"] = False
    value["capabilities"] = {
        "platform": "linux",
        "items": [
            {"id": "software_update", "status": "unavailable", "detail": None},
            {"id": "overlay", "status": "based-on-platform"},
            {"id": "ignored", "status": None},
        ],
    }
    state = parse_native_state(response, platform_name="linux")
    assert state.capabilities == {"software_update": "unavailable", "overlay": "based-on-platform"}
    assert state.capability_status("software_update") == "unavailable"
    assert state.ui_visible is False
    old_state = parse_native_state(tauri_response(), platform_name="linux")
    assert old_state.capabilities is None
    assert old_state.ui_visible is None


def test_parse_direct_get_capabilities_report() -> None:
    assert parse_capabilities({"platform": "linux", "items": [{"id": "overlay", "status": "supported"}]}) == {
        "overlay": "supported"
    }
    assert default_pipe_candidates(env={"TMPDIR": "/private/tmp/x"}, platform_name="macos") == (
        "/private/tmp/x/neko-control-center.sock",
    )


def test_windows_transport_never_imports_on_unix(monkeypatch) -> None:
    import builtins

    original_import = builtins.__import__

    def guarded_import(name, *args, **kwargs):
        if name in {"win32pipe", "win32file", "pywintypes"}:
            raise AssertionError("Windows-only module imported")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guarded_import)
    client = NamedPipeClient(platform_name="linux")
    assert isinstance(client._get_transport(), UnixSocketTransport)


@pytest.mark.skipif(sys.platform == "win32", reason="AF_UNIX integration test")
@pytest.mark.asyncio
async def test_unix_socket_round_trip(tmp_path: Path) -> None:
    path = str(tmp_path / "neko-control-center.sock")
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(path)
    os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    listener.listen(1)
    received: list[bytes] = []

    def serve() -> None:
        connection, _ = listener.accept()
        with connection:
            data = b""
            while b"\n" not in data:
                data += connection.recv(4096)
            received.append(data)
            response = state_response()
            response.pop("moduleReady")
            response.pop("moduleErrors")
            connection.sendall(json.dumps(response).encode() + b"\n")

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    client = NamedPipeClient(UnixSocketTransport(), platform_name="linux")
    state = await client.probe_state(PipeConfig(pipe_name=path, total_timeout_seconds=1.0, retry_delay_seconds=0))
    thread.join(timeout=1)
    listener.close()
    assert state.available is True
    assert state.platform == "linux"
    assert state.transport == "unix_socket"
    assert state.module_ready is None
    assert received == [b'{"version":1,"command":"get_state","value":null}\n']


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
def test_unix_socket_rejects_regular_file_and_unsafe_permissions(tmp_path: Path) -> None:
    transport = UnixSocketTransport()
    regular = tmp_path / "regular"
    regular.write_text("not a socket")
    with pytest.raises(PipeError, match="pipe_unavailable"):
        transport._validate_socket(str(regular))
    path = str(tmp_path / "test.sock")
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(path)
    os.chmod(path, 0o666)
    with pytest.raises(PipeError, match="pipe_permission_denied"):
        transport._validate_socket(path)
    listener.close()


def test_unix_socket_rejects_empty_null_and_long_paths() -> None:
    transport = UnixSocketTransport()
    for path in ("", "bad\x00path", "/" + "x" * 200):
        with pytest.raises(PipeError):
            transport.wait_and_open(path, 0.01)
