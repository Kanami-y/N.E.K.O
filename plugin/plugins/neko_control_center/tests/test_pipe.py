from __future__ import annotations

import json
import time

import pytest
from plugin.plugins.neko_control_center.pipe import (
    DEFAULT_PIPE_NAMES,
    NamedPipeClient,
    PipeConfig,
    PipeError,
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

    state = await client.probe_state(PipeConfig(total_timeout_seconds=0.5))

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
    client = NamedPipeClient(transport)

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
        PipeConfig(total_timeout_seconds=0.08, attempt_timeout_seconds=0.02, retry_delay_seconds=0)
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
        config=PipeConfig(total_timeout_seconds=0.5, retry_delay_seconds=0),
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
