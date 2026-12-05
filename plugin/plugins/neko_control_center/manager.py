"""Locate and launch the installed control center without owning its lifetime."""

from __future__ import annotations

import asyncio
import os
import subprocess
import threading
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class ExecutableNotFoundError(RuntimeError):
    """Raised when no configured or default control-center executable exists."""

    def __init__(self, path: str | None) -> None:
        super().__init__("executable_not_found")
        self.path = path


@dataclass(frozen=True)
class ControlCenterConfig:
    executable_path: str = ""
    development_executable_path: str = ""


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

    def as_dict(self) -> dict[str, Any]:
        return {
            "managed": self.managed,
            "pid": self.pid,
            "executable": self.executable,
            "source": self.source,
            "launched_at": self.launched_at,
        }


def _expand_path(value: str) -> Path:
    return Path(os.path.expandvars(os.path.expanduser(value.strip())))


def default_executable(*, env: dict[str, str] | None = None, windows: bool | None = None) -> Path | None:
    """Return the per-user installed executable path without embedding a user name."""

    environment = os.environ if env is None else env
    is_windows = os.name == "nt" if windows is None else windows
    if not is_windows:
        return None
    local_app_data = environment.get("LOCALAPPDATA", "").strip()
    if not local_app_data:
        return None
    return _expand_path(local_app_data) / "Programs" / "NekoControlCenter" / "NekoControlCenter.exe"


def resolve_executable(
    config: ControlCenterConfig,
    *,
    env: dict[str, str] | None = None,
    windows: bool | None = None,
) -> ResolvedExecutable:
    """Resolve explicit portable/development paths before the installed default."""

    if config.executable_path.strip():
        path = _expand_path(config.executable_path)
        if not path.is_file():
            raise ExecutableNotFoundError(str(path))
        return ResolvedExecutable(path, "configured")
    if config.development_executable_path.strip():
        path = _expand_path(config.development_executable_path)
        if not path.name:
            raise ExecutableNotFoundError(str(path))
        if not path.is_file():
            raise ExecutableNotFoundError(str(path))
        return ResolvedExecutable(path, "development")
    path = default_executable(env=env, windows=windows)
    if path is not None and path.is_file():
        return ResolvedExecutable(path, "installed")
    raise ExecutableNotFoundError(str(path) if path is not None else None)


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
            return self.status()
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
