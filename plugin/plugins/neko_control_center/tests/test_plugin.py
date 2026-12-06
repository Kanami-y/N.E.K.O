from __future__ import annotations

import inspect
import json
import logging
import re
import tomllib
from pathlib import Path

import plugin.plugins.neko_control_center as center_module
import pytest
from plugin.plugins.neko_control_center import NekoControlCenterPlugin, OverlayVisibilityUpdate
from plugin.plugins.neko_control_center.manager import ControlCenterManager
from plugin.plugins.neko_control_center.pipe import DEFAULT_PIPE_NAMES, NamedPipeClient
from test_pipe import FakeTransport, state_response, tauri_response
from tests.fake_clock import patch_module_clock

PLUGIN_DIR = Path(__file__).resolve().parents[1]


def make_plugin() -> NekoControlCenterPlugin:
    plugin = object.__new__(NekoControlCenterPlugin)
    plugin._settings = NekoControlCenterPlugin.Settings()
    plugin._settings.pipe_name = DEFAULT_PIPE_NAMES[0]
    plugin._manager = ControlCenterManager()
    plugin._pipe = NamedPipeClient(FakeTransport({DEFAULT_PIPE_NAMES[0]: [state_response()]}), platform_name="windows")
    plugin.logger = logging.getLogger("neko-control-center-test")
    return plugin


@pytest.mark.asyncio
async def test_status_entry_reports_attached_native_state() -> None:
    plugin = make_plugin()

    result = await plugin.status_entry()

    assert result.is_ok()
    state = result.value
    assert state["mode"] == "attached"
    assert state["running"] is True
    assert state["native"]["native_process_id"] == 1234
    assert state["native"]["version"] == "5.4.0"
    assert state["capabilities"]["module_refresh"] is True
    assert state["supported_pipe_commands"] == ["state", "settings", "checkUpdate", "moduleRefresh"]


@pytest.mark.asyncio
async def test_legacy_fallback_pipe_uses_protocol_allowlist() -> None:
    plugin = make_plugin()
    plugin._settings.pipe_name = ""
    plugin._pipe = NamedPipeClient(FakeTransport({DEFAULT_PIPE_NAMES[1]: [state_response()]}), platform_name="windows")

    result = await plugin.status_entry()

    assert result.is_ok()
    capabilities = result.value["capabilities"]
    assert capabilities["native_state"] is True
    assert capabilities["module_refresh"] is True
    assert capabilities["check_update"] is True
    assert result.value["supported_pipe_commands"] == ["state", "settings", "checkUpdate", "moduleRefresh"]


@pytest.mark.asyncio
async def test_reload_modules_uses_existing_protocol_command() -> None:
    plugin = make_plugin()
    plugin._pipe = NamedPipeClient(
        FakeTransport({DEFAULT_PIPE_NAMES[0]: [state_response(), {"success": True}, state_response()]}),
        platform_name="windows",
    )

    result = await plugin.reload_modules()

    assert result.is_ok()
    assert result.value["command"] == "moduleRefresh"
    assert result.value["module_ready"] is True


@pytest.mark.asyncio
async def test_shutdown_does_not_require_a_running_center() -> None:
    plugin = make_plugin()
    result = await plugin.shutdown()
    assert result.is_ok()
    assert result.value["center_running"] is True


@pytest.mark.asyncio
async def test_start_center_attaches_without_relaunching(monkeypatch) -> None:
    plugin = make_plugin()
    plugin._pipe = NamedPipeClient(
        FakeTransport({DEFAULT_PIPE_NAMES[0]: [state_response(), {"success": True}, state_response()]}),
        platform_name="windows",
    )

    async def unexpected_start(*args, **kwargs):
        raise AssertionError("an available native center must not be relaunched")

    monkeypatch.setattr(plugin._manager, "start", unexpected_start)
    result = await plugin.start_center()
    assert result.is_ok()
    assert result.value["mode"] == "attached"
    assert result.value["launch"] is None
    assert result.value["already_running"] is True
    assert result.value["wake_requested"] is True
    assert result.value["wake"]["ok"] is True
    assert result.value["wake"]["command"] == "settings"
    requests = [json.loads(line) for line in plugin._pipe._transport.writes]
    assert requests == [
        {"version": 1, "command": "state", "value": None},
        {"version": 1, "command": "settings", "value": {"page": ""}},
        {"version": 1, "command": "state", "value": None},
    ]


