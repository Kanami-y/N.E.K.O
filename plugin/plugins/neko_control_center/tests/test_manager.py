from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from plugin.plugins.neko_control_center import manager as manager_module
from plugin.plugins.neko_control_center.manager import (
    DEFAULT_PRODUCT_NAME,
    ControlCenterConfig,
    ControlCenterManager,
    ExecutableNotFoundError,
    default_candidates,
    default_executable,
    resolve_executable,
)


def test_default_product_name_uses_complete_brand() -> None:
    assert DEFAULT_PRODUCT_NAME == "灵犀计划•部分•灵动岛N.E.K.O 控制中心"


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
    assert status.launched is True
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
    repeated = await manager.start(ControlCenterConfig(executable_path=str(exe)))
    assert repeated.managed is True
    assert repeated.launched is False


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


def test_linux_discovers_tauri_deb_binary_name(tmp_path: Path) -> None:
    binary = tmp_path / ".local" / "bin" / "neko-control-center-app"
    binary.parent.mkdir(parents=True)
    binary.write_bytes(b"fake")
    resolved = resolve_executable(
        ControlCenterConfig(),
        env={"HOME": str(tmp_path), "XDG_DATA_HOME": str(tmp_path / "data")},
        windows=False,
    )
    assert resolved.path == binary
    assert resolved.source == "installed"


def test_bundled_runtime_is_preferred_over_installed_default(tmp_path: Path) -> None:
    bundled = tmp_path / "runtime" / "windows" / "NekoControlCenter.exe"
    bundled.parent.mkdir(parents=True)
    bundled.write_bytes(b"fake")
    resolved = resolve_executable(
        ControlCenterConfig(bundled_executable_path=str(bundled)),
        windows=False,
    )
    assert resolved.path == bundled
    assert resolved.source == "bundled"


@pytest.mark.parametrize("empty", ["", "   ", ".", "bad\x00path"])
def test_empty_or_unsafe_configured_paths_are_rejected(tmp_path: Path, monkeypatch, empty: str) -> None:
    monkeypatch.chdir(tmp_path)
    for field in ("executable_path", "development_executable_path"):
        with pytest.raises(ExecutableNotFoundError):
            resolve_executable(
                ControlCenterConfig(**{field: empty}), env={"HOME": str(tmp_path)}, platform_name="linux"
            )


def test_linux_discovers_appimage_and_portable_extracted_executable(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    appimage = tmp_path / "NekoControlCenter.AppImage"
    appimage.write_bytes(b"fake")
    env = {"HOME": str(tmp_path), "XDG_RUNTIME_DIR": str(tmp_path / "run")}
    assert default_executable(env=env, platform_name="linux") == appimage
    extracted = tmp_path / "portable" / "neko-control-center"
    extracted.parent.mkdir()
    extracted.write_bytes(b"fake")
    appimage.unlink()
    resolved = resolve_executable(
        ControlCenterConfig(development_executable_path=str(extracted)), env=env, platform_name="linux"
    )
    assert resolved.path == extracted


def test_linux_discovers_user_local_appimage(tmp_path: Path) -> None:
    appimage = tmp_path / ".local" / "share" / "NekoControlCenter" / "NekoControlCenter.AppImage"
    appimage.parent.mkdir(parents=True)
    appimage.write_bytes(b"fake")
    assert default_executable(env={"HOME": str(tmp_path)}, platform_name="linux") == appimage


def test_linux_discovers_actual_product_name_appimage(tmp_path: Path) -> None:
    appimage = tmp_path / "Applications" / f"{DEFAULT_PRODUCT_NAME}.AppImage"
    appimage.parent.mkdir()
    appimage.write_bytes(b"fake")
    assert default_executable(env={"HOME": str(tmp_path)}, platform_name="linux") == appimage


def test_macos_discovers_user_applications_bundle(tmp_path: Path) -> None:
    executable = tmp_path / "Applications" / "NekoControlCenter.app" / "Contents" / "MacOS" / "NekoControlCenter"
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"fake")
    resolved = resolve_executable(ControlCenterConfig(), env={"HOME": str(tmp_path)}, platform_name="macos")
    assert resolved.path == executable
    assert resolved.source == "installed"


def test_macos_discovers_actual_product_name_bundle_and_binary(tmp_path: Path) -> None:
    executable = tmp_path / "Applications" / f"{DEFAULT_PRODUCT_NAME}.app" / "Contents" / "MacOS" / DEFAULT_PRODUCT_NAME
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"fake")
    assert default_executable(env={"HOME": str(tmp_path)}, platform_name="macos") == executable
    assert (
        resolve_executable(
            ControlCenterConfig(executable_path=str(executable.parents[2])),
            env={"HOME": str(tmp_path)},
            platform_name="macos",
        ).path
        == executable
    )


def test_macos_accepts_explicit_portable_app_binary(tmp_path: Path) -> None:
    executable = tmp_path / "portable.app" / "Contents" / "MacOS" / "NekoControlCenter"
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"fake")
    assert (
        resolve_executable(
            ControlCenterConfig(executable_path=str(executable)), env={"HOME": str(tmp_path)}, platform_name="macos"
        ).path
        == executable
    )


def test_macos_accepts_portable_app_bundle_path(tmp_path: Path) -> None:
    executable = tmp_path / "portable.app" / "Contents" / "MacOS" / "NekoControlCenter"
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"fake")
    assert (
        resolve_executable(
            ControlCenterConfig(executable_path=str(tmp_path / "portable.app")),
            env={"HOME": str(tmp_path)},
            platform_name="macos",
        ).path
        == executable
    )


def test_default_discovery_ignores_directories_and_missing_paths(tmp_path: Path) -> None:
    (tmp_path / "NekoControlCenter.AppImage").mkdir()
    assert default_executable(env={"HOME": str(tmp_path)}, platform_name="linux") is None
    with pytest.raises(ExecutableNotFoundError):
        resolve_executable(ControlCenterConfig(executable_path=str(tmp_path)), platform_name="linux")


def test_windows_discovery_does_not_require_unix_environment() -> None:
    candidates = default_candidates(env={"LOCALAPPDATA": "C:/Users/test/AppData/Local"}, platform_name="windows")
    assert len(candidates) == 1
    assert str(candidates[0]).endswith("NekoControlCenter.exe")
    assert default_executable(env={"HOME": "/home/test"}, platform_name="windows") is None
