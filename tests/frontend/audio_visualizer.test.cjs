const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const root = path.resolve(__dirname, '../..');
const read = name => fs.readFileSync(path.join(root, name), 'utf8');

class FakeEventTarget {
    constructor() {
        this.listeners = new Map();
    }
    addEventListener(type, handler) {
        if (!this.listeners.has(type)) this.listeners.set(type, new Set());
        this.listeners.get(type).add(handler);
    }
    removeEventListener(type, handler) {
        if (this.listeners.has(type)) this.listeners.get(type).delete(handler);
    }
    dispatchEvent(event) {
        for (const handler of [...(this.listeners.get(event.type) || [])]) handler(event);
        return true;
    }
}

class FakeClassList {
    constructor() { this.values = new Set(); }
    add(value) { this.values.add(value); }
    remove(value) { this.values.delete(value); }
    contains(value) { return this.values.has(value); }
}

class FakeNode {
    constructor() {
        this.connections = [];
        this.disconnected = false;
    }
    connect(target) {
        this.connections.push(target);
        return target;
    }
    disconnect() { this.disconnected = true; }
}

class FakeAnalyser extends FakeNode {
    constructor() {
        super();
        this.fftSize = 0;
        this.smoothingTimeConstant = 0;
        this.frequencyBinCount = 64;
        this.reads = 0;
    }
    getByteFrequencyData(array) {
        this.reads++;
        for (let i = 0; i < array.length; i++) array[i] = 120 + (i % 5) * 20;
    }
}

