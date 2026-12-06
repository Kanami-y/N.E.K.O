# DESIGN — 灵犀计划•部分•灵动岛N.E.K.O 控制中心插件

## 目标

本插件是灵犀计划•部分•灵动岛N.E.K.O 控制中心（下文简称“控制中心”）的 **launcher / control plane**，不是控制中心的替代品。它只管理“插件是否启动过控制中心”这一层关系，并通过控制中心已有的命名管道或 Unix socket 读取状态或调用已确认的命令。所有安装、模块、设置、更新和可视化管理仍由独立控制中心负责。

非目标：

- 市场包不内嵌、下载、复制或更新控制中心二进制；离线自包含包可携带 Windows 便携运行库。
- 不复制 15 个 DLL 或控制中心 UI。
- 不修改 N.E.K.O host。
- 不终止用户手动启动的控制中心。
- 不猜测未确认的管道版本或协议命令。

## 品牌与面板结构

- 完整中文品牌名为“灵犀计划•部分•灵动岛N.E.K.O 控制中心”，英文品牌名为“灵犀计划•部分•灵动岛N.E.K.O Control Center”。`plugin.toml` 的 `name`、面板标题与三份 locale 的 `plugin.name` / `panel.title` 必须保持一致。
- 页面标题与副标题之下先呈现 Hero 总览，汇总管理模式、原生连接、协议和平台；随后用状态卡突出模块状态与原生进程 PID。
- 主体按“灵动岛 / 浮窗状态”“启动与维护”“运行数据”“IPC 连接”“模块与平台能力”“设置”“日志 / 错误”分组。设置内部再分为“安装路径”“IPC 与超时”“启动与浮窗”。
- 面板继续使用公开 `@neko/plugin-ui` 组件与宿主题；不引入独立应用壳、外部 CSS 或额外运行时依赖。
- 所有既有 action id、协议标识、可执行文件名与 IPC 命令保持不变；本次只调整品牌、信息层级与展示分组。

## Windows 自包含发行

市场包继续只包含 Python/TSX 源码，不提交二进制。离线分发可以使用 `scripts/build_self_contained.py` 将 Windows 便携运行库注入已构建的 `.neko-plugin`：

```bash
python3 scripts/build_self_contained.py \
  --package /path/to/neko_control_center.neko-plugin \
  --portable-zip /path/to/NekoControlCenter-5.4.0-Portable.zip \
  --output /path/to/neko_control_center-self-contained.neko-plugin
```

自包含包把运行库放在 `runtime/windows/`，插件启动时优先使用内置 `NekoControlCenter.exe`，找不到后才回退到用户配置路径或系统安装路径。该包体积较大且不符合插件市场二进制限制，只用于离线/内部分发。

脚本排除可再生成的 `Assets/ShaderCache/`，并把运行库相对路径限制在 140 字符以内，避免 Windows 未开启长路径支持时触发 `MAX_PATH` 安装失败。目标 N.E.K.O 已内置同 ID 插件时，应使用独立 ID 的自包含包，避免被内置插件覆盖策略拒绝。

## 模块划分

```text
plugin.toml                身份、UI、i18n、权限、默认配置
__init__.py                SDK 生命周期、UI context、action entries
manager.py                 exe 定位、独立进程启动、所有权状态
pipe.py                    双协议 IPC 客户端、状态解析、协议 allowlist、有限重试
ui/panel.tsx               Hosted TSX 状态与控制面板
locales/zh-CN.json        中文文案
locales/zh-TW.json        繁体中文文案
locales/en.json           英文文案
tests/                     manager、pipe、SDK entries、manifest 测试
```

实现只依赖 Python 标准库、Pydantic 与公开的 `plugin.sdk.plugin`。不导入 `utils.*`、`plugin.core` 或 `plugin.sdk.shared`。

## 进程模型

