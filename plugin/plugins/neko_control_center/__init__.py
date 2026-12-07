"""Optional N.E.K.O control-center launcher, status panel, and safe IPC actions."""

from __future__ import annotations

import asyncio
import os
import shutil
import sys
import time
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
    DEFAULT_PRODUCT_NAME,
    ControlCenterConfig,
    ControlCenterManager,
    ExecutableNotFoundError,
    current_platform,
    resolve_executable,
)
from .pipe import LEGACY_PROTOCOL, TAURI_PROTOCOL, NamedPipeClient, NativeState, PipeConfig

ATTACH_PROBE_TIMEOUT_SECONDS = 1.5
START_CENTER_TIMEOUT_SECONDS = 8.0


class ConfigUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    executable_path: str = Field(default="", max_length=1024)
    development_executable_path: str = Field(default="", max_length=1024)
    auto_start: bool = False
    pipe_name: str = Field(default="", max_length=256)
    pipe_timeout_seconds: float = Field(default=1.0, ge=0.1, le=4.0)
    probe_timeout_seconds: float = Field(default=4.0, ge=0.5, le=8.0)
    pipe_retry_delay_ms: int = Field(default=120, ge=0, le=2000)
    overlay_status_poll_seconds: float = Field(default=0.0, ge=0.0, le=60.0)
    overlay_default_visible: bool = True


class OverlayVisibilityUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    visible: bool = Field(strict=True)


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
        overlay_status_poll_seconds: float = SettingsField(
            0.0,
            hot=True,
            ge=0.0,
            le=60.0,
            description="Overlay status polling interval; 0 disables panel polling",
        )
        overlay_default_visible: bool = SettingsField(
            True,
            hot=True,
            description="Preferred overlay visibility for panel controls; never applied automatically",
        )

    def __init__(self, ctx: Any) -> None:
        super().__init__(ctx)
        self._settings = self.Settings()
        self._manager = ControlCenterManager()
        self._pipe = NamedPipeClient()

    def _manager_config(self) -> ControlCenterConfig:
        bundled = ""
        if current_platform() == "windows":
            candidate = self.plugin_dir / "runtime" / "windows" / "NekoControlCenter.exe"
            if candidate.is_file():
                bundled = str(candidate)
        return ControlCenterConfig(
            executable_path=self._settings.executable_path,
            development_executable_path=self._settings.development_executable_path,
            bundled_executable_path=bundled,
        )

    def _pipe_config(self, *, deadline: float | None = None) -> PipeConfig:
        attempt_timeout = self._settings.pipe_timeout_seconds
        total_timeout = self._settings.probe_timeout_seconds
        if deadline is not None:
            remaining = max(0.05, deadline - time.monotonic())
            attempt_timeout = min(attempt_timeout, remaining)
            total_timeout = min(total_timeout, remaining)
        return PipeConfig(
            pipe_name=self._settings.pipe_name,
            attempt_timeout_seconds=attempt_timeout,
            total_timeout_seconds=total_timeout,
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
                result = await self.start_center()
                if result.is_ok():
                    launch = result.value.get("launch")
                    if result.value.get("wake_requested"):
                        error_code = (result.value.get("wake") or {}).get("error")
                else:
                    error_code = str(result.error)
            except Exception as exc:
                error_code = "launch_failed"
                self.logger.warning("Control-center auto-start failed: %s", type(exc).__name__)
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

    async def _safe_native_state(self, config: PipeConfig | None = None) -> NativeState:
        try:
            return await self._pipe.probe_state(config or self._pipe_config())
        except Exception as exc:
            self.logger.warning("Control-center pipe probe failed: %s", type(exc).__name__)
            platform = current_platform()
            return NativeState(
                False,
                probed_at="",
                error_code="probe_failed",
                platform=platform,
                transport="unix_socket" if platform != "windows" else "named_pipe",
            )

    def _executable_for_display(self) -> tuple[str | None, bool]:
        try:
            return str(resolve_executable(self._manager_config()).path), True
        except ExecutableNotFoundError as exc:
            fallback = self._settings.executable_path or self._settings.development_executable_path or exc.path
            return fallback, False

    def _overlay_action_supported(self, native: NativeState) -> bool:
        return (
            native.available
            and native.protocol == TAURI_PROTOCOL
            and native.overlay_status in {"disabled", "hidden", "visible"}
        )

    def _allowed_commands(self, native: NativeState) -> tuple[str, ...]:
        if not native.available:
            return ()
        if native.protocol == LEGACY_PROTOCOL:
            commands = ["state", "settings", "checkUpdate"]
            if native.module_ready is not None:
                commands.append("moduleRefresh")
            return tuple(commands)
        if native.protocol != TAURI_PROTOCOL:
            return ()
        commands = ["get_state", "get_capabilities", "show_main_window"]
        update_status = native.capability_status("software_update")
        if update_status in {None, "supported", "degraded", "implemented", "based-on-platform"}:
            commands.append("check_updates")
        return tuple(commands)

    async def _run_pipe_command(
        self,
        command: str,
        *,
        native: NativeState | None = None,
        value: Any = None,
        config: PipeConfig | None = None,
    ):
        state = native or await self._safe_native_state()
        allowed = self._allowed_commands(state)
        if command not in allowed:
            return Err(SdkError("unsupported"))
        result = await self._pipe.send_command(
            command,
            value=value,
            config=config or self._pipe_config(),
            protocol=state.protocol,
            allowed_commands=allowed,
            read_only=command in {"check_updates", "get_system_metrics"},
        )
        if not result.ok:
            return Err(SdkError(result.error_code or "command_failed"))
        payload: dict[str, Any] = {
            "command": result.command,
            "pipe_name": result.pipe_name,
            "attempts": result.attempts,
            "protocol": result.protocol,
        }
        if result.value is not None:
            payload["value"] = result.value
        return Ok(payload)

    async def _build_state(self, native: NativeState | None = None) -> dict[str, Any]:
        if native is None:
            native = await self._safe_native_state()
        managed = self._manager.status()
        executable, executable_exists = self._executable_for_display()
        allowed_commands = self._allowed_commands(native)
        overlay_supported = self._overlay_action_supported(native)
        is_windows = current_platform() == "windows"
        if managed.managed:
            mode = "managed"
        elif native.available:
            mode = "attached"
        else:
            mode = "detached"
        overlay = dict(native.overlay or {})
        overlay_status = native.overlay_status if native.available else "unsupported"
        overlay.update({"status": overlay_status, "supported": overlay_supported})
        return {
            "mode": mode,
            "platform": current_platform(),
            "transport": "named_pipe" if is_windows else "unix_socket",
            "running": native.available,
            "managed": managed.as_dict(),
            "native": native.as_dict(),
            "protocol": native.protocol,
            "protocol_version": native.protocol_version,
            "overlay": overlay,
            "overlay_status": overlay_status,
            "executable": executable,
            "executable_exists": executable_exists,
            "install_directory": os.path.dirname(executable) if executable else None,
            "config": self._settings.model_dump(),
            "capabilities": {
                "native_state": native.available,
                "module_refresh": "moduleRefresh" in allowed_commands,
                "check_update": "checkUpdate" in allowed_commands or "check_updates" in allowed_commands,
                "overlay_visibility": "set_overlay_visible" in allowed_commands,
                "open_overlay_settings": "open_overlay_settings" in allowed_commands,
                "test_notification": "test_notification" in allowed_commands,
                "system_metrics": "get_system_metrics" in allowed_commands,
                "open_center": executable_exists or native.available,
                "open_install_directory": executable_exists,
                "windows_modules": is_windows and native.protocol == LEGACY_PROTOCOL,
                "windows_software_update": is_windows and "checkUpdate" in allowed_commands,
            },
            "supported_pipe_commands": list(allowed_commands),
            "logs": self._manager.events(),
        }

    @ui.context(id="status", title=tr("panel.title", default=DEFAULT_PRODUCT_NAME))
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
        deadline = time.monotonic() + START_CENTER_TIMEOUT_SECONDS
        attach_deadline = min(deadline, time.monotonic() + ATTACH_PROBE_TIMEOUT_SECONDS)
        native = await self._safe_native_state(self._pipe_config(deadline=attach_deadline))
        if native.available:
            wake = await self._pipe.wake(self._pipe_config(deadline=deadline), native=native)
            refreshed = await self._safe_native_state(self._pipe_config(deadline=deadline))
            state = await self._build_state(native)
            if refreshed.available:
                native = refreshed
                state = await self._build_state(native)
            state["launch"] = None
            state["start_pending"] = False
            state["already_running"] = True
            state["wake_requested"] = True
            state["wake"] = {
                "ok": wake.ok,
                "command": wake.command,
                "pipe_name": wake.pipe_name,
                "attempts": wake.attempts,
                "error": wake.error_code,
                "protocol": wake.protocol,
            }
            state["wake_accepted"] = wake.ok
            state["ui_visible"] = native.ui_visible if wake.ok and refreshed.available else None
            if not wake.ok:
                return Err(SdkError(wake.error_code or "wake_failed"))
            return Ok(state)

        try:
            launched = await self._manager.start(self._manager_config())
        except ExecutableNotFoundError:
            return Err(SdkError("executable_not_found"))
        except OSError:
            return Err(SdkError("launch_failed"))

        # An 8-second Windows two-pipe probe must not consume the launch budget.
        # Poll the remaining budget so a cold native process can create its IPC.
        while True:
            if not self._manager.status().managed:
                return Err(SdkError("launch_failed"))
            if time.monotonic() >= deadline:
                break
            poll_deadline = min(deadline, time.monotonic() + 0.5)
            native = await self._safe_native_state(self._pipe_config(deadline=poll_deadline))
            if native.available:
                break
            await asyncio.sleep(min(max(0.05, self._settings.pipe_retry_delay_ms / 1000.0), 0.15))

        state = await self._build_state(native)
        state["launch"] = launched.as_dict() if launched is not None else None
        state["start_pending"] = not native.available
        state["already_running"] = False
        state["wake_requested"] = False
        state["launch_created"] = bool(launched and launched.launched)
        state["wake_accepted"] = None
        state["ui_visible"] = None
        if native.available:
            wake = await self._pipe.wake(self._pipe_config(deadline=deadline), native=native)
            state["wake"] = {
                "ok": wake.ok,
                "command": wake.command,
                "pipe_name": wake.pipe_name,
                "attempts": wake.attempts,
                "error": wake.error_code,
                "protocol": wake.protocol,
            }
            state["wake_accepted"] = wake.ok
            state["ui_visible"] = None
        return Ok(state)

    @ui.action(id="reload_modules", label=tr("actions.reload_modules.label", default="重载模块"))
    @plugin_entry(
        id="reload_modules",
        name=tr("entries.reload_modules.name", default="重载控制中心模块"),
        description=tr("entries.reload_modules.description", default="调用现有 moduleRefresh 协议命令"),
        timeout=10.0,
    )
    async def reload_modules(self, **_):
        deadline = time.monotonic() + 8.0
        native = await self._safe_native_state(self._pipe_config(deadline=deadline))
        config = self._pipe_config(deadline=deadline)
        result = await self._run_pipe_command("moduleRefresh", native=native, config=config)
        if result.is_err():
            return result
        while time.monotonic() < deadline:
            native = await self._safe_native_state(self._pipe_config(deadline=deadline))
            if native.module_ready is True:
                payload = dict(result.value or {})
                payload["module_ready"] = True
                return Ok(payload)
            await asyncio.sleep(min(0.25, max(0.0, deadline - time.monotonic())))
        return Err(SdkError("modules_not_ready"))

    @ui.action(id="check_updates", label=tr("actions.check_updates.label", default="检查更新"))
    @plugin_entry(
        id="check_updates",
        name=tr("entries.check_updates.name", default="检查控制中心更新"),
        description=tr("entries.check_updates.description", default="调用现有 checkUpdate 协议命令"),
        timeout=10.0,
    )
    async def check_updates(self, **_):
        native = await self._safe_native_state()
        if native.protocol == TAURI_PROTOCOL:
            status = native.capability_status("software_update")
            if status is not None and status not in {"supported", "degraded", "implemented", "based-on-platform"}:
                return Err(SdkError("unsupported"))
        command = "check_updates" if native.protocol == TAURI_PROTOCOL else "checkUpdate"
        return await self._run_pipe_command(command, native=native)

    @ui.action(id="set_overlay_visible", label=tr("actions.set_overlay_visible.label", default="显示 / 隐藏浮窗"))
    @plugin_entry(
        id="set_overlay_visible",
        name=tr("entries.set_overlay_visible.name", default="设置浮窗显示状态"),
        description=tr("entries.set_overlay_visible.description", default="在 Tauri 控制中心支持时显示或隐藏浮窗"),
        params=OverlayVisibilityUpdate,
        timeout=10.0,
    )
    async def set_overlay_visible(self, params: OverlayVisibilityUpdate, **_):
        return await self._run_pipe_command(
            "set_overlay_visible",
            value={"visible": params.visible},
        )

    @ui.action(id="open_overlay_settings", label=tr("actions.open_overlay_settings.label", default="浮窗设置"))
    @plugin_entry(
        id="open_overlay_settings",
        name=tr("entries.open_overlay_settings.name", default="打开浮窗设置"),
        description=tr("entries.open_overlay_settings.description", default="打开 Tauri 控制中心的浮窗设置"),
        timeout=10.0,
    )
    async def open_overlay_settings(self, **_):
        return await self._run_pipe_command("open_overlay_settings")

    @ui.action(id="test_notification", label=tr("actions.test_notification.label", default="测试通知"))
    @plugin_entry(
        id="test_notification",
        name=tr("entries.test_notification.name", default="测试控制中心通知"),
        description=tr("entries.test_notification.description", default="请求 Tauri 控制中心发送测试通知"),
        timeout=10.0,
    )
    async def test_notification(self, **_):
        return await self._run_pipe_command("test_notification")

    @plugin_entry(
        id="get_system_metrics",
        name=tr("entries.get_system_metrics.name", default="读取系统指标"),
        description=tr("entries.get_system_metrics.description", default="读取 Tauri 控制中心提供的系统指标"),
        timeout=10.0,
    )
    async def get_system_metrics(self, **_):
        return await self._run_pipe_command("get_system_metrics")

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
