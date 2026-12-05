# UI Motion、音频可视化与玻璃高光

## 目标

在不改变液态玻璃核心光学、不增加持续高开销的前提下，为聊天 UI 增加一层轻量动效与音频反馈：

- 消息、提示卡和状态组件使用统一的入场/等待动效。
- 音乐播放器封面增加真实频谱可视化，Web Audio 不可用时自动回退。
- `GlowCard` 使用指针跟随的玻璃高光，复用主题包的 `--nts-glass-highlight` / `--nts-glass-rim`。
- 所有动效尊重 `prefers-reduced-motion`，隐藏、离屏或暂停时停止持续工作。

## 组件与接口

### React MotionKit

`frontend/react-neko-chat/src/ui-motion/MotionKit.tsx` 提供：

- `MotionConfig reducedMotion="user"`：由 `App.tsx` 在聊天根节点统一配置。
- `MotionReveal`：短时 fade/translate 入场；`animate=false` 或 reduced-motion 时返回普通 DOM，避免旧消息承担 Motion 组件开销。
- `ShimmerText`：等待/状态文字的玻璃高光扫过。
- `GlowCard`：指针跟随径向高光，直接写 CSS 变量，不触发 React 重渲染。
- `MagneticButton`：小幅指针磁吸，使用 Motion values/spring。
- `AnimatedCounter`：短数字过渡。

`MessageList` 只给最后三条消息开启入场动画；`ThinkingDots` 保留原有 DOM class，便于既有样式与测试。`MiniGameInvitePrompt`、`MusicRecommendationBlock`、`TopicHintBubble` 使用 `MotionReveal`，不改变业务结构。

### 音频可视化

`static/jukebox/audio-visualizer.js` 以 IIFE 暴露 `window.NekoAudioVisualizer`：

- `attach(audioOrCanvas?, canvas?)`：绑定音频与封面 canvas；`WeakMap` 防止重复绑定。
- `detach(audioOrCanvas?)`：解绑并清理 rAF、observer、AudioContext 与 stream。
- `destroy()`：清理全部绑定与全局监听。

音频图按可用性降级：

1. `audio.captureStream()` + `createMediaStreamSource`：观察音频副本，不接 `destination`，不改变原播放。
2. 同源或显式 CORS 的媒体使用 `createMediaElementSource`。
3. 跨源无 CORS 且不支持 `captureStream` 时保留 CSS equalizer。

播放器通过 `neko:music-player-ready` / `neko:music-player-disposed` 通知可视化层挂载与销毁。只有正在播放、页面可见、canvas 在视口内且未启用 reduced-motion 时才运行 rAF；暂停、隐藏、离屏时绘制静态频谱并停止持续帧。

## 性能约束

- Motion 只用于最近消息和少量卡片，旧消息走普通 DOM。
- 指针高光通过 CSS 变量更新，不触发 React state。
- 音频可视化 canvas 最大 DPR 2，频段数限制为 4–12，避免高分辨率封面过度绘制。
- 不修改 WebGL shader、DPR、模糊采样、局部 blit 或镜片几何；玻璃核心像素基线保持不变。

## 验证

```bash
cd frontend/react-neko-chat
npx vitest run src/ui-motion src/MessageList.scroll.test.tsx
npm run typecheck
npm run build
node --test ../../tests/frontend/audio_visualizer.test.cjs
```

完整回归：

```bash
npx vitest run --maxWorkers=2
npm run test:music
python3 -m pytest tests/unit/test_theme_packages.py tests/frontend/test_theme_packages.py
```

视觉与性能门禁继续使用 `scripts/benchmark_liquid_glass.py` 与 `scripts/compare_liquid_glass_baselines.py`，要求 32/32 像素哈希一致、bandwidth 不退化。

本轮对 clean main `da1bf33be` 的 Mesa llvmpipe EGL 对比结果：32/32 像素哈希完全一致，32/32 bandwidth ratio 均为 `1.0`。llvmpipe 墙钟中位数在并发 CI 负载下噪声较大，因此本轮以精确像素与 GPU 带宽不变为门禁，不宣称合成耗时提升。
