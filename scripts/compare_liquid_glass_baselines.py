#!/usr/bin/env python3
"""Compare two liquid-glass baseline directories produced by run_baseline.py."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image


def load(path: Path) -> tuple[dict[str, Any], Path]:
    if path.is_dir():
        return json.loads((path / "baseline.json").read_text(encoding="utf-8")), path
    return json.loads(path.read_text(encoding="utf-8")), path.parent


def compare(baseline_path: Path, candidate_path: Path, args: argparse.Namespace) -> dict[str, Any]:
    baseline, baseline_dir = load(baseline_path)
    candidate, candidate_dir = load(candidate_path)
    base_results = {row["key"]: row for row in baseline["results"]}
    cand_results = {row["key"]: row for row in candidate["results"]}
    missing = sorted(set(base_results) - set(cand_results))
    extra = sorted(set(cand_results) - set(base_results))
    comparisons: list[dict[str, Any]] = []
    failures: list[str] = []
    for key in sorted(set(base_results) & set(cand_results)):
        base = base_results[key]
        cand = cand_results[key]
        base_png = baseline_dir / base["png"]
        cand_png = candidate_dir / cand["png"]
        base_image = np.asarray(Image.open(base_png).convert("RGBA"))
        cand_image = np.asarray(Image.open(cand_png).convert("RGBA"))
        if base_image.shape != cand_image.shape:
            failures.append(f"{key}: dimensions differ {base_image.shape} vs {cand_image.shape}")
            comparisons.append({"key": key, "visual": "dimension_mismatch"})
            continue
        delta = np.abs(base_image.astype(np.int16) - cand_image.astype(np.int16))
        changed = np.any(delta != 0, axis=2)
        visual = {
            "exact": base["pixelSha256TopDownRgba"] == cand["pixelSha256TopDownRgba"],
            "maxChannelDelta": int(delta.max()),
            "mae": float(delta.mean()),
            "changedPixels": int(changed.sum()),
            "changedFraction": float(changed.mean()),
            "baselinePixelSha256": base["pixelSha256TopDownRgba"],
            "candidatePixelSha256": cand["pixelSha256TopDownRgba"],
        }
        if not visual["exact"] and (
            visual["mae"] > args.max_mae or visual["changedFraction"] > args.max_changed_fraction
        ):
            failures.append(
                f"{key}: visual delta MAE={visual['mae']:.6f}, changed={visual['changedFraction']:.6%}"
            )
        base_ms = base["timing"]["medianMs"]
        cand_ms = cand["timing"]["medianMs"]
        base_mib = base["stats"]["minColorMiBPerFrame"]
        cand_mib = cand["stats"]["minColorMiBPerFrame"]
        timing_ratio = cand_ms / base_ms
        bandwidth_ratio = cand_mib / base_mib
        metrics = {
            "baselineMedianMs": base_ms,
            "candidateMedianMs": cand_ms,
            "timingRatio": timing_ratio,
            "baselineMinColorMiBPerFrame": base_mib,
            "candidateMinColorMiBPerFrame": cand_mib,
            "bandwidthRatio": bandwidth_ratio,
            "baselineDrawCalls": base["stats"]["drawCalls"],
            "candidateDrawCalls": cand["stats"]["drawCalls"],
            "baselineBlitPixels": base["stats"]["blitPixels"],
            "candidateBlitPixels": cand["stats"]["blitPixels"],
        }
        if args.enforce_metrics:
            if timing_ratio > 1 + args.timing_tolerance:
                failures.append(f"{key}: median time regressed {timing_ratio:.3f}x")
            if bandwidth_ratio > 1 + args.bandwidth_tolerance:
                failures.append(f"{key}: minimum color traffic regressed {bandwidth_ratio:.3f}x")
            if cand["stats"]["drawCalls"] > base["stats"]["drawCalls"]:
                failures.append(f"{key}: draw calls increased")
            if cand["stats"]["blitPixels"] > base["stats"]["blitPixels"]:
                failures.append(f"{key}: blit pixels increased")
        comparisons.append({"key": key, "visual": visual, "metrics": metrics})
    if missing:
        failures.append(f"candidate is missing {len(missing)} scenario(s): {', '.join(missing)}")
    if extra and not args.allow_extra:
        failures.append(f"candidate has {len(extra)} unexpected scenario(s): {', '.join(extra)}")
    return {
        "baseline": str(baseline_path),
        "candidate": str(candidate_path),
        "baselineCommit": baseline.get("git", {}).get("commit"),
        "candidateCommit": candidate.get("git", {}).get("commit"),
        "thresholds": {
            "maxMae": args.max_mae,
            "maxChangedFraction": args.max_changed_fraction,
            "enforceMetrics": args.enforce_metrics,
            "timingTolerance": args.timing_tolerance,
            "bandwidthTolerance": args.bandwidth_tolerance,
        },
        "missing": missing,
        "extra": extra,
        "comparisons": comparisons,
        "failures": failures,
        "passed": not failures,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--max-mae", type=float, default=0.0)
    parser.add_argument("--max-changed-fraction", type=float, default=0.0)
    parser.add_argument("--enforce-metrics", action="store_true")
    parser.add_argument("--timing-tolerance", type=float, default=0.35)
    parser.add_argument("--bandwidth-tolerance", type=float, default=0.05)
    parser.add_argument("--allow-extra", action="store_true")
    parser.add_argument("--json-out", type=Path)
    args = parser.parse_args()
    result = compare(args.baseline, args.candidate, args)
    text = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.json_out:
        args.json_out.write_text(text, encoding="utf-8")
    print(text, end="")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