N.E.K.O 的 startup、entry 和 shutdown 可能运行在不同事件循环中。为避免把 asyncio child process 的私有 transport 跨循环传递，`ControlCenterManager` 在 `asyncio.to_thread` 中调用 `subprocess.Popen`：

- 参数数组为 `[exe]`，不使用 shell。
- `cwd` 固定为 exe 父目录。
- stdin/stdout/stderr 重定向到 `DEVNULL`，避免插件管道被子进程继承。
- Windows 使用 detached process flags；POSIX 使用新的 session。
- 保存 `Popen` 对象与 PID，仅用于轮询和状态展示。

插件只记录“是否由自己启动”。`shutdown` / `reload` 调用 `detach`，丢弃 `Popen` 引用，不调用 `terminate`、`kill` 或 `wait`。这样控制中心可以继续运行，也不会作为插件子进程被宿主清理。

“启动 / 唤醒”先执行只读状态探测（Windows 先 `state` 后 `get_state`，Unix 顺序相反）：

1. 原生管道可用：直接返回 `attached`，不调用 `Popen`。
2. 插件自己已启动且句柄仍有效：只等待管道就绪，不重复启动。
3. 否则：验证 exe 存在后启动，并进行短时、有界的管道轮询。

## 双协议 IPC

默认候选：

```text
\\.\pipe\NekoControlCenter.Native.Settings.v1
\\.\pipe\LyricIsland.Native.Settings.v1
```

当前控制中心源码使用 `.v1` 与旧品牌回退名。没有证据表明 `.v2` 已存在，因此不自动探测或伪造 `.v2` 能力。

Unix 使用运行时目录中的 `neko-control-center.sock`。端点名称只用于连接，不用于判定协议或能力。

协议为一请求行、一响应行：

```json
{"version":1,"command":"state","value":null}
```

约束：

- 请求上限 16 KiB，响应上限 1 MiB。
- 总探测时间有界；单次打开与读取受总 deadline 约束。
- 只读状态请求可有限重试；`get_state` 返回协议错误后立即尝试另一种只读命令；变更命令最多尝试两次。
- 请求一旦写入成功即视为 delivered；此后读取失败不会重放变更命令。
- 管道不存在、忙、超时或断开都降级为 `available=false`，并返回稳定错误码。

`parse_native_state` 只接受两种完整、互斥的信封：

- `legacy-windows-v1` 保持旧校验：`success is true`、非空 `version`、正整数 `processId`、布尔 `moduleReady`。为兼容 Unix 旧响应，可省略 `moduleReady`，但不能伪造它。
- `tauri-v1` 要求 `version == 1`、布尔 `ok`、成功时 `value` 为对象且 `error` 为空，失败时 `value` 为空且 `error` 包含 `code`/`message`。应用版本必须非空；`processId` 与 `moduleReady` 可为 `null`；`settings` 必须为对象。

同时带有旧 `success` 和 Tauri `ok`/`value` 的混合响应视为协议错误。未知协议、混合信封和畸形响应都不会获得写能力。

`version` 按显示版本字符串处理；为兼容旧响应也接受整数。`moduleErrors` 保持为对象映射（旧列表形式则截断保留），避免把初始化错误误报为字符串列表。Tauri 的 `overlay.runtime.visible` 映射为 `island_visible`；组件数量与显示器信息从 overlay/runtime 中归一化，缺省 overlay 保持 `unsupported`。

**重要语义：** 管道中的 `processId` 是 native 后台进程 PID，不是 Center UI 进程 PID。面板字段明确显示为“原生进程 PID”。

## 能力矩阵

