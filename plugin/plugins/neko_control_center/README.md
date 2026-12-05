# N.E.K.O 控制中心插件

可选的 N.E.K.O 控制中心启动器与只读状态面板。它不内嵌或下载控制中心二进制，也不复制控制中心的 15 个 DLL 功能；安装、模块管理、更新和完整 UI 仍由控制中心自身提供。

An optional launcher and read-only status panel for the standalone N.E.K.O Control Center. It does not bundle the control-center binaries or reimplement its UI/features.

## 功能边界

- 定位并启动用户已经安装的 `NekoControlCenter.exe`。
- 通过现有 Windows 命名管道读取原生状态：版本、原生进程 PID、模块就绪状态、数据目录、模块初始化错误等。
- 在当前 `.v1` 管道上调用控制中心协议明确支持的 `moduleRefresh` 与 `checkUpdate`；回退管道保持只读。
- 显示“由本插件启动”“附着到已有实例”“未探测到实例”三种模式。
- 插件停止或重载时只释放插件的启动记录，不终止、不强杀控制中心；用户手动启动的实例始终不受影响。
- 不实现 `open_settings` 或 `reload_modules` 管道命令，因为现有协议没有这两个命令。打开设置请使用控制中心自身 UI。

The `processId` returned by the native pipe belongs to the native background process, not the Center UI process. A missing or unresponsive pipe is shown as **unknown**, not as a crash.

## 安装版与便携版

### 安装版

留空 `executable_path`，插件会读取当前用户的 `%LOCALAPPDATA%`，默认查找：

```text
%LOCALAPPDATA%\Programs\NekoControlCenter\NekoControlCenter.exe
```

### 便携版

把完整控制中心目录解压到任意位置，并在插件配置中填写 exe 的绝对路径。便携版不能只复制单个 exe；它依赖同目录的资源与运行时文件。

```toml
[neko_control_center]
executable_path = "D:\\Apps\\NekoControlCenter\\NekoControlCenter.exe"
auto_start = false
```

开发构建可填写 `development_executable_path`。优先级为：`executable_path` → `development_executable_path` → 安装版默认路径。

## 首次启用

1. 先安装并至少手动运行一次 N.E.K.O 控制中心，确认其自身 UI 正常。
2. 在 N.E.K.O 插件页启用本插件。默认不会自动启动控制中心。
3. 打开“N.E.K.O 控制中心”面板。如果显示“未探测到实例”，点击“启动 / 唤醒控制中心”。
4. 如果已经存在原生实例，插件只附着并读取状态，不会重复启动。
5. 如需插件启动时自动拉起控制中心，再打开“自动启动”并保存；该设置对下一次插件启动生效。

首次安装时不会修改 N.E.K.O host，也不会写入控制中心的数据目录。

## 权限说明

- `system.process:spawn`：启动用户已安装的控制中心；在 Windows 上打开安装目录。
- `system.fs:read`：检查 exe 是否存在并读取只读状态管道。
- `system.fs:write`：向现有命名管道写入协议请求，并通过 SDK 保存插件配置。
- `system.env:read`：读取 `LOCALAPPDATA` 以定位当前用户的安装版。

插件不声明也不使用 `system.config:write`；配置通过公开 SDK 的配置接口更新。命名管道客户端只使用 Python 标准库与 Windows API，不加载控制中心 DLL。

## 协议与能力探测

默认按顺序探测：

```text
\\.\pipe\NekoControlCenter.Native.Settings.v1
\\.\pipe\LyricIsland.Native.Settings.v1
```

请求是一行 JSON，例如：

```json
{"version":1,"command":"state","value":null}
```

当前源码确认 `.v1` 支持 `state`、`moduleRefresh`、`checkUpdate`；旧品牌回退管道只用于状态读取，其变更命令未经验证，因此面板会禁用。未确认的 `.v2` 管道和 `open_settings` 命令不会被猜测或启用。协议请求与响应有大小限制，读取有超时与有限重试；已经送达的变更命令失败后不会重放。

## 故障排查

| 现象 | 处理 |
| --- | --- |
| `executable_not_found` | 安装控制中心，或在配置中填写正确的 exe 绝对路径。 |
| 便携版无法启动 | 保留完整目录结构，不要只复制 exe。 |
| 状态显示 unknown | 先手动运行控制中心；检查是否有同名原生管道，确认不是权限或版本兼容问题。 |
| `pipe_busy` / `pipe_timeout` | 稍后刷新；必要时调大总探测超时，但不要超过面板允许的 8 秒。 |
| 模块未就绪 | 查看面板中的模块错误数量，在控制中心自身 UI 中排查具体模块。 |
| 点击启动后仍是 unknown | 启动已交给控制中心，但管道尚未就绪；稍后刷新。不要重复打开多个便携版副本。 |
| 停止插件后控制中心仍在运行 | 这是预期行为。插件不会终止用户的控制中心。 |

## 开发与验证

从 N.E.K.O 仓库根目录运行：

```bash
python3 -m plugin.neko_plugin_cli.cli check neko_control_center
python3 -m plugin.neko_plugin_cli.cli lint neko_control_center
python3 -m plugin.neko_plugin_cli.cli sync neko_control_center --clean
python3 -m plugin.neko_plugin_cli.cli precheck neko_control_center
```

测试：

```bash
python3 -m pytest -q plugin/plugins/neko_control_center/tests
```

发布到插件市场时，仓库名约定为 `n.e.k.o_plugin_neko_control_center`，发布标签为 `v<version>`。
