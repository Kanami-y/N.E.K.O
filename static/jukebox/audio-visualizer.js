(function () {
    'use strict';

    // Keep the media element as the playback owner. When captureStream is
    // available it lets the analyser observe a copy without rerouting the
    // element's output (and without requiring CORS for remote music URLs).
    if (window.NekoAudioVisualizer) return;

    const CANVAS_SELECTOR = '.music-bar-cover canvas.music-bar-visualizer';
    const bindingsByAudio = new WeakMap();
    const bindingsByCanvas = new WeakMap();
    const activeBindings = new Set();
    const globalListeners = [];
    let destroyed = false;

    function isAudio(value) {
        return !!value && typeof value === 'object'
            && typeof value.addEventListener === 'function'
            && typeof value.removeEventListener === 'function'
            && ('paused' in value || 'currentSrc' in value || 'src' in value);
    }

    function isCanvas(value) {
        return !!value && typeof value === 'object' && typeof value.getContext === 'function';
    }

    function getPlayer() {
        if (window.music_ui && typeof window.music_ui.getMusicPlayerInstance === 'function') {
            return window.music_ui.getMusicPlayerInstance();
        }
        if (typeof window.getMusicPlayerInstance === 'function') {
            return window.getMusicPlayerInstance();
        }
        return null;
    }

    function getAudio() {
        const player = getPlayer();
        return player && isAudio(player.audio) ? player.audio : null;
    }

    function findCanvas() {
        if (typeof document.querySelectorAll !== 'function') return null;
        const canvases = document.querySelectorAll(CANVAS_SELECTOR);
        let first = null;
        for (let i = 0; i < canvases.length; i++) {
            const canvas = canvases[i];
            if (!first) first = canvas;
            const bar = typeof canvas.closest === 'function' ? canvas.closest('.music-player-bar') : null;
            // The mirror bar can exist without a local audio element. Prefer the
            // owner bar, but retain a fallback for older templates/tests.
            if (bar && bar.dataset.mirror !== 'true') return canvas;
        }
        return first;
    }

    function classifyMedia(audio) {
        const rawSource = audio.currentSrc || audio.src;
        if (!rawSource) return { ready: false, crossOrigin: false };

        const corsMode = audio.crossOrigin;
        if (corsMode === 'anonymous' || corsMode === 'use-credentials') {
            return { ready: true, crossOrigin: false };
        }

        try {
            const location = window.location || {};
            const base = location.href || (document && document.baseURI) || 'http://localhost/';
            const url = new URL(rawSource, base);
            if (url.protocol !== 'http:' && url.protocol !== 'https:') {
                return { ready: true, crossOrigin: false };
            }
            return { ready: true, crossOrigin: url.origin !== new URL(base).origin };
        } catch (_) {
            // Unknown remote origins must not be fed through a media element
            // source without CORS: browsers can silence that element.
            return { ready: true, crossOrigin: true };
        }
    }

    function addListener(target, type, handler, options) {
        if (!target || typeof target.addEventListener !== 'function') return null;
        target.addEventListener(type, handler, options);
        return { target, type, handler, options };
    }

    function removeListener(record) {
        if (!record) return;
        if (typeof record.target.removeEventListener === 'function') {
            record.target.removeEventListener(record.type, record.handler, record.options);
        } else if (typeof record.target.removeListener === 'function') {
            record.target.removeListener(record.handler);
        }
    }

    function addGlobalListener(target, type, handler, options) {
        const record = addListener(target, type, handler, options);
        if (record) globalListeners.push(record);
    }

    function requestFrame(callback) {
        if (typeof window.requestAnimationFrame === 'function') {
            return window.requestAnimationFrame(callback);
        }
        if (typeof requestAnimationFrame === 'function') {
            return requestAnimationFrame(callback);
        }
        return 0;
    }

    function cancelFrame(id) {
        if (!id) return;
        if (typeof window.cancelAnimationFrame === 'function') {
            window.cancelAnimationFrame(id);
        } else if (typeof cancelAnimationFrame === 'function') {
            cancelAnimationFrame(id);
        }
    }

    function closeContext(context) {
        if (!context || typeof context.close !== 'function') return;
        try {
            const result = context.close();
            if (result && typeof result.catch === 'function') result.catch(function () {});
        } catch (_) { /* best effort */ }
    }

    function stopStream(stream) {
        if (!stream || typeof stream.getTracks !== 'function') return;
        try {
            stream.getTracks().forEach(function (track) {
                if (track && typeof track.stop === 'function') track.stop();
            });
        } catch (_) { /* best effort */ }
    }

    function resumeContext(context) {
        if (!context || context.state !== 'suspended' || typeof context.resume !== 'function') return;
        try {
            const result = context.resume();
            if (result && typeof result.catch === 'function') result.catch(function () {});
        } catch (_) { /* playback remains owned by the media element */ }
    }

    function setCanvasActive(binding, active) {
        const parent = binding.canvas.parentElement;
        if (parent && parent.classList) {
            if (active) parent.classList.add('has-audio-visualizer');
            else parent.classList.remove('has-audio-visualizer');
        }
    }

    function resizeCanvas(binding) {
        if (binding.destroyed || !binding.ctx) return;
        const rect = typeof binding.canvas.getBoundingClientRect === 'function'
            ? binding.canvas.getBoundingClientRect()
            : null;
        const width = Math.max(1, Math.round(rect && rect.width ? rect.width : (binding.canvas.clientWidth || 40)));
        const height = Math.max(1, Math.round(rect && rect.height ? rect.height : (binding.canvas.clientHeight || 40)));
        const dpr = Math.max(1, Math.min(2, window.devicePixelRatio || 1));
        binding.cssWidth = width;
        binding.cssHeight = height;
        binding.dpr = dpr;
        const pixelWidth = Math.round(width * dpr);
        const pixelHeight = Math.round(height * dpr);
        if (binding.canvas.width !== pixelWidth) binding.canvas.width = pixelWidth;
        if (binding.canvas.height !== pixelHeight) binding.canvas.height = pixelHeight;
        binding.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }

    function isInViewport(binding) {
        if (typeof binding.canvas.getBoundingClientRect !== 'function') return true;
        const rect = binding.canvas.getBoundingClientRect();
        if (!rect) return true;
        const documentElement = document.documentElement || {};
        const width = window.innerWidth || documentElement.clientWidth || 0;
        const height = window.innerHeight || documentElement.clientHeight || 0;
        if (!width || !height) return true;
        return rect.bottom > 0 && rect.right > 0 && rect.top < height && rect.left < width;
    }

    function drawRoundedBar(ctx, x, y, width, height, radius) {
        if (typeof ctx.roundRect === 'function') {
            ctx.beginPath();
            ctx.roundRect(x, y, width, height, radius);
            ctx.fill();
            return;
        }
        ctx.fillRect(x, y, width, height);
    }

    function makeGradient(binding) {
        const gradient = binding.ctx.createLinearGradient(0, 0, binding.cssWidth, 0);
        gradient.addColorStop(0, 'rgba(34, 211, 238, 0.95)');
        gradient.addColorStop(0.5, 'rgba(129, 140, 248, 0.95)');
        gradient.addColorStop(1, 'rgba(244, 114, 182, 0.95)');
        return gradient;
    }

    function drawStatic(binding) {
        if (binding.destroyed || !binding.ctx || !binding.graph) return;
        const ctx = binding.ctx;
        const width = binding.cssWidth;
        const height = binding.cssHeight;
        ctx.clearRect(0, 0, width, height);
        ctx.save();
        ctx.fillStyle = makeGradient(binding);
        ctx.globalAlpha = 0.62;
        ctx.shadowColor = 'rgba(96, 165, 250, 0.55)';
        ctx.shadowBlur = 6;
        const heights = [0.24, 0.46, 0.7, 0.4, 0.58, 0.3];
        const step = width / (heights.length * 2);
        const barWidth = Math.max(1, step * 0.56);
        for (let i = 0; i < heights.length; i++) {
            const barHeight = Math.max(2, heights[i] * (height - 8));
            const y = (height - barHeight) / 2;
            const offset = (i + 0.5) * step;
            drawRoundedBar(ctx, width / 2 - offset - barWidth / 2, y, barWidth, barHeight, barWidth / 2);
            drawRoundedBar(ctx, width / 2 + offset - barWidth / 2, y, barWidth, barHeight, barWidth / 2);
        }
        ctx.restore();
    }

    function drawSpectrum(binding) {
        if (binding.destroyed || !binding.ctx || !binding.graph) return;
        const ctx = binding.ctx;
        const width = binding.cssWidth;
        const height = binding.cssHeight;
        const data = binding.data;
        ctx.clearRect(0, 0, width, height);
        if (!data || !data.length) {
            drawStatic(binding);
            return;
        }

        ctx.save();
        ctx.fillStyle = makeGradient(binding);
        ctx.shadowColor = 'rgba(96, 165, 250, 0.55)';
        ctx.shadowBlur = 6;
        const bands = Math.max(4, Math.min(12, Math.floor(width / 5)));
        const step = width / (bands * 2);
        const barWidth = Math.max(1, step * 0.56);
        for (let i = 0; i < bands; i++) {
            const bin = Math.min(data.length - 1, Math.floor(Math.pow((i + 1) / bands, 1.65) * (data.length - 1)));
            const normalized = Math.max(0, Math.min(1, data[bin] / 255));
            const barHeight = Math.max(2, normalized * (height - 8));
            const y = (height - barHeight) / 2;
            const offset = (i + 0.5) * step;
            drawRoundedBar(ctx, width / 2 - offset - barWidth / 2, y, barWidth, barHeight, barWidth / 2);
            drawRoundedBar(ctx, width / 2 + offset - barWidth / 2, y, barWidth, barHeight, barWidth / 2);
        }
        ctx.restore();
    }

    function discardGraph(graph) {
        if (!graph) return;
        try { if (graph.source && typeof graph.source.disconnect === 'function') graph.source.disconnect(); } catch (_) {}
        try { if (graph.analyser && typeof graph.analyser.disconnect === 'function') graph.analyser.disconnect(); } catch (_) {}
        stopStream(graph.stream);
        closeContext(graph.context);
    }

    function setupGraph(binding) {
        if (binding.destroyed || binding.graph || binding.graphBlocked) return !!binding.graph;
        const media = classifyMedia(binding.audio);
        if (!media.ready) return false;

        const AudioContextClass = window.AudioContext || window.webkitAudioContext;
        if (!AudioContextClass) {
            binding.graphBlocked = true;
            return false;
        }
        if (media.crossOrigin && typeof binding.audio.captureStream !== 'function') {
            // Never mutate crossOrigin here. A remote URL without CORS stays on
            // the existing CSS equalizer rather than risking silent playback.
            return false;
        }

        let context = null;
        let analyser = null;
        let source = null;
        let stream = null;
        let graphType = null;
        try {
            context = new AudioContextClass();
            if (typeof context.createAnalyser !== 'function') return false;
            analyser = context.createAnalyser();
            analyser.fftSize = 128;
            analyser.smoothingTimeConstant = 0.78;

            const canCapture = typeof binding.audio.captureStream === 'function'
                && typeof context.createMediaStreamSource === 'function';
            if (canCapture) {
                try {
                    stream = binding.audio.captureStream();
                    if (!stream || typeof stream.getAudioTracks !== 'function' || stream.getAudioTracks().length === 0) {
                        stopStream(stream);
                        stream = null;
                    } else {
                        source = context.createMediaStreamSource(stream);
                        source.connect(analyser);
                        // Deliberately do not connect to context.destination:
                        // captureStream is observation-only and must not double
                        // or replace the media element's own playback.
                        graphType = 'stream';
                    }
                } catch (_) {
                    try { if (source && typeof source.disconnect === 'function') source.disconnect(); } catch (_) {}
                    source = null;
                    stopStream(stream);
                    stream = null;
                }
            }

            if (!graphType && !media.crossOrigin && typeof context.createMediaElementSource === 'function') {
                source = context.createMediaElementSource(binding.audio);
                source.connect(analyser);
                analyser.connect(context.destination);
                graphType = 'element';
            }

            if (!graphType) return false;
            binding.graph = { context: context, analyser: analyser, source: source, stream: stream, type: graphType };
            binding.data = new Uint8Array(analyser.frequencyBinCount || 64);
            setCanvasActive(binding, true);
            resumeContext(context);
            return true;
        } catch (error) {
            if (error && error.name === 'InvalidStateError') binding.graphBlocked = true;
            if (binding.graph) {
                discardGraph(binding.graph);
                binding.graph = null;
                binding.data = null;
                setCanvasActive(binding, false);
            }
            try { if (source && typeof source.disconnect === 'function') source.disconnect(); } catch (_) {}
            try { if (analyser && typeof analyser.disconnect === 'function') analyser.disconnect(); } catch (_) {}
            stopStream(stream);
            closeContext(context);
            return false;
        } finally {
            if (!binding.graph && !graphType) {
                // Covers capability misses and empty capture streams returned
                // before the media has loaded. The next media event retries.
                try { if (source && typeof source.disconnect === 'function') source.disconnect(); } catch (_) {}
                try { if (analyser && typeof analyser.disconnect === 'function') analyser.disconnect(); } catch (_) {}
                stopStream(stream);
                closeContext(context);
            }
        }
    }

    function shouldAnimate(binding) {
        return !binding.destroyed
            && !!binding.graph
            && !binding.audio.paused
            && !binding.audio.ended
            && !binding.reducedMotion
            && binding.intersecting
            && !(document.hidden || document.visibilityState === 'hidden');
    }

    function sync(binding) {
        if (binding.destroyed) return;
        if (!binding.graph && !setupGraph(binding)) {
            cancelFrame(binding.raf);
            binding.raf = 0;
            return;
        }

        if (shouldAnimate(binding)) {
            resumeContext(binding.graph.context);
            if (!binding.raf) {
                binding.raf = requestFrame(function () {
                    binding.raf = 0;
                    if (!shouldAnimate(binding)) {
                        drawStatic(binding);
                        return;
                    }
                    try {
                        binding.graph.analyser.getByteFrequencyData(binding.data);
                        drawSpectrum(binding);
                    } catch (_) {
                        drawStatic(binding);
                    }
                    if (shouldAnimate(binding)) {
                        binding.raf = requestFrame(function () {
                            binding.raf = 0;
                            sync(binding);
                        });
                    }
                });
            }
            return;
        }

        cancelFrame(binding.raf);
        binding.raf = 0;
        drawStatic(binding);
    }

    function cleanupBinding(binding) {
        if (!binding || binding.destroyed) return;
        binding.destroyed = true;
        cancelFrame(binding.raf);
        binding.raf = 0;
        binding.listeners.forEach(removeListener);
        binding.listeners.length = 0;
        if (binding.resizeObserver) binding.resizeObserver.disconnect();
        if (binding.intersectionObserver) binding.intersectionObserver.disconnect();
        if (binding.motionQuery && typeof binding.motionQuery.removeListener === 'function') {
            try { binding.motionQuery.removeListener(binding.onMotionChange); } catch (_) {}
        } else {
            removeListener(binding.motionListener);
        }
        discardGraph(binding.graph);
        binding.graph = null;
        binding.data = null;
        bindingsByAudio.delete(binding.audio);
        bindingsByCanvas.delete(binding.canvas);
        activeBindings.delete(binding);
        setCanvasActive(binding, false);
    }

    function createBinding(audio, canvas) {
        const ctx = canvas.getContext('2d');
        if (!ctx) return null;
        const binding = {
            audio: audio,
            canvas: canvas,
            ctx: ctx,
            graph: null,
            graphBlocked: false,
            data: null,
            raf: 0,
            destroyed: false,
            intersecting: true,
            reducedMotion: false,
            cssWidth: 40,
            cssHeight: 40,
            dpr: 1,
            listeners: [],
            resizeObserver: null,
            intersectionObserver: null,
            motionQuery: null,
            motionListener: null,
            onMotionChange: null
        };

        bindingsByAudio.set(audio, binding);
        bindingsByCanvas.set(canvas, binding);
        activeBindings.add(binding);

        const listen = function (target, type, handler, options) {
            const record = addListener(target, type, handler, options);
            if (record) binding.listeners.push(record);
        };

        listen(audio, 'play', function () { sync(binding); });
        listen(audio, 'pause', function () { sync(binding); });
        listen(audio, 'ended', function () { sync(binding); });
        listen(audio, 'error', function () { sync(binding); });
        listen(audio, 'loadstart', function () { sync(binding); });
        listen(audio, 'loadedmetadata', function () { resizeCanvas(binding); sync(binding); });
        listen(audio, 'canplay', function () { sync(binding); });
        listen(document, 'visibilitychange', function () { sync(binding); });

        binding.onMotionChange = function () {
            binding.reducedMotion = !!(binding.motionQuery && binding.motionQuery.matches);
            sync(binding);
        };
        if (typeof window.matchMedia === 'function') {
            binding.motionQuery = window.matchMedia('(prefers-reduced-motion: reduce)');
            binding.reducedMotion = !!binding.motionQuery.matches;
            if (typeof binding.motionQuery.addEventListener === 'function') {
                binding.motionListener = addListener(binding.motionQuery, 'change', binding.onMotionChange);
            } else if (typeof binding.motionQuery.addListener === 'function') {
                binding.motionQuery.addListener(binding.onMotionChange);
            }
        }

        const onResize = function () {
            resizeCanvas(binding);
            if (!binding.intersectionObserver) binding.intersecting = isInViewport(binding);
            sync(binding);
        };
        listen(window, 'resize', onResize);
        if (!binding.intersectionObserver && typeof window.addEventListener === 'function') {
            listen(window, 'scroll', function () {
                binding.intersecting = isInViewport(binding);
                sync(binding);
            }, true);
        }

        if (typeof ResizeObserver === 'function') {
            binding.resizeObserver = new ResizeObserver(function () { resizeCanvas(binding); });
            binding.resizeObserver.observe(canvas);
        }
        binding.intersecting = isInViewport(binding);
        if (typeof IntersectionObserver === 'function') {
            binding.intersectionObserver = new IntersectionObserver(function (entries) {
                for (let i = 0; i < entries.length; i++) {
                    if (entries[i].target === canvas) binding.intersecting = !!entries[i].isIntersecting;
                }
                sync(binding);
            });
            binding.intersectionObserver.observe(canvas);
        }

        resizeCanvas(binding);
        sync(binding);
        return binding;
    }

    function attach(canvasOrAudio, maybeCanvas) {
        if (destroyed) return null;
        let audio = null;
        let canvas = null;

        if (maybeCanvas !== undefined) {
            audio = canvasOrAudio;
            canvas = maybeCanvas;
        } else if (isAudio(canvasOrAudio)) {
            audio = canvasOrAudio;
            canvas = findCanvas();
        } else if (isCanvas(canvasOrAudio)) {
            canvas = canvasOrAudio;
            audio = getAudio();
        } else {
            audio = getAudio();
            canvas = findCanvas();
        }

        if (!isAudio(audio) || !isCanvas(canvas)) return null;
        const existing = bindingsByAudio.get(audio);
        if (existing && existing.canvas === canvas) {
            sync(existing);
            return existing;
        }
        if (existing) cleanupBinding(existing);
        const canvasOwner = bindingsByCanvas.get(canvas);
        if (canvasOwner) cleanupBinding(canvasOwner);

        try {
            return createBinding(audio, canvas);
        } catch (_) {
            return null;
        }
    }

    function detach(target) {
        if (target === undefined) {
            let count = 0;
            Array.from(activeBindings).forEach(function (binding) {
                cleanupBinding(binding);
                count++;
            });
            return count;
        }
        const binding = isAudio(target) ? bindingsByAudio.get(target) : bindingsByCanvas.get(target);
        if (!binding) return false;
        cleanupBinding(binding);
        return true;
    }

    function destroy() {
        if (destroyed) return;
        destroyed = true;
        globalListeners.forEach(removeListener);
        globalListeners.length = 0;
        detach();
    }

    window.NekoAudioVisualizer = Object.freeze({
        attach: attach,
        detach: detach,
        destroy: destroy
    });

    addGlobalListener(window, 'neko:music-player-ready', function (event) {
        const detail = event && event.detail;
        const player = detail && detail.player;
        const audio = detail && detail.audio;
        if (isAudio(audio)) attach(audio);
        else if (player && isAudio(player.audio)) attach(player.audio);
        else attach();
    });
    addGlobalListener(window, 'neko:music-player-disposed', function (event) {
        const detail = event && event.detail;
        const player = detail && detail.player;
        const audio = detail && detail.audio;
        if (isAudio(audio)) detach(audio);
        else if (player && isAudio(player.audio)) detach(player.audio);
    });
    addGlobalListener(window, 'music-ui-ready', function () { attach(); });

    if (document.readyState === 'loading') {
        addGlobalListener(document, 'DOMContentLoaded', function () { attach(); });
    } else {
        attach();
    }
})();
