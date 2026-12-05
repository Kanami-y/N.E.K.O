# N.E.K.O 轻量 UI 系统改造
## 目标
- 用低成本、可访问、可树摇的组件替换聊天窗口里的高频自定义控件。
- 保留现有主题包、WebGL 液态玻璃、Live2D 与导出/捕获语义。
- 不让低端设备承担完整企业级组件库的运行时成本。
## 选型
| 层 | 项目 | 用途 | 约束 |
| --- | --- | --- | --- |
| 组件 recipe | shadcn/ui | Button、Dialog、Popover、Tabs、Select 等源码结构 | 代码进仓库，不做运行时依赖；不引入 Tailwind reset |
| 可访问 primitive | Base UI | 焦点管理、Esc、Portal、ARIA、受控/非受控状态 | 只导入用到的子路径，保持 React 18 兼容 |
| 虚拟列表 | TanStack Virtual | 长消息列表按可见窗口渲染 | 动态测量、底部粘性、流式输出、导出标记不丢 |
| 图标 | Lucide React | 统一线性图标 | 按需导入，禁止 `import * as icons` |
| variant | class-variance-authority | 类型安全的组件 variant | 只用于小组件，不建立第二套主题系统 |
明确不引入：Ant Design、MUI、Mantine 全量组件库、Tailwind 全站 reset、运行时 CSS-in-JS。
## 结构
- `frontend/react-neko-chat/src/components/ui/`：shadcn 风格的 Base UI 组件。
- `frontend/react-neko-chat/src/styles/ui-kit.css`：只消费 `--nts-*` / `--neko-ui-*` 变量的轻量样式。
- `MessageList.tsx`：TanStack Virtual 适配层，保留 `data-neko-capture-mask`、滚动条、底部粘性与玻璃几何。
- `scripts/measure-bundle.mjs`：生产构建 raw/gzip 体积账本。
## 性能预算
- IIFE gzip 增量目标：≤ 55 KB（Base UI Popover + Virtual + Lucide 首批组件）。
- ES 模块 gzip 增量目标：≤ 70 KB。
- 50 条消息 DOM 节点数目标：≤ 18 个可见气泡 + 固定框架，不随历史长度线性增长。
- 滚动时不触发 React 消息列表重渲染；虚拟列表只更新 transform/可见窗口。
- WebGL canvas、DPR、模糊采样、局部 blit 与主题参数不因 UI 改造改变。
- 所有动效尊重 `prefers-reduced-motion`。
## 当前生产构建账本
- IIFE：651,853 B gzip（+52,060 B）。
- ES：785,405 B gzip（+67,531 B）。
- CSS：999,519 B gzip（+2,605 B）。
- 生产入口只直接导入 `Button`、`PopoverLite`、`Textarea`、`TooltipLight`；未使用的 Dialog/Tabs/Select/Toast/Showcase 不进入聊天包。
## 迁移顺序
1. 建立 UI kit 与 token 映射。
2. 消息列表虚拟化。
3. 聊天输入区、工具按钮、Popover/Dialog/Tooltip 接入。
4. 设置页等静态页面逐页复用同一套 token 与间距/焦点规范。
5. 用 bundle 账本与真实消息列表基准决定是否继续扩大范围。
## 验收
- `npm run typecheck`
- `npm test -- --run`
- `npm run build`
- `npm run measure:bundle -- /tmp/neko-ui-bundle-baseline.json`
- 液态玻璃 32 场景像素哈希与带宽回归
- 键盘导航、焦点回归、Esc/Portal、ARIA 测试