@pytest.mark.asyncio
async def test_start_center_wakes_tauri_without_relaunching(monkeypatch) -> None:
    plugin, transport = make_tauri_plugin(
        {"version": 1, "ok": True, "value": None, "error": None},
        tauri_response(),
    )

    async def unexpected_start(*args, **kwargs):
        raise AssertionError("an available native center must not be relaunched")

    monkeypatch.setattr(plugin._manager, "start", unexpected_start)
    result = await plugin.start_center()

    assert result.is_ok()
    assert result.value["mode"] == "attached"
    assert result.value["launch"] is None
    assert result.value["already_running"] is True
    assert result.value["wake"]["ok"] is True
    assert result.value["wake"]["command"] == "show_main_window"
    requests = [json.loads(line) for line in transport.writes]
    assert requests == [
        {"version": 1, "command": "get_state", "value": None},
        {"version": 1, "command": "show_main_window", "value": None},
        {"version": 1, "command": "get_state", "value": None},
    ]


@pytest.mark.asyncio
async def test_start_center_refreshes_state_and_reports_wake_failure(monkeypatch) -> None:
    plugin, transport = make_tauri_plugin(
        {
            "version": 1,
            "ok": False,
            "value": None,
            "error": {"code": "unknown_command", "message": "missing"},
        },
        tauri_response(),
    )

    async def unexpected_start(*args, **kwargs):
        raise AssertionError("an available native center must not be relaunched")

    monkeypatch.setattr(plugin._manager, "start", unexpected_start)
    result = await plugin.start_center()

    assert not result.is_ok()
    assert [json.loads(line)["command"] for line in transport.writes] == [
        "get_state",
        "show_main_window",
        "get_state",
    ]


def test_sdk_entries_are_async() -> None:
    for name in (
        "startup",
        "shutdown",
        "on_reload",
        "on_config_change",
        "get_status_ui_context",
        "status_entry",
        "start_center",
        "reload_modules",
        "check_updates",
        "set_overlay_visible",
        "open_overlay_settings",
        "test_notification",
        "get_system_metrics",
        "open_install_directory",
        "update_config",
    ):
        assert inspect.iscoroutinefunction(getattr(NekoControlCenterPlugin, name)), name


def test_manifest_identity_permissions_and_defaults() -> None:
    manifest = tomllib.loads((PLUGIN_DIR / "plugin.toml").read_text(encoding="utf-8"))
    assert manifest["plugin"]["id"] == "neko_control_center"
    assert manifest["plugin"]["entry"] == "plugin.plugins.neko_control_center:NekoControlCenterPlugin"
    assert manifest["plugin"]["type"] == "plugin"
    assert manifest["plugin_runtime"]["auto_start"] is False
    assert manifest["plugin"]["store"]["enabled"] is False
    assert manifest["neko_control_center"]["auto_start"] is False
    assert manifest["neko_control_center"]["overlay_status_poll_seconds"] == 0.0
    assert manifest["neko_control_center"]["overlay_default_visible"] is True
    permissions = manifest["permissions"]["require"]
    assert {"system.process:spawn", "system.fs:read", "system.fs:write", "system.env:read"} <= set(permissions)
    assert manifest["plugin"]["ui"]["enabled"] is True
    assert manifest["plugin"]["ui"]["panel"][0]["entry"] == "ui/panel.tsx"


def test_locales_have_matching_keys() -> None:
    zh = json.loads((PLUGIN_DIR / "locales" / "zh-CN.json").read_text(encoding="utf-8"))
    en = json.loads((PLUGIN_DIR / "locales" / "en.json").read_text(encoding="utf-8"))
    assert set(zh) == set(en)


