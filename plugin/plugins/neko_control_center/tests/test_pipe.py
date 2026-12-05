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
    NamedPipeClient,
    PipeConfig,
    PipeError,
    UnixSocketTransport,
    default_pipe_candidates,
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


@pytest.mark.asyncio
async def test_state_request_is_one_json_line_and_parses_display_version() -> None:
    transport = FakeTransport({DEFAULT_PIPE_NAMES[0]: [state_response()]})
    client = NamedPipeClient(transport)

    state = await client.probe_state(PipeConfig(pipe_name=DEFAULT_PIPE_NAMES[0], total_timeout_seconds=0.5))

    assert transport.writes == [b'{"version":1,"command":"state","value":null}\n']
    assert state.available is True
    assert state.version == "5.4.0"
    assert state.native_process_id == 1234
    assert state.module_ready is True
    assert state.module_errors == {"audio": "not ready"}
    assert transport.closed == [100]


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
    client = NamedPipeClient(transport)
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


def test_default_ipc_candidates_are_platform_specific() -> None:
    assert default_pipe_candidates(platform_name="windows") == DEFAULT_PIPE_NAMES
    assert default_pipe_candidates(env={"XDG_RUNTIME_DIR": "/run/user/1000"}, platform_name="linux") == (
        "/run/user/1000/neko-control-center.sock",
    )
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
    assert received == [b'{"version":1,"command":"state","value":null}\n']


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