function fixture(options = {}) {
    const frames = new Map();
    const contexts = [];
    const analysers = [];
    const mediaSources = [];
    const streamSources = [];
    const streams = [];
    const resizeObservers = [];
    const intersectionObservers = [];
    const motionListeners = [];
    let frameSerial = 0;

    const requestFrame = callback => {
        const id = ++frameSerial;
        frames.set(id, callback);
        return id;
    };
    const cancelFrame = id => frames.delete(id);

    const audio = new FakeEventTarget();
    const source = options.src === undefined ? 'http://localhost/music/test.mp3' : options.src;
    Object.assign(audio, {
        src: source,
        currentSrc: source,
        crossOrigin: options.crossOrigin || '',
        paused: options.paused === true,
        ended: false,
        readyState: 4,
        error: null,
        play() {
            this.paused = false;
            this.ended = false;
            this.dispatchEvent({ type: 'play' });
        },
        pause() {
            this.paused = true;
            this.dispatchEvent({ type: 'pause' });
        }
    });
    if (options.captureStream !== false) {
        audio.captureStream = function () {
            const track = { stopped: false, stop() { this.stopped = true; } };
            const stream = {
                getAudioTracks() { return [track]; },
                getTracks() { return [track]; }
            };
            streams.push(stream);
            return stream;
        };
    }

    const parent = { classList: new FakeClassList() };
    const bars = [];
    const canvasContext = {
        clears: 0,
        setTransform() {},
        clearRect() { this.clears++; },
        createLinearGradient() { return { addColorStop() {} }; },
        save() {},
        restore() {},
        fill() {},
        beginPath() {},
        roundRect(x, y, width, height) { bars.push({ x, y, width, height }); }
    };
    const canvas = {
        width: 0,
        height: 0,
        clientWidth: 40,
        clientHeight: 40,
        parentElement: parent,
        getContext(kind) { return kind === '2d' ? canvasContext : null; },
        getBoundingClientRect() {
            return options.rect || { width: 40, height: 40, top: 0, left: 0, right: 40, bottom: 40 };
        },
        closest() { return { dataset: { mirror: 'false' } }; }
    };

    class FakeAudioContext {
        constructor() {
            this.state = 'running';
            this.destination = {};
            this.closed = false;
            contexts.push(this);
        }
        createAnalyser() {
            const analyser = new FakeAnalyser();
            analysers.push(analyser);
            return analyser;
        }
        createMediaElementSource(element) {
            if (options.mediaSourceError) {
                const error = new Error('media element already has a source');
                error.name = 'InvalidStateError';
                throw error;
            }
            const node = new FakeNode();
            node.element = element;
            mediaSources.push(node);
            return node;
        }
        createMediaStreamSource(stream) {
            const node = new FakeNode();
            node.stream = stream;
            streamSources.push(node);
            return node;
        }
        resume() {
            this.state = 'running';
            return Promise.resolve();
        }
        close() {
            this.closed = true;
            this.state = 'closed';
            return Promise.resolve();
        }
    }

    class FakeResizeObserver {
        constructor(callback) {
            this.callback = callback;
            this.disconnected = false;
            resizeObservers.push(this);
        }
        observe(target) { this.target = target; }
        disconnect() { this.disconnected = true; }
    }
    class FakeIntersectionObserver {
        constructor(callback) {
            this.callback = callback;
            this.disconnected = false;
            intersectionObservers.push(this);
        }
        observe(target) { this.target = target; }
        disconnect() { this.disconnected = true; }
    }

    const motionQuery = new FakeEventTarget();
    motionQuery.matches = options.reducedMotion === true;
    motionQuery.addEventListener = function (type, handler) {
        motionListeners.push(handler);
        FakeEventTarget.prototype.addEventListener.call(this, type, handler);
    };

    const document = new FakeEventTarget();
    Object.assign(document, {
        readyState: 'loading',
        hidden: false,
        visibilityState: 'visible',
        baseURI: 'http://localhost/chat',
        documentElement: { clientWidth: 800, clientHeight: 600 },
        querySelectorAll(selector) { return selector === '.music-bar-cover canvas.music-bar-visualizer' ? [canvas] : []; }
    });

    const window = new FakeEventTarget();
    Object.assign(window, {
        document,
        location: { href: 'http://localhost/chat' },
        innerWidth: 800,
        innerHeight: 600,
        devicePixelRatio: 2,
        AudioContext: FakeAudioContext,
        matchMedia() { return motionQuery; },
        requestAnimationFrame: requestFrame,
        cancelAnimationFrame: cancelFrame,
        music_ui: { getMusicPlayerInstance() { return options.autoPlayer ? { audio } : null; } },
        getMusicPlayerInstance() { return options.autoPlayer ? { audio } : null; }
    });

    const context = vm.createContext({
        window,
        document,
        console: { log() {}, warn() {}, error() {} },
        URL,
        Uint8Array,
        performance: { now: () => 0 },
        requestAnimationFrame: requestFrame,
        cancelAnimationFrame: cancelFrame,
        ResizeObserver: FakeResizeObserver,
        IntersectionObserver: FakeIntersectionObserver,
        CustomEvent: class {
            constructor(type, init) { this.type = type; this.detail = init && init.detail; }
        }
    });
    vm.runInContext(read('static/jukebox/audio-visualizer.js'), context, {
        filename: 'static/jukebox/audio-visualizer.js'
    });

    return {
        api: window.NekoAudioVisualizer,
        window,
        document,
        audio,
        canvas,
        canvasContext,
        parent,
        bars,
        frames,
        contexts,
        analysers,
        mediaSources,
        streamSources,
        streams,
        resizeObservers,
        intersectionObservers,
        motionQuery,
        motionListeners,
        flushFrame() {
            const pending = [...frames.values()];
            frames.clear();
            for (const callback of pending) callback(0);
        },
        setHidden(hidden) {
            document.hidden = hidden;
            document.visibilityState = hidden ? 'hidden' : 'visible';
            document.dispatchEvent({ type: 'visibilitychange' });
        },
        setIntersection(intersecting) {
            for (const observer of intersectionObservers) {
                observer.callback([{ target: canvas, isIntersecting: intersecting }]);
            }
        },
        setReducedMotion(reduced) {
            motionQuery.matches = reduced;
            for (const listener of motionListeners) listener({ matches: reduced });
        }
    };
}

