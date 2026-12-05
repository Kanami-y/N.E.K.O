#!/usr/bin/env python3
"""Reproducible off-screen liquid-glass baseline using production GLSL.

The harness reads the shader literals directly from renderer.ts and reproduces
renderer.ts's scissored lens -> blit -> copy loop on Mesa llvmpipe EGL.  It does
not modify the repository.  Timings include gl.finish(), so they are synchronized
CPU wall time for the software GL implementation, not a hardware-GPU claim.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import platform
import re
import statistics
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import moderngl
import numpy as np
from PIL import Image, ImageDraw

STAGE_W = 800.0
STAGE_H = 600.0
SCISSOR_TEST = 0x0C11
DEFAULT_REPO = Path(__file__).resolve().parents[1]
SCENARIOS = ("static", "pointer", "jelly", "stream")
COUNTS = (1, 10, 50, 100)
DPRS = (1.0, 1.75)
CAPTURE_FRAMES = {"static": 0, "pointer": 30, "jelly": 12, "stream": 30}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def shader_const(path: Path, name: str) -> str:
    source = path.read_text(encoding="utf-8")
    match = re.search(rf"^const {name} = `([^`]+)`;$", source, re.MULTILINE)
    if not match:
        raise RuntimeError(f"{path}: shader literal {name} not found")
    glsl = match.group(1)
    if not glsl.startswith("#version 300 es\n"):
        raise RuntimeError(f"{path}: {name} is not GLSL ES 3.00")
    return glsl.replace("#version 300 es", "#version 330", 1)


def effective_dpr(lens_count: int, requested: float) -> float:
    # Exact production policy from renderer.ts resize().
    cap = 1.0 if lens_count > 80 else 1.25 if lens_count > 40 else 1.75
    return min(requested, cap)


@dataclass(frozen=True)
class Lens:
    left: float
    top: float
    width: float
    height: float
    radius: float
    kind: str


def make_layout(count: int) -> list[Lens]:
    """Deterministic representative layouts in CSS pixels, top-left origin."""
    if count == 1:
        return [Lens(80, 80, 640, 440, 34, "panel")]
    if count == 10:
        cols, rows, w, h, gap, radius = 5, 2, 120, 72, 16, 18
    elif count == 50:
        cols, rows, w, h, gap, radius = 10, 5, 64, 80, 8, 16
    elif count == 100:
        cols, rows, w, h, gap, radius = 10, 10, 64, 36, 8, 12
    else:
        raise ValueError(count)
    total_w = cols * w + (cols - 1) * gap
    total_h = rows * h + (rows - 1) * gap
    x0 = (STAGE_W - total_w) / 2
    y0 = (STAGE_H - total_h) / 2
    return [
        Lens(x0 + (i % cols) * (w + gap), y0 + (i // cols) * (h + gap), w, h, radius, "free")
        for i in range(count)
    ]


def artwork_image(width: int, height: int) -> np.ndarray:
    """Deterministic painted scene; same construction family as gl_compare.py."""
    im = Image.new("RGB", (width, height))
    px = im.load()
    for y in range(height):
        for x in range(width):
            t = (x / max(width - 1, 1) + y / max(height - 1, 1)) / 2
            if t < 0.45:
                u = t / 0.45
                a, b = (220, 234, 255), (159, 216, 240)
            else:
                u = (t - 0.45) / 0.55
                a, b = (159, 216, 240), (249, 215, 184)
            px[x, y] = tuple(round(a[i] + (b[i] - a[i]) * u) for i in range(3))
    d = ImageDraw.Draw(im)
    sx, sy = width / STAGE_W, height / STAGE_H
    d.ellipse((60 * sx, 148 * sy, 300 * sx, 276 * sy), fill=(0, 144, 207))
    d.ellipse((336 * sx, 92 * sy, 528 * sx, 188 * sy), fill=(94, 200, 255))
    # WebGL texture origin is bottom-left; production uploads Canvas2D with
    # UNPACK_FLIP_Y_WEBGL=true, which is equivalent to this vertical flip.
    return np.dstack([np.asarray(im)[::-1], np.full((height, width), 255, dtype=np.uint8)])


class Spring:
    """Exact bounded-timestep spring from jelly-physics.ts."""

    def __init__(self, value: float = 0.0):
        self.value = value
        self.velocity = 0.0
        self.target = value

    def step(self, dt: float, stiffness: float, damping: float) -> float:
        remaining = min(max(dt, 0), 0.08)
        while remaining > 0:
            h = min(remaining, 1 / 180)
            self.velocity += ((self.target - self.value) * stiffness - self.velocity * damping) * h
            self.value += self.velocity * h
            remaining -= h
        if abs(self.velocity) < 0.025 and abs(self.target - self.value) < 0.005:
            self.value = self.target
            self.velocity = 0
        return self.value

    @property
    def moving(self) -> bool:
        return abs(self.velocity) > 0.025 or abs(self.target - self.value) > 0.005


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


class ScenarioState:
    def __init__(self, scenario: str, count: int):
        self.scenario = scenario
        self.count = count
        self.frame = 0
        self.time = 0.0
        self.wave_time = 0.0
        self.motion = scenario != "static"
        self.pointer = {"x": STAGE_W * 0.25, "y": STAGE_H * 0.85}
        self.smooth = dict(self.pointer)
        self.active_index = count // 2
        self.x = Spring()
        self.y = Spring()
        self.press = Spring()
        self.stretch = Spring()
        self.bend_x = Spring()
        self.bend_y = Spring()
        self.held = False
        self.optical = {"bend": [0.0, 0.0], "pressure": 0.0, "energy": 0.0}
        self.selected = 0.0

    def advance(self, dpr: float) -> None:
        dt = 1.0 / 60.0
        self.frame += 1
        if self.motion:
            self.time += dt
        if self.scenario == "pointer":
            self.pointer["x"] = STAGE_W * (0.5 + 0.34 * math.sin(self.frame * 0.17))
            self.pointer["y"] = STAGE_H * (0.5 + 0.34 * math.cos(self.frame * 0.13))
        if self.scenario == "jelly":
            self.held = (self.frame % 60) < 45
            self.press.target = 1.0 if self.held else 0.0
            self.x.target = clamp(5.0 * math.sin(self.frame * 0.25), -5, 5) if self.held else 0.0
            self.y.target = clamp(4.0 * math.cos(self.frame * 0.21), -5, 5) if self.held else 0.0
            amount = 0.7
            damping = 22 if self.held else 17
            self.x.step(dt, 260, damping)
            self.y.step(dt, 260, damping)
            self.press.step(dt, 310, 18)
            speed = math.hypot(self.x.velocity, self.y.velocity)
            normalized = min(speed / 2400, 0.25)
            self.stretch.target = normalized * amount
            self.stretch.step(dt, 230, 15)
            self.bend_x.target = clamp((self.x.target - self.x.value) * 0.12, -11, 11) * amount
            self.bend_y.target = clamp((self.y.target - self.y.value) * 0.12, -11, 11) * amount
            self.bend_x.step(dt, 190, 14)
            self.bend_y.step(dt, 190, 14)
            pressure = clamp(self.press.value, 0, 1.16)
            self.optical = {
                "bend": [self.bend_x.value, self.bend_y.value],
                "pressure": pressure,
                "energy": abs(self.stretch.value) + math.hypot(self.bend_x.value, self.bend_y.value) * 0.015,
            }
            self.selected = 0.6 if self.held else 0.0
        elif self.scenario == "stream":
            self.wave_time += dt
        lerp = 1 - math.exp(-dt * 13)
        self.smooth["x"] += (self.pointer["x"] * dpr - self.smooth["x"]) * lerp
        self.smooth["y"] += (self.pointer["y"] * dpr - self.smooth["y"]) * lerp

    def optics_for(self, index: int) -> tuple[dict[str, Any], float]:
        if self.scenario == "jelly" and index == self.active_index:
            return self.optical, self.selected
        return {"bend": [0.0, 0.0], "pressure": 0.0, "energy": 0.0}, 0.0

    def streaming_for(self, index: int) -> bool:
        return self.scenario == "stream" and index == self.active_index


class GLRenderer:
    def __init__(
        self,
        ctx: moderngl.Context,
        programs: dict[str, moderngl.Program],
        vaos: dict[str, moderngl.VertexArray],
        count: int,
        dpr: float,
    ):
        self.ctx = ctx
        self.programs = programs
        self.vaos = vaos
        self.count = count
        self.dpr = dpr
        self.width = round(STAGE_W * dpr)
        self.height = round(STAGE_H * dpr)
        self.layout = make_layout(count)
        self.lenses = [
            {
                "x": g.left * dpr,
                "y": (STAGE_H - g.top - g.height) * dpr,
                "w": g.width * dpr,
                "h": g.height * dpr,
                "r": g.radius * dpr,
                "kind": g.kind,
                "inverse": (1.0, 0.0, 0.0, 1.0),
            }
            for g in self.layout
        ]
        art = artwork_image(self.width, self.height)
        self.art_texture = ctx.texture((self.width, self.height), 4, art.tobytes())
        self.art_texture.filter = (moderngl.LINEAR, moderngl.LINEAR)
        self.art_texture.repeat_x = False
        self.art_texture.repeat_y = False
        self.source_texture = ctx.texture((self.width, self.height), 4)
        self.destination_texture = ctx.texture((self.width, self.height), 4)
        self.output_texture = ctx.texture((self.width, self.height), 4)
        for texture in (self.source_texture, self.destination_texture, self.output_texture):
            texture.filter = (moderngl.LINEAR, moderngl.LINEAR)
            texture.repeat_x = False
            texture.repeat_y = False
        self.source = ctx.framebuffer([self.source_texture])
        self.destination = ctx.framebuffer([self.destination_texture])
        self.output = ctx.framebuffer([self.output_texture])
        ctx.disable(moderngl.DEPTH_TEST)
        ctx.disable(moderngl.BLEND)

    @staticmethod
    def set_uniform(program: moderngl.Program, name: str, value: Any) -> None:
        if name in program:
            program[name] = value

    def render(self, state: ScenarioState) -> dict[str, Any]:
        ctx = self.ctx
        w, h, dpr = self.width, self.height, self.dpr
        ctx.viewport = (0, 0, w, h)
        ctx.active_texture = 0
        source = self.source
        destination = self.destination
        union: dict[str, float] | None = None
        rects: list[tuple[int, int, int, int]] = []

        source.use()
        self.art_texture.use(0)
        bg = self.programs["background"]
        self.set_uniform(bg, "uArtwork", 0)
        self.set_uniform(bg, "uResolution", (w, h))
        self.set_uniform(bg, "uQuad", (0.0, 0.0, float(w), float(h)))
        self.set_uniform(bg, "uTime", state.time)
        self.set_uniform(bg, "uAnimate", 1.0 if state.motion else 0.0)
        self.set_uniform(bg, "uGrid", 0.0)
        self.set_uniform(bg, "uBrightness", 0.95)
        self.vaos["background"].render(moderngl.TRIANGLES)

        ctx.enable(SCISSOR_TEST)
        for index, g in enumerate(self.lenses):
            pad = 36 * dpr
            x = max(0, math.ceil(g["x"] - pad))
            y = max(0, math.ceil(g["y"] - pad))
            right = min(w, math.floor(g["x"] + g["w"] + pad))
            top = min(h, math.floor(g["y"] + g["h"] + pad))
            rw, rh = right - x, top - y
            if rw <= 0 or rh <= 0:
                continue
            rects.append((x, y, rw, rh))
            if union is None:
                union = {"x": x, "y": y, "right": right, "top": top}
            else:
                union["x"] = min(union["x"], x)
                union["y"] = min(union["y"], y)
                union["right"] = max(union["right"], right)
                union["top"] = max(union["top"], top)
            ctx.scissor = (x, y, rw, rh)
            destination.use()
            self.source_texture.use(0)
            lens = self.programs["lens"]
            optical, selected = state.optics_for(index)
            streaming = state.streaming_for(index)
            if streaming:
                optic_kind = 1.0
                slosh = 0.5 + 0.24 * math.sin(state.wave_time * 0.9) * math.sin(state.wave_time * 0.33 + 1.7)
                optic = (slosh, 0.3 + 0.18 * math.sin(state.wave_time * 1.35 + 0.6), 0.0, 0.0)
                flow = -1.0
            else:
                optic_kind = 0.0
                optic = (0.0, 0.0, 0.0, 0.0)
                flow = -1.0
            tint = {"panel": 0.14, "dock": 0.095, "small": 0.12, "selected": 0.19, "free": 0.012, "menu": 0.60}
            hover = 1.0 if g["x"] <= state.smooth["x"] <= g["x"] + g["w"] and g["y"] <= state.smooth["y"] <= g["y"] + g["h"] else 0.0
            values = {
                "uScene": 0,
                "uResolution": (w, h),
                "uQuad": (float(x), float(y), float(rw), float(rh)),
                "uBox": (g["x"], g["y"], g["w"], g["h"]),
                "uLocalSize": (g["w"], g["h"]),
                "uInverse": g["inverse"],
                "uBend": (optical["bend"][0] * dpr, -optical["bend"][1] * dpr),
                "uPressure": optical["pressure"],
                "uEnergy": optical["energy"],
                "uPointer": (state.smooth["x"], state.smooth["y"]),
                "uRadius": g["r"],
                "uScale": dpr,
                "uRefraction": 0.90,
                "uBlur": 0.24,
                "uDispersion": 0.65,
                "uTint": tint.get(g["kind"], 0.13),
                "uDark": 0.0,
                "uCompare": 0.0,
                "uHover": hover,
                "uAccent": (0.25, 0.51, 0.87, selected * 0.17),
                "uOpacity": 1.0,
                "uOpticKind": optic_kind,
                "uOptic": optic,
                "uEmission": (0.32, 0.73, 0.51),
                "uTintColor": (0.97, 0.985, 1.0),
                "uHighlightColor": (1.0, 1.0, 1.0),
                "uFlow": flow,
                "uZoom": 1.0,
                "uWaveTime": state.wave_time,
            }
            for name, value in values.items():
                self.set_uniform(lens, name, value)
            self.vaos["lens"].render(moderngl.TRIANGLES)
            # Scissor remains enabled, so this full-size blit command touches
            # exactly the padded lens rectangle, matching renderer.ts.
            ctx.copy_framebuffer(source, destination)

        ctx.disable(SCISSOR_TEST)
        self.output.use()
        self.source_texture.use(0)
        copy = self.programs["copy"]
        self.set_uniform(copy, "uScene", 0)
        self.set_uniform(copy, "uResolution", (w, h))
        self.set_uniform(copy, "uQuad", (0.0, 0.0, float(w), float(h)))
        self.set_uniform(copy, "uOpacity", 1.0)
        self.vaos["copy"].render(moderngl.TRIANGLES)

        blit_pixels = sum(rw * rh for _, _, rw, rh in rects)
        union_pixels = 0 if union is None else (union["right"] - union["x"]) * (union["top"] - union["y"])
        canvas_pixels = w * h
        # Exact minimum explicit color traffic for this command sequence:
        # background write + lens writes + blit read/write + copy write.
        color_bytes = 4 * canvas_pixels + 4 * blit_pixels + 8 * blit_pixels + 4 * canvas_pixels
        return {
            "lenses": len(rects),
            "blits": len(rects),
            "blitPixels": blit_pixels,
            "unionPixels": union_pixels,
            "drawCalls": len(rects) + 2,
            "canvasPixels": canvas_pixels,
            "lensRectPixels": blit_pixels,
            "lensRectCoverage": blit_pixels / canvas_pixels,
            "unionCoverage": union_pixels / canvas_pixels,
            "minColorBytesPerFrame": color_bytes,
            "minColorMiBPerFrame": color_bytes / (1024 * 1024),
            "minColorMiBPerSecondAt60": color_bytes * 60 / (1024 * 1024),
            # Worst-case shader scene fetches: base + 9-tap blur + 2 chromatic
            # + environment + ambient. This is an upper bound, not DRAM traffic.
            "maxSceneTextureFetchLowerBoundBytes": blit_pixels * 14 * 4,
        }

    def read_top_down_rgba(self) -> np.ndarray:
        raw = self.output.read(components=4, alignment=1)
        return np.frombuffer(raw, dtype=np.uint8).reshape(self.height, self.width, 4)[::-1].copy()


def git_info(repo: Path) -> dict[str, str]:
    def run(*args: str) -> str:
        return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()
    return {
        "commit": run("rev-parse", "HEAD"),
        "tree": run("rev-parse", "HEAD^{tree}"),
        "branch": run("branch", "--show-current"),
        "statusPorcelain": run("status", "--porcelain"),
        "describe": run("log", "-1", "--format=%s"),
    }


def percentile95(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]


def run(args: argparse.Namespace) -> dict[str, Any]:
    repo = args.repo.resolve()
    renderer_path = repo / "frontend/react-neko-chat/src/liquid-glass/renderer.ts"
    if not renderer_path.is_file():
        raise FileNotFoundError(renderer_path)
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    screenshots = out / "screenshots"
    screenshots.mkdir(exist_ok=True)

    ctx = moderngl.create_standalone_context(require=330, backend="egl")
    shader_sources = {name: shader_const(renderer_path, name) for name in ("VERTEX", "BACKGROUND", "COPY", "LENS")}
    programs = {
        name.lower(): ctx.program(vertex_shader=shader_sources["VERTEX"], fragment_shader=shader_sources[name])
        for name in ("BACKGROUND", "COPY", "LENS")
    }
    quad = np.array([-1, -1, 1, -1, -1, 1, -1, 1, 1, -1, 1, 1], dtype="f4")
    vbo = ctx.buffer(quad.tobytes())
    vaos = {name: ctx.vertex_array(program, [(vbo, "2f", "aPosition")]) for name, program in programs.items()}

    info = git_info(repo)
    source_hashes = {
        str(renderer_path.relative_to(repo)): sha256_bytes(renderer_path.read_bytes()),
        "frontend/react-neko-chat/src/liquid-glass/jelly-physics.ts": sha256_bytes((repo / "frontend/react-neko-chat/src/liquid-glass/jelly-physics.ts").read_bytes()),
        "frontend/react-neko-chat/src/liquid-glass/jelly.ts": sha256_bytes((repo / "frontend/react-neko-chat/src/liquid-glass/jelly.ts").read_bytes()),
    }
    env = {
        "LP_NUM_THREADS": os.environ.get("LP_NUM_THREADS", "<unset>"),
        "OMP_NUM_THREADS": os.environ.get("OMP_NUM_THREADS", "<unset>"),
        "PYTHONHASHSEED": os.environ.get("PYTHONHASHSEED", "<unset>"),
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "moderngl": moderngl.__version__,
        "numpy": np.__version__,
    }
    gl_info = {key: ctx.info.get(key) for key in ("GL_VENDOR", "GL_RENDERER", "GL_VERSION", "GL_SHADING_LANGUAGE_VERSION")}
    manifest: dict[str, Any] = {
        "schema": "liquid-glass-baseline-v1",
        "repo": str(repo),
        "git": info,
        "sourceSha256": source_hashes,
        "environment": env,
        "gl": gl_info,
        "timerQuerySupported": bool(ctx.info.get("GL_EXT_disjoint_timer_query") or ctx.info.get("GL_ARB_timer_query")),
        "stageCss": {"width": STAGE_W, "height": STAGE_H},
        "dprPolicy": "min(requested, 1.0 if lenses>80 else 1.25 if lenses>40 else 1.75)",
        "layouts": {str(n): [g.__dict__ for g in make_layout(n)] for n in args.counts},
        "timing": {
            "warmupFrames": args.warmup,
            "measuredFramesPerRepeat": args.frames,
            "repeats": args.repeats,
            "includes": "CPU submission + gl.finish() synchronization; llvmpipe software rasterization",
        },
        "scenarios": list(args.scenarios),
        "requestedDprs": list(args.dprs),
        "results": [],
    }

    all_rows: list[dict[str, Any]] = []
    for count in args.counts:
        for requested_dpr in args.dprs:
            dpr = effective_dpr(count, requested_dpr)
            renderer = GLRenderer(ctx, programs, vaos, count, dpr)
            for scenario in args.scenarios:
                key = f"n{count:03d}_{scenario}_requested{requested_dpr:g}"
                samples_ns: list[float] = []
                last_stats: dict[str, Any] = {}
                for _repeat in range(args.repeats):
                    state = ScenarioState(scenario, count)
                    for _ in range(args.warmup):
                        state.advance(dpr)
                        renderer.render(state)
                    ctx.finish()
                    for _ in range(args.frames):
                        state.advance(dpr)
                        start = time.perf_counter_ns()
                        last_stats = renderer.render(state)
                        ctx.finish()
                        samples_ns.append(time.perf_counter_ns() - start)
                samples_ms = [value / 1e6 for value in samples_ns]
                timing = {
                    "samplesMs": samples_ms,
                    "medianMs": statistics.median(samples_ms),
                    "meanMs": statistics.mean(samples_ms),
                    "minMs": min(samples_ms),
                    "maxMs": max(samples_ms),
                    "p95Ms": percentile95(samples_ms),
                    "effectiveFps": 1000.0 / statistics.median(samples_ms),
                }
                capture_state = ScenarioState(scenario, count)
                for _ in range(CAPTURE_FRAMES[scenario]):
                    capture_state.advance(dpr)
                capture_stats = renderer.render(capture_state)
                ctx.finish()
                rgba = renderer.read_top_down_rgba()
                png_path = screenshots / f"{key}.png"
                Image.fromarray(rgba, mode="RGBA").save(png_path, optimize=True)
                result = {
                    "key": key,
                    "lensCount": count,
                    "scenario": scenario,
                    "requestedDpr": requested_dpr,
                    "effectiveDpr": dpr,
                    "dprCapped": dpr != requested_dpr,
                    "internalSize": [renderer.width, renderer.height],
                    "captureFrame": CAPTURE_FRAMES[scenario],
                    "captureTimeSeconds": capture_state.time,
                    "captureWaveTimeSeconds": capture_state.wave_time,
                    "stats": capture_stats,
                    "timing": timing,
                    "pixelSha256TopDownRgba": sha256_bytes(rgba.tobytes()),
                    "pngSha256": sha256_bytes(png_path.read_bytes()),
                    "png": str(png_path.relative_to(out)),
                }
                manifest["results"].append(result)
                row = {
                    "key": key,
                    "lenses": count,
                    "scenario": scenario,
                    "requested_dpr": requested_dpr,
                    "effective_dpr": dpr,
                    "width": renderer.width,
                    "height": renderer.height,
                    "draw_calls": capture_stats["drawCalls"],
                    "blits": capture_stats["blits"],
                    "blit_pixels": capture_stats["blitPixels"],
                    "union_pixels": capture_stats["unionPixels"],
                    "min_color_mib_per_frame": capture_stats["minColorMiBPerFrame"],
                    "min_color_mib_per_s_60": capture_stats["minColorMiBPerSecondAt60"],
                    "median_ms": timing["medianMs"],
                    "p95_ms": timing["p95Ms"],
                    "effective_fps": timing["effectiveFps"],
                    "pixel_sha256": result["pixelSha256TopDownRgba"],
                }
                all_rows.append(row)
                print(
                    f"{key}: {renderer.width}x{renderer.height} dpr={dpr:g} "
                    f"draws={capture_stats['drawCalls']} blits={capture_stats['blits']} "
                    f"blitPx={capture_stats['blitPixels']} unionPx={capture_stats['unionPixels']} "
                    f"MiB/f={capture_stats['minColorMiBPerFrame']:.3f} "
                    f"med={timing['medianMs']:.3f}ms p95={timing['p95Ms']:.3f}ms "
                    f"sha={result['pixelSha256TopDownRgba'][:12]}",
                    flush=True,
                )
            renderer.source.release()
            renderer.destination.release()
            renderer.output.release()
            renderer.art_texture.release()
            renderer.source_texture.release()
            renderer.destination_texture.release()
            renderer.output_texture.release()

    (out / "baseline.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    with (out / "summary.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(all_rows[0]))
        writer.writeheader()
        writer.writerows(all_rows)
    files = sorted(path for path in out.rglob("*") if path.is_file() and path.name != "manifest.sha256")
    (out / "manifest.sha256").write_text(
        "".join(f"{sha256_bytes(path.read_bytes())}  {path.relative_to(out)}\n" for path in files),
        encoding="utf-8",
    )
    print(f"Wrote {out / 'baseline.json'}")
    return manifest


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=DEFAULT_REPO)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--counts", type=int, nargs="+", default=list(COUNTS), choices=COUNTS)
    parser.add_argument("--scenarios", nargs="+", default=list(SCENARIOS), choices=SCENARIOS)
    parser.add_argument("--dprs", type=float, nargs="+", default=list(DPRS), choices=DPRS)
    parser.add_argument("--frames", type=int, default=20)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--warmup", type=int, default=5)
    return parser.parse_args()


if __name__ == "__main__":
    run(parse_args())
