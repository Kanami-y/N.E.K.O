# 灵犀计划•部分•灵动岛N.E.K.O 控制中心插件

灵犀计划•部分•灵动岛N.E.K.O 控制中心（下文简称“控制中心”）的可选启动器、状态面板与安全 IPC 操作入口。市场包不内嵌或下载控制中心二进制；离线自包含包可携带 Windows 便携运行库。安装、模块管理和完整 UI 仍由控制中心自身提供。

An optional launcher, status panel, and safe IPC action surface for the standalone 灵犀计划•部分•灵动岛N.E.K.O Control Center. It supports the Windows legacy protocol and the cross-platform Tauri protocol without bundling control-center binaries or reimplementing its UI.

## 功能边界

- 定位并启动用户已经安装的 Windows 控制中心或跨平台 Tauri 构建。
- 通过 Windows 命名管道或 Unix domain socket 读取状态：版本、原生进程 PID、模块就绪状态、数据目录、模块错误、overlay 可见性和组件统计等。
- 旧 Windows 协议只调用 `state`、`settings`、`moduleRefresh`、`checkUpdate`；Tauri 协议只调用其已注册的命令。回退管道不再因名称而被永久禁用，但仍受协议 allowlist 约束。
- Tauri 支持时显示 overlay 状态，并可调用 `set_overlay_visible`、`open_overlay_settings`、`test_notification` 与 `get_system_metrics`；旧 Tauri 没有 overlay 时明确显示“不支持”。
- 显示“由本插件启动”“附着到已有实例”“未探测到实例”三种模式。
- 插件停止或重载时只释放插件的启动记录，不终止、不强杀控制中心；用户手动启动的实例始终不受影响。
- 不猜测协议未提供的命令；控制中心缺少对应命令时返回明确的 `unsupported`，不会发送到其他协议。

The `processId` returned by the native pipe belongs to the native background process, not the Center UI process. Tauri may return `null` for both `processId` and `moduleReady`; the plugin preserves that unknown value rather than fabricating a Windows module state. A missing or unresponsive pipe is shown as **unknown**, not as a crash.

## 安装版与便携版

### 安装版

留空 `executable_path`，插件会读取当前用户的 `%LOCALAPPDATA%`，默认查找：

```text
%LOCALAPPDATA%\Programs\NekoControlCenter\NekoControlCenter.exe
```

### 便携版

把完整控制中心目录解压到任意位置，并在插件配置中填写 exe 的绝对路径。便携版不能只复制单个 exe；它依赖同目录的资源与运行时文件。

### Windows 自包含插件包

使用 `scripts/build_self_contained.py` 把 Windows 便携包注入 `.neko-plugin` 的 `runtime/windows/`。插件会优先启动内置 exe，无需单独安装控制中心。该包只用于离线或内部分发，体积较大且不满足插件市场二进制限制。

脚本会排除可再生成的 `Assets/ShaderCache/`，避免 Windows 未开启长路径支持时安装失败。如果目标 N.E.K.O 已内置 `neko_control_center`，同 ID 包会被视为内置插件覆盖并拒绝导入；请使用交付的 `neko_control_center_runtime-self-contained.neko-plugin`（独立 ID），或停用内置插件后再导入同 ID 包。

```toml
[neko_control_center]
executable_path = "D:\\Apps\\NekoControlCenter\\NekoControlCenter.exe"
auto_start = false
```

开发构建可填写 `development_executable_path`。优先级为：`executable_path` → `development_executable_path` → 安装版默认路径。

Linux/macOS 的 Tauri 构建可在 `executable_path` 中填写实际可执行文件路径；插件不会下载或内置该构建。

## 首次启用

1. 先安装并至少手动运行一次灵犀计划•部分•灵动岛N.E.K.O 控制中心，确认其自身 UI 正常。
2. 在 N.E.K.O 插件页启用本插件。默认不会自动启动控制中心。
3. 打开“灵犀计划•部分•灵动岛N.E.K.O 控制中心”面板。如果显示“未探测到实例”，点击“启动 / 唤醒”。
4. 如果已经存在原生实例，插件只附着并读取状态，不会重复启动。
5. 如需插件启动时自动拉起控制中心，再打开“自动启动”并保存；该设置对下一次插件启动生效。

首次安装时不会修改 N.E.K.O host，也不会写入控制中心的数据目录。

## 面板结构