test('captureStream observes audio without replacing or duplicating playback', () => {
    const f = fixture();
    const binding = f.api.attach(f.audio, f.canvas);
    assert.ok(binding);
    assert.equal(binding.graph.type, 'stream');
    assert.equal(f.contexts.length, 1);
    assert.equal(f.mediaSources.length, 0);
    assert.equal(f.streamSources.length, 1);
    assert.equal(f.analysers[0].connections.length, 0, 'analyser must not feed the audio destination');
    assert.equal(f.audio.crossOrigin, '');
    assert.ok(f.parent.classList.contains('has-audio-visualizer'));

    const staticBars = f.bars.length;
    f.audio.play();
    assert.equal(f.frames.size, 1);
    f.flushFrame();
    assert.ok(f.bars.length > staticBars, 'playing should render live spectrum bars');
    assert.equal(f.analysers[0].reads, 1);
    assert.equal(f.frames.size, 1, 'animation should continue while playing');

    f.audio.pause();
    assert.equal(f.frames.size, 0, 'pause must cancel the animation frame');
});

test('same-origin media uses createMediaElementSource when captureStream is unavailable', () => {
    const f = fixture({ captureStream: false });
    const binding = f.api.attach(f.audio, f.canvas);
    assert.equal(binding.graph.type, 'element');
    assert.equal(f.mediaSources.length, 1);
    assert.equal(f.mediaSources[0].element, f.audio);
    assert.equal(f.mediaSources[0].connections[0], f.analysers[0]);
    assert.equal(f.analysers[0].connections[0], f.contexts[0].destination);
});

test('remote media without CORS uses captureStream and leaves crossOrigin untouched', () => {
    const f = fixture({ src: 'https://cdn.example.com/music/test.mp3' });
    const binding = f.api.attach(f.audio, f.canvas);
    assert.equal(binding.graph.type, 'stream');
    assert.equal(f.mediaSources.length, 0);
    assert.equal(f.audio.crossOrigin, '');
    f.audio.play();
    f.flushFrame();
    assert.ok(f.bars.length > 0);
});

test('remote media without CORS or captureStream falls back to the CSS equalizer', () => {
    const f = fixture({ src: 'https://cdn.example.com/music/test.mp3', captureStream: false });
    const binding = f.api.attach(f.audio, f.canvas);
    assert.ok(binding);
    assert.equal(binding.graph, null);
    assert.equal(f.contexts.length, 0);
    assert.equal(f.parent.classList.contains('has-audio-visualizer'), false);
    f.audio.play();
    assert.equal(f.frames.size, 0);
});

test('explicit CORS mode permits the media-element fallback for remote media', () => {
    const f = fixture({
        src: 'https://cdn.example.com/music/test.mp3',
        crossOrigin: 'anonymous',
        captureStream: false
    });
    const binding = f.api.attach(f.audio, f.canvas);
    assert.equal(binding.graph.type, 'element');
    assert.equal(f.audio.crossOrigin, 'anonymous');
});

test('InvalidStateError from an existing media source is contained and keeps CSS fallback', () => {
    const f = fixture({ captureStream: false, mediaSourceError: true });
    const binding = f.api.attach(f.audio, f.canvas);
    assert.ok(binding);
    assert.equal(binding.graph, null);
    assert.equal(binding.graphBlocked, true);
    assert.equal(f.contexts.length, 1);
    assert.equal(f.contexts[0].closed, true);
    assert.equal(f.parent.classList.contains('has-audio-visualizer'), false);
    f.audio.play();
    assert.equal(f.frames.size, 0);
});

test('repeated attach is idempotent and detach releases every resource', () => {
    const f = fixture();
    const first = f.api.attach(f.audio, f.canvas);
    const second = f.api.attach(f.audio, f.canvas);
    assert.equal(first, second);
    assert.equal(f.contexts.length, 1);
    assert.equal(f.streamSources.length, 1);

    f.audio.play();
    assert.equal(f.frames.size, 1);
    assert.equal(f.api.detach(f.audio), true);
    assert.equal(first.destroyed, true);
    assert.equal(f.frames.size, 0);
    assert.equal(f.contexts[0].closed, true);
    assert.equal(f.streamSources[0].disconnected, true);
    assert.equal(f.analysers[0].disconnected, true);
    assert.equal(f.streams[0].getTracks()[0].stopped, true);
    assert.equal(f.resizeObservers[0].disconnected, true);
    assert.equal(f.intersectionObservers[0].disconnected, true);
    assert.equal(f.parent.classList.contains('has-audio-visualizer'), false);
    assert.equal(f.api.detach(f.audio), false);
});

