from __future__ import annotations

import inspect
import json
import logging
import re
import tomllib
from pathlib import Path

import pytest
from plugin.plugins.neko_control_center import NekoControlCenterPlugin
from plugin.plugins.neko_control_center.manager import ControlCenterManager
from plugin.plugins.neko_control_center.pipe import DEFAULT_PIPE_NAMES, NamedPipeClient
from test_pipe import FakeTransport, state_response

PLUGIN_DIR = Path(__file__).resolve().parents[1]


def make_plugin() -> NekoControlCenterPlugin:
    plugin = object.__new__(NekoControlCenterPlugin)
    plugin._settings = NekoControlCenterPlugin.Settings()
    plugin._settings.pipe_name = DEFAULT_PIPE_NAMES[0]
    plugin._manager = ControlCenterManager()
    plugin._pipe = NamedPipeClient(FakeTransport({DEFAULT_PIPE_NAMES[0]: [state_response()]}))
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
    assert state["supported_pipe_commands"] == ["state", "moduleRefresh", "checkUpdate"]


@pytest.mark.asyncio
async def test_legacy_pipe_is_read_only_for_unverified_commands() -> None:
    plugin = make_plugin()
    plugin._settings.pipe_name = ""
    plugin._pipe = NamedPipeClient(FakeTransport({DEFAULT_PIPE_NAMES[1]: [state_response()]}), platform_name="windows")

    result = await plugin.status_entry()

    assert result.is_ok()
    capabilities = result.value["capabilities"]
    assert capabilities["native_state"] is True
    assert capabilities["module_refresh"] is False
    assert capabilities["check_update"] is False


@pytest.mark.asyncio
async def test_reload_modules_uses_existing_protocol_command() -> None:
    plugin = make_plugin()

    result = await plugin.reload_modules()

    assert result.is_ok()
    assert result.value["command"] == "moduleRefresh"


@pytest.mark.asyncio
async def test_shutdown_does_not_require_a_running_center() -> None:
    plugin = make_plugin()
    result = await plugin.shutdown()
    assert result.is_ok()
    assert result.value["center_running"] is True


@pytest.mark.asyncio
async def test_start_center_attaches_without_relaunching(monkeypatch) -> None:
    plugin = make_plugin()

    async def unexpected_start(*args, **kwargs):
        raise AssertionError("an available native center must not be relaunched")

    monkeypatch.setattr(plugin._manager, "start", unexpected_start)
    result = await plugin.start_center()
    assert result.is_ok()
    assert result.value["mode"] == "attached"
    assert result.value["launch"] is None
    assert result.value["already_running"] is True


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
    response = state_response()
    response.pop("moduleReady")
    response.pop("moduleErrors")
    socket_path = "/run/user/1000/neko-control-center.sock"
    plugin._pipe = NamedPipeClient(FakeTransport({socket_path: [response]}))
    plugin._settings.pipe_name = socket_path

    result = await plugin.status_entry()

    state = result.value
    assert state["platform"] == "linux"
    assert state["transport"] == "unix_socket"
    assert state["native"]["module_ready"] is None
    assert state["native"]["module_errors"] == {}
    assert state["capabilities"]["windows_modules"] is False
    assert state["capabilities"]["windows_software_update"] is False


def test_all_locales_have_matching_keys() -> None:
    locales = [
        json.loads((PLUGIN_DIR / "locales" / name).read_text(encoding="utf-8"))
        for name in ("zh-CN.json", "en.json", "zh-TW.json")
    ]
    assert set(locales[0]) == set(locales[1]) == set(locales[2])
