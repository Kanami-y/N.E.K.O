"""Optional N.E.K.O control-center launcher and read-only status panel."""

from __future__ import annotations

import asyncio
import os
import shutil
import sys
from typing import Any

from plugin.sdk.plugin import (
    Err,
    NekoPluginBase,
    Ok,
    PluginSettings,
    SdkError,
    SettingsField,
    lifecycle,
    neko_plugin,
    plugin_entry,
    tr,
    ui,
)
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .manager import (
    ControlCenterConfig,
    ControlCenterManager,
    ExecutableNotFoundError,
    current_platform,
    resolve_executable,
)
from .pipe import NamedPipeClient, NativeState, PipeConfig


class ConfigUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    executable_path: str = Field(default="", max_length=1024)
    development_executable_path: str = Field(default="", max_length=1024)
    auto_start: bool = False
    pipe_name: str = Field(default="", max_length=256)
    pipe_timeout_seconds: float = Field(default=1.0, ge=0.1, le=4.0)
    probe_timeout_seconds: float = Field(default=4.0, ge=0.5, le=8.0)
    pipe_retry_delay_ms: int = Field(default=120, ge=0, le=2000)


@neko_plugin
class NekoControlCenterPlugin(NekoPluginBase):
    """Manage plugin attachment only; the control center owns its own UI."""

    class Settings(PluginSettings):
        model_config = {"toml_section": "neko_control_center"}

        executable_path: str = SettingsField(
            "", hot=True, max_length=1024, description="Installed or portable executable / .app path"
        )
        development_executable_path: str = SettingsField(
            "", hot=True, max_length=1024, description="Development executable path"
        )
        auto_start: bool = SettingsField(False, description="Launch the center when this plugin starts")
        pipe_name: str = SettingsField(
            "", hot=True, max_length=256, description="Optional named-pipe or Unix-socket override"
        )
        pipe_timeout_seconds: float = SettingsField(
            1.0, hot=True, ge=0.1, le=4.0, description="Per-attempt pipe timeout"
        )
        probe_timeout_seconds: float = SettingsField(
            4.0, hot=True, ge=0.5, le=8.0, description="Total pipe probe timeout"
        )
        pipe_retry_delay_ms: int = SettingsField(
            120, hot=True, ge=0, le=2000, description="Delay between bounded pipe retries"
        )

    def __init__(self, ctx: Any) -> None:
        super().__init__(ctx)
        self._settings = self.Settings()
        self._manager = ControlCenterManager()
        self._pipe = NamedPipeClient()

    def _manager_config(self) -> ControlCenterConfig:
        return ControlCenterConfig(
            executable_path=self._settings.executable_path,
            development_executable_path=self._settings.development_executable_path,
        )

    def _pipe_config(self) -> PipeConfig:
        return PipeConfig(
            pipe_name=self._settings.pipe_name,
            attempt_timeout_seconds=self._settings.pipe_timeout_seconds,
            total_timeout_seconds=self._settings.probe_timeout_seconds,
            retry_delay_seconds=self._settings.pipe_retry_delay_ms / 1000.0,
        )

    async def _reload_config(self) -> None:
        raw = await self.config.dump(timeout=5.0)
        section = raw.get("neko_control_center", {}) if isinstance(raw, dict) else {}
        try:
            self._settings = self.Settings.model_validate(section if isinstance(section, dict) else {})
        except ValidationError:
            self._settings = self.Settings()
            self.logger.warning("Invalid control-center configuration; using safe defaults")

    @lifecycle(id="startup")
    async def startup(self, **_):
        await self._reload_config()
        launch: dict[str, Any] | None = None
        error_code: str | None = None
        if self._settings.auto_start:
            try:
                launch = (await self._manager.start(self._manager_config())).as_dict()
            except ExecutableNotFoundError:
                error_code = "executable_not_found"
                self.logger.warning("Control-center auto-start skipped: executable_not_found")
            except OSError:
                error_code = "launch_failed"
                self.logger.warning("Control-center auto-start failed: launch_failed")
        return Ok({"status": "ready", "launch": launch, "error": error_code})

    @lifecycle(id="shutdown")
    async def shutdown(self, **_):
        managed_running = self._manager.status().managed
        await self._manager.shutdown()
        native = await self._safe_native_state()
        return Ok({"status": "stopped", "center_running": managed_running or native.available})

    @lifecycle(id="reload")
    async def on_reload(self, **_):
        managed_running = self._manager.status().managed
        await self._manager.shutdown()
        native = await self._safe_native_state()
        return Ok({"status": "reloaded", "center_running": managed_running or native.available})

    @lifecycle(id="config_change")
    async def on_config_change(self, **_):
        await self._reload_config()
        return Ok({"status": "reloaded"})

    async def _safe_native_state(self) -> NativeState:
        try:
            return await self._pipe.probe_state(self._pipe_config())
        except Exception as exc:
            self.logger.warning("Control-center pipe probe failed: %s", type(exc).__name__)
            return NativeState(False, probed_at="", error_code="probe_failed")

    def _executable_for_display(self) -> tuple[str | None, bool]:
        try:
            return str(resolve_executable(self._manager_config()).path), True
        except ExecutableNotFoundError as exc:
            fallback = self._settings.executable_path or self._settings.development_executable_path or exc.path
            return fallback, False

    async def _build_state(self, native: NativeState | None = None) -> dict[str, Any]:
        if native is None:
            native = await self._safe_native_state()
        managed = self._manager.status()
        executable, executable_exists = self._executable_for_display()
        candidates = self._pipe_config().candidates
        mutation_supported = native.available and bool(candidates) and native.pipe_name == candidates[0]
        is_windows = current_platform() == "windows"
        if managed.managed:
            mode = "managed"
        elif native.available:
            mode = "attached"
        else:
            mode = "detached"
        return {
            "mode": mode,
            "platform": current_platform(),
            "transport": "named_pipe" if is_windows else "unix_socket",
            "running": native.available,
            "managed": managed.as_dict(),
            "native": native.as_dict(),
            "executable": executable,
            "executable_exists": executable_exists,
            "install_directory": os.path.dirname(executable) if executable else None,
            "config": self._settings.model_dump(),
            "capabilities": {
                "native_state": native.available,
                "module_refresh": mutation_supported,
                "check_update": mutation_supported,
                "open_center": executable_exists,
                "open_install_directory": executable_exists,
                "windows_modules": is_windows,
                "windows_software_update": is_windows and mutation_supported,
            },
            "supported_pipe_commands": ["state", "moduleRefresh", "checkUpdate"],
            "logs": self._manager.events(),
        }

    @ui.context(id="status", title=tr("panel.title", default="N.E.K.O 控制中心"))
    async def get_status_ui_context(self) -> dict[str, Any]:
        return await self._build_state()

    @plugin_entry(
        id="status",
        name=tr("entries.status.name", default="控制中心状态"),
        description=tr("entries.status.description", default="读取控制中心状态与管理模式"),
        timeout=10.0,
    )
    async def status_entry(self, **_):
        return Ok(await self._build_state())

    @ui.action(id="start_center", label=tr("actions.start_center.label", default="启动 / 唤醒控制中心"))
    @plugin_entry(
        id="start_center",
        name=tr("entries.start_center.name", default="启动控制中心"),
        description=tr("entries.start_center.description", default="启动已安装的控制中心，不复制其文件"),
        timeout=10.0,
    )
    async def start_center(self, **_):
        native = await self._safe_native_state()
        if native.available:
            state = await self._build_state(native)
            state["launch"] = None
            state["start_pending"] = False
            state["already_running"] = True
            return Ok(state)

        managed = self._manager.status()
        launched = None
        try:
            if not managed.managed:
                launched = await self._manager.start(self._manager_config())
            else:
                launched = managed
        except ExecutableNotFoundError:
            return Err(SdkError("executable_not_found"))
        except OSError:
            return Err(SdkError("launch_failed"))

        if not native.available:
            short_config = PipeConfig(
                pipe_name=self._settings.pipe_name,
                attempt_timeout_seconds=min(self._settings.pipe_timeout_seconds, 0.5),
                total_timeout_seconds=1.0,
                retry_delay_seconds=0.15,
            )
            await asyncio.sleep(0.35)
            try:
                native = await self._pipe.probe_state(short_config)
            except Exception as exc:
                self.logger.warning("Control-center post-launch probe failed: %s", type(exc).__name__)
        state = await self._build_state(native)
        state["launch"] = launched.as_dict() if launched is not None else None
        state["start_pending"] = not native.available
        state["already_running"] = False
        return Ok(state)

    @ui.action(id="reload_modules", label=tr("actions.reload_modules.label", default="重载模块"))
    @plugin_entry(
        id="reload_modules",
        name=tr("entries.reload_modules.name", default="重载控制中心模块"),
        description=tr("entries.reload_modules.description", default="调用现有 moduleRefresh 协议命令"),
        timeout=10.0,
    )
    async def reload_modules(self, **_):
        result = await self._pipe.send_command("moduleRefresh", config=self._pipe_config())
        if not result.ok:
            return Err(SdkError(result.error_code or "command_failed"))
        return Ok({"command": result.command, "pipe_name": result.pipe_name, "attempts": result.attempts})

    @ui.action(id="check_updates", label=tr("actions.check_updates.label", default="检查更新"))
    @plugin_entry(
        id="check_updates",
        name=tr("entries.check_updates.name", default="检查控制中心更新"),
        description=tr("entries.check_updates.description", default="调用现有 checkUpdate 协议命令"),
        timeout=10.0,
    )
    async def check_updates(self, **_):
        result = await self._pipe.send_command("checkUpdate", config=self._pipe_config())
        if not result.ok:
            return Err(SdkError(result.error_code or "command_failed"))
        return Ok({"command": result.command, "pipe_name": result.pipe_name, "attempts": result.attempts})

    @ui.action(id="open_install_directory", label=tr("actions.open_directory.label", default="打开安装目录"))
    @plugin_entry(
        id="open_install_directory",
        name=tr("entries.open_directory.name", default="打开安装目录"),
        description=tr("entries.open_directory.description", default="在文件管理器中显示控制中心所在目录"),
        timeout=10.0,
    )
    async def open_install_directory(self, **_):
        try:
            directory = self._manager.installation_directory(self._manager_config())
        except ExecutableNotFoundError:
            return Err(SdkError("executable_not_found"))
        try:
            if os.name == "nt":
                await asyncio.to_thread(os.startfile, str(directory))
            else:
                opener = shutil.which("open") if sys.platform == "darwin" else shutil.which("xdg-open")
                if opener is None:
                    return Err(SdkError("opener_unavailable"))
                await asyncio.create_subprocess_exec(
                    opener,
                    str(directory),
                    stdin=asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                )
        except OSError:
            return Err(SdkError("open_directory_failed"))
        return Ok({"directory": str(directory)})

    @ui.action(id="update_config", label=tr("actions.update_config.label", default="保存配置"))
    @plugin_entry(
        id="update_config",
        name=tr("entries.update_config.name", default="更新控制中心配置"),
        description=tr("entries.update_config.description", default="保存安装路径、管道与自动启动设置"),
        params=ConfigUpdate,
        timeout=10.0,
    )
    async def update_config(self, params: ConfigUpdate, **_):
        try:
            await self.config.update({"neko_control_center": params.model_dump()})
        except Exception as exc:
            self.logger.warning("Control-center config update failed: %s", type(exc).__name__)
            return Err(SdkError("config_update_failed"))
        await self._reload_config()
        return Ok({"config": self._settings.model_dump(), "restart_required_for_auto_start": True})