- **总览与状态卡**：页面标题使用完整品牌名，Hero 汇总管理模式、原生连接、协议与平台；状态卡突出模块就绪状态和原生进程 PID。
- **灵动岛 / 浮窗状态**：集中展示可见性、组件数量、桌面组件数与显示器，并保留显示、隐藏、设置和测试通知操作。
- **启动与维护**：集中放置“启动 / 唤醒”、重载模块、检查更新、打开安装目录和刷新状态。
- **运行数据与 IPC 连接**：分开呈现可执行文件、安装目录、数据目录、版本，以及协议、管道或 Unix socket、传输方式和支持的命令。
- **模块与平台能力**：按当前协议和平台展示可用能力，不把 Windows 专属能力伪造成 Unix 能力。
- **设置**：按“安装路径”“IPC 与超时”“启动与浮窗”分组，所有字段继续通过原有 `update_config` 调用保存。

## 权限说明

- `system.process:spawn`：启动用户已安装的控制中心；在 Windows 上打开安装目录。
- `system.fs:read`：检查可执行文件是否存在并读取只读状态端点。
- `system.fs:write`：向现有命名管道或 Unix socket 写入协议请求，并通过 SDK 保存插件配置。
- `system.env:read`：读取 `LOCALAPPDATA`（Windows）或运行时目录环境变量（Unix）以定位构建。

插件不声明也不使用 `system.config:write`；配置通过公开 SDK 的配置接口更新。IPC 客户端只使用 Python 标准库，不加载控制中心 DLL。

## 协议与能力探测

Windows 默认按顺序探测：

```text
\\.\pipe\NekoControlCenter.Native.Settings.v1
\\.\pipe\LyricIsland.Native.Settings.v1
```

Unix 默认使用当前运行时目录中的 `neko-control-center.sock`。两个平台共享 `.v1` 端点命名，但端点名称不代表协议，也不会授予写权限。

请求是一行 JSON，例如：

```json
{"version":1,"command":"state","value":null}
```

状态探测是只读的：Windows 先发 `state`，失败后尝试 `get_state`；Unix 顺序相反。只有完整解析成功才确定协议：

- `legacy-windows-v1`：严格保持旧响应校验，只允许 `state`、`settings`、`moduleRefresh`、`checkUpdate`。
- `tauri-v1`：要求 `{version:1,ok:true,value:{...},error:null}` 信封；`processId` 与 `moduleReady` 可为 `null`，overlay 可缺省。

未识别、混合或格式错误的响应不会触发任何变更命令。协议请求与响应有大小限制，读取有超时与有限重试；已经送达的变更命令失败后不会重放。

## Overlay 配置

- `overlay_status_poll_seconds`：运行中按指定间隔刷新 overlay 状态，默认 `0`（关闭主动轮询）。
- `overlay_default_visible`：面板优先显示“显示”还是“隐藏”按钮，默认 `true`；保存配置不会自动改变 overlay 可见性。

## 故障排查

| 现象 | 处理 |
| --- | --- |
| `executable_not_found` | 安装控制中心，或在配置中填写正确的可执行文件绝对路径。 |
| 便携版无法启动 | 保留完整目录结构，不要只复制 exe。 |
| 状态显示 unknown | 先手动运行控制中心；检查命名管道或 Unix socket，确认不是权限或版本兼容问题。 |
| `pipe_busy` / `pipe_timeout` | 稍后刷新；必要时调大总探测超时，但不要超过面板允许的 8 秒。 |
| 模块未就绪 | 查看面板中的模块错误数量，在控制中心自身 UI 中排查具体模块。 |
| Overlay 显示不支持 | 当前 Tauri 构建尚未提供 overlay 状态或命令；请升级控制中心。 |
| 操作返回 unsupported | 当前协议没有该命令，插件不会回退到其他协议发送。 |
| 点击启动后仍是 unknown | 启动已交给控制中心，但管道尚未就绪；稍后刷新。不要重复打开多个便携版副本。 |
| 停止插件后控制中心仍在运行 | 这是预期行为。插件不会终止用户的控制中心。 |

## 开发与验证

从 N.E.K.O 仓库根目录运行：

```bash
python3 -m plugin.neko_plugin_cli.cli check neko_control_center
python3 -m plugin.neko_plugin_cli.cli lint neko_control_center
python3 -m plugin.neko_plugin_cli.cli sync neko_control_center --clean
python3 -m plugin.neko_plugin_cli.cli precheck neko_control_center
python3 -m plugin.neko_plugin_cli.cli check neko_control_center --release
python3 -m plugin.neko_plugin_cli.cli build neko_control_center
```

测试：

```bash
python3 -m pytest -q plugin/plugins/neko_control_center/tests
```

构建市场包时请使用已安装 `pyzmq` 与 `packaging` 的 Python 环境；`sync` 会生成空的 `vendor/`，若该目录存在，最终 `build` 前应删除它，以确保 `plugin.meta.json` 被重新生成并打入包内。

发布到插件市场时，仓库名约定为 `n.e.k.o_plugin_neko_control_center`，发布标签为 `v<version>`。
