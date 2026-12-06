"""Locate and launch the installed control center without owning its lifetime."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import threading
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_PRODUCT_NAME = "灵犀计划•部分•灵动岛N.E.K.O 控制中心"
APP_BUNDLE_NAMES = (DEFAULT_PRODUCT_NAME, "NekoControlCenter")
APP_EXECUTABLE_NAMES = (DEFAULT_PRODUCT_NAME, "NekoControlCenter", "neko-control-center")


class ExecutableNotFoundError(RuntimeError):
    """Raised when no configured or default control-center executable exists."""

    def __init__(self, path: str | None) -> None:
        super().__init__("executable_not_found")
        self.path = path


@dataclass(frozen=True)
class ControlCenterConfig:
    executable_path: str = ""
    development_executable_path: str = ""
    bundled_executable_path: str = ""


@dataclass(frozen=True)
class ResolvedExecutable:
    path: Path
    source: str


@dataclass(frozen=True)
class ManagerStatus:
    managed: bool
    pid: int | None
    executable: str | None
    source: str | None
    launched_at: str | None
    launched: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "managed": self.managed,
            "pid": self.pid,
            "executable": self.executable,
            "source": self.source,
            "launched_at": self.launched_at,
            "launched": self.launched,
        }


def current_platform() -> str:
    return "windows" if os.name == "nt" else "macos" if sys.platform == "darwin" else "linux"


def _environment_path(value: str, environment: dict[str, str]) -> Path:
    """Expand a discovery path using only the supplied environment."""

    expanded = value.strip()
    if expanded.startswith("~"):
        home = environment.get("HOME", "").strip()
        if not home:
            raise ValueError("home unavailable")
        expanded = home + expanded[1:]
    for key, item in environment.items():
        expanded = expanded.replace("${" + key + "}", item).replace("$" + key, item)
    return Path(expanded)


def default_candidates(*, env: dict[str, str] | None = None, platform_name: str | None = None) -> tuple[Path, ...]:
    """Return supported discovery locations; never scan arbitrary directories."""

    environment = os.environ if env is None else env
    name = current_platform() if platform_name is None else platform_name
    if name == "windows":
        local_app_data = environment.get("LOCALAPPDATA", "").strip()
        if not local_app_data:
            return ()
        return (
            _environment_path(local_app_data, environment) / "Programs" / "NekoControlCenter" / "NekoControlCenter.exe",
        )
    home_value = environment.get("HOME", "").strip()
    if not home_value:
        return ()
    home = _environment_path(home_value, environment)
    data_home = _environment_path(environment.get("XDG_DATA_HOME", str(home / ".local" / "share")), environment)
    if name == "macos":
        bundles = (
            Path("/Applications"),
            home / "Applications",
            home / "Desktop",
            home / "Downloads",
            data_home / "NekoControlCenter",
            Path.cwd(),
        )
        candidates = []
        for directory in bundles:
            for bundle_name in APP_BUNDLE_NAMES:
                for executable_name in APP_EXECUTABLE_NAMES:
                    candidates.append(directory / f"{bundle_name}.app" / "Contents" / "MacOS" / executable_name)
        for executable_name in APP_EXECUTABLE_NAMES:
            candidates.append(home / "Applications" / "NekoControlCenter" / executable_name)
        return tuple(candidates)
    appimage_names = (*APP_BUNDLE_NAMES, "neko-control-center-app")
    candidates = [
        Path("/usr/bin") / executable_name for executable_name in ("neko-control-center", "neko-control-center-app")
    ]
    for directory in (
        Path("/opt/NekoControlCenter"),
        Path("/opt/neko-control-center"),
        home / ".local" / "bin",
        data_home / "NekoControlCenter",
        home / "NekoControlCenter",
        Path.cwd(),
    ):
        for executable_name in (*APP_EXECUTABLE_NAMES, "neko-control-center-app"):
            candidates.append(directory / executable_name)
    for directory in (home / "Applications", data_home / "NekoControlCenter", home / "NekoControlCenter", Path.cwd()):
        for appimage_name in appimage_names:
            candidates.append(directory / f"{appimage_name}.AppImage")
    return tuple(candidates)


def default_executable(
    *, env: dict[str, str] | None = None, windows: bool | None = None, platform_name: str | None = None
) -> Path | None:
    """Return the first installed real executable for the current platform."""

    if windows is not None:
        platform_name = "windows" if windows else "linux"
    for candidate in default_candidates(env=env, platform_name=platform_name):
        if "\x00" not in str(candidate) and candidate.is_file():
            return candidate
    return None


def resolve_executable(
    config: ControlCenterConfig,
    *,
    env: dict[str, str] | None = None,
    windows: bool | None = None,
    platform_name: str | None = None,
) -> ResolvedExecutable:
    """Resolve explicit portable/development paths before the installed default."""

    if config.executable_path.strip():
        display = config.executable_path.strip()
        path = _configured_path(display, env)
        if path is None:
            raise ExecutableNotFoundError(display)
        return ResolvedExecutable(path, "configured")
    if config.development_executable_path.strip():
        display = config.development_executable_path.strip()
        path = _configured_path(display, env)
        if path is None:
            raise ExecutableNotFoundError(display)
        return ResolvedExecutable(path, "development")
    if config.bundled_executable_path.strip():
        display = config.bundled_executable_path.strip()
        path = _configured_path(display, env)
        if path is None:
            raise ExecutableNotFoundError(display)
        return ResolvedExecutable(path, "bundled")
    path = default_executable(env=env, windows=windows, platform_name=platform_name)
    if path is not None:
        return ResolvedExecutable(path, "installed")
    raise ExecutableNotFoundError(str(path) if path is not None else None)


def _configured_path(value: str, env: dict[str, str] | None) -> Path | None:
    if not value.strip() or "\x00" in value:
        return None
    try:
        path = _environment_path(value, os.environ if env is None else env)
        if path.suffix.lower() == ".app":
            for executable_name in APP_EXECUTABLE_NAMES:
                executable = path / "Contents" / "MacOS" / executable_name
                if executable.is_file():
                    path = executable
                    break
            else:
                return None
        if path.name and path.is_file():
            return path
    except (OSError, ValueError, RuntimeError):
        pass
    return None


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ControlCenterManager:
    """Launch the center once without tying its lifetime to the plugin loop."""

    def __init__(self, log_limit: int = 50) -> None:
        self._process: subprocess.Popen[bytes] | None = None
        self._pid: int | None = None
        self._executable: str | None = None
        self._source: str | None = None
        self._launched_at: str | None = None
        self._start_lock = threading.Lock()
        self._events: deque[dict[str, str]] = deque(maxlen=max(1, log_limit))
        self._events_lock = threading.Lock()

    def _event(self, level: str, message: str) -> None:
        with self._events_lock:
            self._events.append({"time": _utc_now(), "level": level, "message": message})

    def events(self) -> list[dict[str, str]]:
        with self._events_lock:
            return list(self._events)

    def status(self) -> ManagerStatus:
        alive = self._process is not None and self._process.poll() is None
        if self._pid is not None and not alive:
            self._event("info", "managed_center_exited")
        return ManagerStatus(
            managed=alive,
            pid=self._pid if alive else None,
            executable=self._executable,
            source=self._source,
            launched_at=self._launched_at,
        )

    async def start(self, config: ControlCenterConfig) -> ManagerStatus:
        await asyncio.to_thread(self._start_lock.acquire)
        try:
            current = self.status()
            if current.managed:
                return current
            resolved = resolve_executable(config)
            creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(
                subprocess, "CREATE_NO_WINDOW", 0
            )
            popen_kwargs: dict[str, Any] = {
                "cwd": str(resolved.path.parent),
                "stdin": subprocess.DEVNULL,
                "stdout": subprocess.DEVNULL,
                "stderr": subprocess.DEVNULL,
                "close_fds": True,
            }
            if os.name == "nt":
                popen_kwargs["creationflags"] = (
                    getattr(subprocess, "DETACHED_PROCESS", 0)
                    | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                    | getattr(subprocess, "CREATE_NO_WINDOW", 0)
                    | creationflags
                )
            else:
                popen_kwargs["start_new_session"] = True
            process = await asyncio.to_thread(
                subprocess.Popen,
                [str(resolved.path)],
                **popen_kwargs,
            )
            self._process = process
            self._pid = process.pid
            self._executable = str(resolved.path)
            self._source = resolved.source
            self._launched_at = _utc_now()
            self._event("info", "center_launch_requested")
            return ManagerStatus(
                managed=True,
                pid=process.pid,
                executable=str(resolved.path),
                source=resolved.source,
                launched_at=self._launched_at,
                launched=True,
            )
        except Exception:
            self._event("error", "center_launch_failed")
            raise
        finally:
            self._start_lock.release()

    def detach(self) -> None:
        """Forget plugin ownership without signaling the control-center process."""

        had_process = self._process is not None
        self._process = None
        self._pid = None
        self._executable = None
        self._source = None
        self._launched_at = None
        if had_process:
            self._event("info", "center_detached")

    async def shutdown(self) -> None:
        self.detach()

    @staticmethod
    def installation_directory(config: ControlCenterConfig) -> Path:
        return resolve_executable(config).path.parent
