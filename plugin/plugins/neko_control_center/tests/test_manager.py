from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from plugin.plugins.neko_control_center import manager as manager_module
from plugin.plugins.neko_control_center.manager import (
    ControlCenterConfig,
    ControlCenterManager,
    ExecutableNotFoundError,
    resolve_executable,
)


class FakePopen:
    def __init__(self, args, **kwargs) -> None:
        self.args = args
        self.kwargs = kwargs
        self.pid = 4242
        self.returncode: int | None = None
        self.terminated = False
        self.killed = False

    def poll(self) -> int | None:
        return self.returncode

    def terminate(self) -> None:
        self.terminated = True
        self.returncode = -15

    def kill(self) -> None:
        self.killed = True
        self.returncode = -9


@pytest.mark.asyncio
async def test_start_uses_detached_popen_with_exe_directory(tmp_path: Path, monkeypatch) -> None:
    exe = tmp_path / "NekoControlCenter.exe"
    exe.write_bytes(b"fake")
    calls: list[FakePopen] = []

    def fake_popen(args, **kwargs):
        process = FakePopen(args, **kwargs)
        calls.append(process)
        return process

    monkeypatch.setattr(manager_module.subprocess, "Popen", fake_popen)
    manager = ControlCenterManager()

    status = await manager.start(ControlCenterConfig(executable_path=str(exe)))

    assert status.managed is True
    assert status.pid == 4242
    assert status.executable == str(exe)
    assert calls[0].args == [str(exe)]
    assert calls[0].kwargs["cwd"] == str(tmp_path)
    assert calls[0].kwargs["stdin"] == subprocess.DEVNULL
    assert calls[0].kwargs["stdout"] == subprocess.DEVNULL
    assert calls[0].kwargs["stderr"] == subprocess.DEVNULL
    assert calls[0].kwargs["close_fds"] is True
    assert "shell" not in calls[0].kwargs
    if manager_module.os.name == "nt":
        assert calls[0].kwargs["creationflags"] != 0
    else:
        assert calls[0].kwargs["start_new_session"] is True


@pytest.mark.asyncio
async def test_shutdown_detaches_without_killing_center(tmp_path: Path, monkeypatch) -> None:
    exe = tmp_path / "NekoControlCenter.exe"
    exe.write_bytes(b"fake")
    process = FakePopen([str(exe)])
    monkeypatch.setattr(manager_module.subprocess, "Popen", lambda *args, **kwargs: process)
    manager = ControlCenterManager()

    await manager.start(ControlCenterConfig(executable_path=str(exe)))
    await manager.shutdown()

    assert process.terminated is False
    assert process.killed is False
    assert process.returncode is None
    assert manager.status().managed is False


@pytest.mark.asyncio
async def test_missing_executable_fails_before_spawn(tmp_path: Path, monkeypatch) -> None:
    def unexpected_popen(*args, **kwargs):
        raise AssertionError("Popen must not be called")

    monkeypatch.setattr(manager_module.subprocess, "Popen", unexpected_popen)
    manager = ControlCenterManager()
    with pytest.raises(ExecutableNotFoundError):
        await manager.start(ControlCenterConfig(executable_path=str(tmp_path / "missing.exe")))


def test_resolve_installed_default_uses_localappdata(tmp_path: Path) -> None:
    exe = tmp_path / "Programs" / "NekoControlCenter" / "NekoControlCenter.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"fake")

    resolved = resolve_executable(
        ControlCenterConfig(),
        env={"LOCALAPPDATA": str(tmp_path)},
        windows=True,
    )

    assert resolved.path == exe
    assert resolved.source == "installed"


def test_explicit_portable_path_has_priority_over_default(tmp_path: Path) -> None:
    installed = tmp_path / "Programs" / "NekoControlCenter" / "NekoControlCenter.exe"
    installed.parent.mkdir(parents=True)
    installed.write_bytes(b"fake")
    portable = tmp_path / "portable" / "NekoControlCenter.exe"
    portable.parent.mkdir()
    portable.write_bytes(b"fake")

    resolved = resolve_executable(
        ControlCenterConfig(executable_path=str(portable)),
        env={"LOCALAPPDATA": str(tmp_path)},
        windows=True,
    )

    assert resolved.path == portable
    assert resolved.source == "configured"


def test_development_path_is_used_when_primary_is_empty(tmp_path: Path) -> None:
    exe = tmp_path / "NekoControlCenter.exe"
    exe.write_bytes(b"fake")
    resolved = resolve_executable(ControlCenterConfig(development_executable_path=str(exe)), windows=False)
    assert resolved.path == exe
    assert resolved.source == "development"


def test_development_path_rejects_current_directory() -> None:
    with pytest.raises(ExecutableNotFoundError):
        resolve_executable(ControlCenterConfig(development_executable_path="."), windows=False)