def test_hosted_panel_uses_full_api_call_spelling() -> None:
    source = (PLUGIN_DIR / "ui" / "panel.tsx").read_text(encoding="utf-8")
    assert "props.api.call(" in source
    assert "props.api.refresh(" in source
    assert not re.search(r"(?<!props\.)\bapi\.call\(", source)
    assert "useConfirm" in source


@pytest.mark.asyncio
async def test_unix_status_does_not_fabricate_windows_module_state(monkeypatch) -> None:
    plugin = make_plugin()
    monkeypatch.setattr("plugin.plugins.neko_control_center.current_platform", lambda: "linux")
    socket_path = "/run/user/1000/neko-control-center.sock"
    plugin._pipe = NamedPipeClient(FakeTransport({socket_path: [tauri_response()]}), platform_name="linux")
    plugin._settings.pipe_name = socket_path

    result = await plugin.status_entry()

    state = result.value
    assert state["platform"] == "linux"
    assert state["transport"] == "unix_socket"
    assert state["protocol"] == "tauri-v1"
    assert state["native"]["module_ready"] is None
    assert state["native"]["module_errors"] == {}
    assert state["capabilities"]["windows_modules"] is False
    assert state["capabilities"]["windows_software_update"] is False


def make_tauri_plugin(*command_responses: object) -> tuple[NekoControlCenterPlugin, FakeTransport]:
    plugin = make_plugin()
    socket_path = "/run/user/1000/neko-control-center.sock"
    transport = FakeTransport({socket_path: [tauri_response(), *command_responses]})
    plugin._settings.pipe_name = socket_path
    plugin._pipe = NamedPipeClient(transport, platform_name="linux")
    return plugin, transport


@pytest.mark.asyncio
async def test_tauri_status_exposes_overlay_and_protocol_capabilities() -> None:
    plugin, _ = make_tauri_plugin()

    result = await plugin.status_entry()

    assert result.is_ok()
    state = result.value
    assert state["protocol"] == "tauri-v1"
    assert state["protocol_version"] == 1
    assert state["native"]["native_process_id"] is None
    assert state["native"]["module_ready"] is None
    assert state["native"]["island_visible"] is True
    assert state["overlay_status"] == "visible"
    assert state["overlay"]["component_count"] == 3
    assert state["overlay"]["desktop_component_count"] == 1
    assert state["capabilities"]["module_refresh"] is False
    assert state["capabilities"]["overlay_visibility"] is True
    assert state["capabilities"]["open_overlay_settings"] is True
    assert state["capabilities"]["test_notification"] is True
    assert state["capabilities"]["system_metrics"] is True
    assert "moduleRefresh" not in state["supported_pipe_commands"]
    assert "checkUpdate" not in state["supported_pipe_commands"]


@pytest.mark.asyncio
async def test_old_tauri_overlay_actions_are_unsupported_without_mutation() -> None:
    plugin = make_plugin()
    socket_path = "/run/user/1000/neko-control-center.sock"
    old_state = tauri_response({"version": "0.1.0", "settings": {}, "processId": None, "moduleReady": None})
    transport = FakeTransport({socket_path: [old_state, old_state]})
    plugin._settings.pipe_name = socket_path
    plugin._pipe = NamedPipeClient(transport, platform_name="linux")

    result = await plugin.set_overlay_visible(OverlayVisibilityUpdate(visible=True))

    assert not result.is_ok()
    assert [json.loads(line)["command"] for line in transport.writes] == ["get_state"]


@pytest.mark.asyncio
async def test_tauri_overlay_action_sends_visibility_payload() -> None:
    plugin, transport = make_tauri_plugin({"version": 1, "ok": True, "value": None, "error": None})

    result = await plugin.set_overlay_visible(OverlayVisibilityUpdate(visible=False))

    assert result.is_ok()
    assert result.value["command"] == "set_overlay_visible"
    requests = [json.loads(line) for line in transport.writes]
    assert requests[-1] == {"version": 1, "command": "set_overlay_visible", "value": {"visible": False}}