| 能力 | 实现 | 前提 |
| --- | --- | --- |
| 原生状态读取 | `state` / `get_state` | 完整解析出已知协议 |
| 模块重载 | `moduleRefresh` | 仅 `legacy-windows-v1` |
| 检查更新 | `checkUpdate` / `check_updates` | 分别为旧 Windows / Tauri 协议 |
| Overlay 显示/隐藏 | `set_overlay_visible` | Tauri 且状态不是 `unsupported` |
| 打开 Overlay 设置 | `open_overlay_settings` | Tauri 且命令已注册 |
| 测试通知 | `test_notification` | Tauri |
| 系统指标 | `get_system_metrics` | Tauri |
| 启动 / 唤醒 | 启动已安装 exe 或附着现有实例 | exe 存在或原生实例已运行 |
| 打开安装目录 | 系统文件管理器 | exe 存在 |
| 停止 / 重启 | 不提供 | 设计上不终止控制中心 |

每个协议使用独立命令 allowlist。旧协议绝不会收到 Tauri 命令，Tauri 也绝不会收到 `moduleRefresh`/`checkUpdate`。控制中心返回未知命令时，插件映射为稳定的 `unsupported` 错误。

## 状态模型

面板状态包含：

- `mode`: `managed` / `attached` / `detached`。
- `running`: 只表示原生状态管道当前是否可读，不推断 Center UI 是否存活。
- `managed`: 插件自己的 `Popen` 状态与 PID。
- `native`: 版本、可空原生 PID、模块状态、数据目录、模块错误、协议标识、探测时间与错误码。
- `protocol` / `protocol_version`: 已识别的 IPC 协议及信封版本。
- `overlay`: 可见性、支持状态、组件数量、桌面组件数量和显示器列表。
- `executable` / `install_directory`: 当前解析到的安装位置。
- `capabilities`: 由已识别协议的命令 allowlist、overlay 支持状态和 exe 存在性推导，不由端点名称推导。
- `logs`: 仅记录启动/探测事件，不记录用户路径、配置值或会话内容。

## 配置与权限

配置节为 `[neko_control_center]`：

- `executable_path`：安装版或便携版 exe 绝对路径。
- `development_executable_path`：可选开发构建路径。
- `auto_start`：插件 startup 时是否启动控制中心，默认 `false`。
- `pipe_name`：可选命名管道或 Unix socket 覆盖；留空使用平台默认候选。
- `pipe_timeout_seconds`：单次尝试超时，默认 1 秒。
- `probe_timeout_seconds`：总探测超时，默认 4 秒。
- `pipe_retry_delay_ms`：重试间隔，默认 120 ms。
- `overlay_status_poll_seconds`：面板主动刷新 overlay 状态的间隔，默认 0（关闭）。
- `overlay_default_visible`：面板优先显示的可见性按钮，默认 `true`；不自动应用状态。

权限只声明实际行为：进程启动、文件读取、命名管道写入与配置保存所需文件写入、环境变量读取。配置保存走公开 SDK，因此不声明不存在的 `system.config:write`。

## 安全与故障降级

- 启动前验证 exe 存在；不使用 `shell=True`。
- 不执行控制中心 DLL，不读取其内部配置或数据文件。
- 管道不可用是正常降级状态，不抛出“控制中心崩溃”结论。
- 错误码不包含路径、用户数据或协议响应正文。
- 自动启动失败只记录 warning，不阻塞插件启动。
- 配置非法时回退安全默认值并记录类型化 warning。
- 状态探测不发送变更命令；协议未知或能力不满足时，操作在写管道前返回 `unsupported`。

## 验证策略

- fake `Popen` 验证参数、cwd、detached flags 与 shutdown 不杀进程。
- fake transport 验证请求行、版本解析、回退、超时、响应上限与 delivered 后不重放。
- 双协议测试覆盖严格旧解析、Tauri 可空身份/overlay、旧 Tauri 无 overlay、混合/畸形信封、Unix/Windows 探测顺序与未知协议零写入。
- SDK entries 验证异步签名、manifest 身份/权限/默认值、i18n key 对齐与 hosted TSX 的完整 `props.api.call` 写法。
- 真实 Windows 桌面端交互与控制中心启动仍需在 Windows 安装版/便携版上人工验证。