test('reduced motion, hidden documents and offscreen canvases stay static', () => {
    const f = fixture();
    f.api.attach(f.audio, f.canvas);
    f.audio.play();
    assert.equal(f.frames.size, 1);

    f.setHidden(true);
    assert.equal(f.frames.size, 0);
    f.setHidden(false);
    assert.equal(f.frames.size, 1);

    f.setIntersection(false);
    assert.equal(f.frames.size, 0);
    f.setIntersection(true);
    assert.equal(f.frames.size, 1);

    f.setReducedMotion(true);
    assert.equal(f.frames.size, 0);
    f.setReducedMotion(false);
    assert.equal(f.frames.size, 1);
});

test('graph creation waits for a known media source', () => {
    const f = fixture({ src: '' });
    const binding = f.api.attach(f.audio, f.canvas);
    assert.equal(binding.graph, null);
    assert.equal(f.contexts.length, 0);

    f.audio.src = 'http://localhost/music/later.mp3';
    f.audio.currentSrc = f.audio.src;
    f.audio.dispatchEvent({ type: 'loadedmetadata' });
    assert.equal(binding.graph.type, 'stream');
    assert.equal(f.contexts.length, 1);
});

test('player ready/disposed events attach and detach the current audio element', () => {
    const f = fixture();
    f.window.dispatchEvent({ type: 'neko:music-player-ready', detail: { player: { audio: f.audio }, audio: f.audio } });
    assert.equal(f.contexts.length, 1);
    assert.ok(f.parent.classList.contains('has-audio-visualizer'));

    f.window.dispatchEvent({ type: 'neko:music-player-disposed', detail: { player: { audio: f.audio }, audio: f.audio } });
    assert.equal(f.contexts[0].closed, true);
    assert.equal(f.parent.classList.contains('has-audio-visualizer'), false);
});

test('destroy is idempotent and removes global event handlers', () => {
    const f = fixture();
    const binding = f.api.attach(f.audio, f.canvas);
    const windowListeners = f.window.listeners.get('neko:music-player-ready').size;
    const documentListeners = f.document.listeners.get('DOMContentLoaded').size;
    f.api.destroy();
    assert.equal(binding.destroyed, true);
    assert.equal(f.contexts[0].closed, true);
    assert.equal(f.window.listeners.get('neko:music-player-ready').size, windowListeners - 1);
    assert.equal(f.document.listeners.get('DOMContentLoaded').size, documentListeners - 1);
    f.api.destroy();
    f.window.dispatchEvent({ type: 'neko:music-player-ready', detail: { audio: f.audio } });
    assert.equal(f.contexts.length, 1);
});

test('templates, lifecycle hooks and styles include the visualizer without removing fallback markup', () => {
    const musicUi = read('static/jukebox/music_ui.js');
    const css = read('static/css/music_ui.css');
    const chat = read('templates/chat.html');
    const index = read('templates/index.html');
    assert.equal((musicUi.match(/class="music-bar-visualizer"/g) || []).length, 2);
    assert.equal((musicUi.match(/class="music-bar-equalizer"/g) || []).length, 2);
    assert.equal((musicUi.match(/class="music-bar-equalizer-bar"/g) || []).length, 6);
    assert.match(musicUi, /window\.music_ui\.getMusicPlayerInstance = getMusicPlayerInstance/);
    assert.match(musicUi, /neko:music-player-ready/);
    assert.match(musicUi, /neko:music-player-disposed/);
    assert.match(css, /\.music-bar-cover\.has-audio-visualizer \.music-bar-visualizer/);
    assert.match(css, /prefers-reduced-motion: reduce/);
    assert.match(chat, /music_ui\.js[^\n]*\n\s*<script src="\/static\/jukebox\/audio-visualizer\.js/);
    assert.match(index, /music_ui\.js[^\n]*\n\s*<script src="\/static\/jukebox\/audio-visualizer\.js/);
});