@pytest.mark.asyncio
async def test_tauri_does_not_offer_legacy_module_refresh() -> None:
    plugin, transport = make_tauri_plugin()

    result = await plugin.reload_modules()

    assert not result.is_ok()
    assert [json.loads(line)["command"] for line in transport.writes] == ["get_state"]


@pytest.mark.asyncio
async def test_unix_legacy_without_module_ready_does_not_offer_reload() -> None:
    plugin = make_plugin()
    response = state_response()
    response["moduleReady"] = None
    socket_path = "/run/user/1000/neko-control-center.sock"
    transport = FakeTransport({socket_path: [response, response]})
    plugin._settings.pipe_name = socket_path
    plugin._pipe = NamedPipeClient(transport, platform_name="linux")

    state = await plugin.status_entry()
    result = await plugin.reload_modules()

    assert state.is_ok()
    assert "moduleRefresh" not in state.value["supported_pipe_commands"]
    assert not result.is_ok()
    assert [json.loads(line)["command"] for line in transport.writes] == ["get_state", "get_state"]


def test_pipe_config_is_bounded_by_absolute_deadline(monkeypatch) -> None:
    plugin = make_plugin()
    patch_module_clock(monkeypatch, center_module, monotonic=lambda: 100.0)

    config = plugin._pipe_config(deadline=100.25)

    assert config.attempt_timeout_seconds <= 0.25
    assert config.total_timeout_seconds <= 0.25


@pytest.mark.asyncio
async def test_tauri_check_updates_uses_tauri_command_only() -> None:
    plugin, transport = make_tauri_plugin({"version": 1, "ok": True, "value": {"available": True}, "error": None})

    result = await plugin.check_updates()

    assert result.is_ok()
    assert result.value["command"] == "check_updates"
    assert result.value["value"] == {"available": True}
    assert [json.loads(line)["command"] for line in transport.writes] == ["get_state", "check_updates"]


@pytest.mark.asyncio
async def test_legacy_overlay_action_is_read_only() -> None:
    plugin = make_plugin()

    result = await plugin.set_overlay_visible(OverlayVisibilityUpdate(visible=False))

    assert not result.is_ok()
    assert [json.loads(line)["command"] for line in plugin._pipe._transport.writes] == ["state"]


@pytest.mark.asyncio
async def test_unknown_protocol_never_sends_mutation() -> None:
    plugin = make_plugin()
    path = DEFAULT_PIPE_NAMES[0]
    transport = FakeTransport({path: [{"unexpected": "response"}] * 4})
    plugin._pipe = NamedPipeClient(transport, platform_name="windows")

    result = await plugin.reload_modules()

    assert not result.is_ok()
    assert [json.loads(line)["command"] for line in transport.writes] == ["state", "get_state"]


@pytest.mark.asyncio
async def test_missing_tauri_command_returns_explicit_failure() -> None:
    plugin, transport = make_tauri_plugin({
        "version": 1,
        "ok": False,
        "value": None,
        "error": {"code": "unknown_command", "message": "missing"},
    })

    result = await plugin.open_overlay_settings()

    assert not result.is_ok()
    assert json.loads(transport.writes[-1])["command"] == "open_overlay_settings"


@pytest.mark.asyncio
async def test_tauri_system_metrics_entry_returns_command_value() -> None:
    plugin, _ = make_tauri_plugin({"version": 1, "ok": True, "value": {"cpu_percent": 12}, "error": None})

    result = await plugin.get_system_metrics()

    assert result.is_ok()
    assert result.value["value"] == {"cpu_percent": 12}


def test_all_locales_have_matching_keys() -> None:
    locales = [
        json.loads((PLUGIN_DIR / "locales" / name).read_text(encoding="utf-8"))
        for name in ("zh-CN.json", "en.json", "zh-TW.json")
    ]
    assert set(locales[0]) == set(locales[1]) == set(locales[2])
