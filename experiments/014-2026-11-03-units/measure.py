# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Measure the R ratios of experiment 014 and decide H1-H4 by their pre-registered rules (run.sh
step 6).

    PYTHONPATH=<checkout>/analysis <venv python> -P -s measure.py <out_dir> <results.json>

R = mean(Cycles) / mean(Painterly) per region and channel, over interior pixels (a pixel whose 3x3
neighbourhood lies inside the image and holds its own object id). Cycles is averaged over its seeds;
Painterly is one value per seed. The ensemble spread of R is taken over the Painterly seeds, with
the 99 % prediction interval of painterly_analysis.ensemble.prediction_interval (alpha =
ensemble.DEFAULT_ALPHA). Cycles' own noise is reported separately as its relative standard deviation
across its seeds.

H1 and H4 are decided by exact equality of every interior pixel's stored float32 value with its
expected value (no tolerance). H2 is decided on the (region, channel) prediction intervals. H3 is
decided on the ratios of two radii per seed.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from painterly_analysis import ensemble

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import exp_config as cfg  # noqa: E402

SCENE_NAMES = (
    "s1",
    *(f"s2_r{r:g}_p{p:g}" for r in cfg.POINT_RADII for p in cfg.POINT_POWERS),
    "s3",
)
CHANNELS = ("R", "G", "B")


def interior_masks(object_id: np.ndarray) -> dict[int, np.ndarray]:
    """For every id, the pixels whose 3x3 neighbourhood lies in the image and holds that id only."""
    height, width = object_id.shape
    padded = np.pad(object_id, 1, mode="constant", constant_values=-2)
    inside = np.ones((height, width), dtype=bool)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            window = padded[1 + dy : 1 + dy + height, 1 + dx : 1 + dx + width]
            inside &= window == object_id
    masks = {}
    for value in np.unique(object_id):
        masks[int(value)] = inside & (object_id == value)
    return masks


def region_means(pixels: np.ndarray, masks: dict[int, np.ndarray]) -> dict[int, np.ndarray]:
    """Mean of each RGB channel over each region's interior pixels.

    Pixels are top-row-first (H, W, 3+).
    """
    return {
        v: pixels[..., :3][m].astype(np.float64).mean(axis=0) for v, m in masks.items() if m.any()
    }


def cycles_path(out: Path, name: str, seed: int) -> Path:
    return out / "cycles" / name / f"cycles-seed-{seed}.npy"


def painterly_path(out: Path, name: str, ghost: str, seed: int) -> Path:
    return out / "painterly" / name / f"ghost-{ghost}" / f"painterly-seed-{seed}.npy"


def load_scene(out: Path, name: str) -> dict:
    painterly_dir = out / "painterly" / name
    object_id = np.load(painterly_dir / "object_id.npy")
    names = {int(k): v for k, v in json.loads((painterly_dir / "names.json").read_text()).items()}
    names[cfg.BACKGROUND_ID] = "background"
    masks = interior_masks(object_id)
    cycles = [np.flipud(np.load(cycles_path(out, name, k))) for k in cfg.CYCLES_SEEDS]
    c_means = [region_means(c, masks) for c in cycles]
    painterly_by_ghost = {}
    gains = set()
    for label in ("on", "off"):
        ghost_dir = painterly_dir / f"ghost-{label}"
        if not ghost_dir.is_dir():
            continue
        seeds = []
        for j in cfg.PAINTERLY_SEEDS:
            meta = json.loads((ghost_dir / f"painterly-seed-{j}.json").read_text())
            gains.add(meta["emission_gain"])
            pix = np.flipud(np.load(painterly_path(out, name, label, j)))
            seeds.append(region_means(pix, masks))
        painterly_by_ghost[label] = seeds
    return {
        "names": names,
        "masks": masks,
        "cycles": c_means,
        "painterly": painterly_by_ghost,
        "gains": gains,
    }


def pi_of(values: np.ndarray) -> tuple[float | None, float | None]:
    if not np.all(np.isfinite(values)):
        return None, None
    lo, hi = ensemble.prediction_interval(values, ensemble.DEFAULT_ALPHA)
    return float(lo), float(hi)


def ratio_block(scene: dict, label: str, region: int) -> dict:
    """R for one region and ghost setting: the ensemble value, its per-seed values and their 99 %
    interval.
    """
    c = np.stack([m[region] for m in scene["cycles"]])  # (K, 3)
    p = np.stack([m[region] for m in scene["painterly"][label]])  # (J, 3)
    c_bar = c.mean(axis=0)
    with np.errstate(divide="ignore", invalid="ignore"):
        per_seed = c_bar[None, :] / p  # (J, 3)
        r_ens = c_bar / p.mean(axis=0)
    out = {}
    for i, ch in enumerate(CHANNELS):
        values = per_seed[:, i]
        lo, hi = pi_of(values)
        out[ch] = {
            "R": float(r_ens[i]) if np.isfinite(r_ens[i]) else None,
            "R_per_seed": [float(x) if np.isfinite(x) else None for x in values],
            "sd_over_seeds": float(np.std(values, ddof=1)) if np.all(np.isfinite(values)) else None,
            "pi99_lo": lo,
            "pi99_hi": hi,
            "cycles_mean": float(c_bar[i]),
            "cycles_rel_sd": float(np.std(c[:, i], ddof=1) / c_bar[i]) if c_bar[i] != 0 else None,
            "painterly_mean": float(p.mean(axis=0)[i]),
        }
    return out


def exact_check(pixels: np.ndarray, mask: np.ndarray, expected: np.ndarray) -> dict:
    """Every interior pixel of one region, in every channel, equals ``expected`` exactly.

    ``pixels`` is (H, W, 3+) float32 (stored values), ``expected`` is float32 of shape () or (3,).
    No tolerance: the comparison is ``==`` on the stored float32 values.
    """
    values = pixels[..., :3][mask]
    mismatched = int(np.count_nonzero(values != expected))
    dev = np.abs(values.astype(np.float64) - np.asarray(expected, dtype=np.float64))
    return {
        "pixels": int(mask.sum()),
        "mismatched_values": mismatched,
        "max_abs_deviation": float(dev.max()) if dev.size else None,
        "pass": bool(values.size > 0 and mismatched == 0),
    }


def painterly_expected(colour: np.ndarray, gain: float) -> np.ndarray:
    """float32 of colour · gain / BYTE_MAX · exposure: Painterly's stored value for one emitted hit
    (path.h:118 adds E · gain; the film writes L / passes / 255 · exposure, SPEC §8)."""
    return np.float32(np.asarray(colour, dtype=np.float64) * gain / cfg.BYTE_MAX * cfg.EXPOSURE)


def h1_block(out: Path, scenes: dict, gain: float, emitter_id: int, emitter_name: str) -> dict:
    """H1: S1 emitter pixels. Cycles stores EMITTER_COLOUR · EMITTER_STRENGTH; Painterly stores
    that times gain / 255."""
    masks = scenes["s1"]["masks"]
    mask = masks[emitter_id]
    colour = np.full(3, cfg.EMITTER_COLOUR * cfg.EMITTER_STRENGTH)
    exp_cycles = np.float32(colour)
    exp_painterly = painterly_expected(colour, gain)
    cy = [
        exact_check(np.flipud(np.load(cycles_path(out, "s1", k))), mask, exp_cycles)
        for k in cfg.CYCLES_SEEDS
    ]
    pa = [
        exact_check(np.flipud(np.load(painterly_path(out, "s1", "on", j))), mask, exp_painterly)
        for j in cfg.PAINTERLY_SEEDS
    ]
    passed = all(c["pass"] for c in cy) and all(p["pass"] for p in pa)
    return {
        "region": emitter_name,
        "expected_R": cfg.BYTE_MAX / gain,
        "expected_cycles_value": exp_cycles.tolist(),
        "expected_painterly_value": exp_painterly.tolist(),
        "rule": "exact equality of every interior pixel's stored float32 value",
        "cycles_checks": cy,
        "painterly_checks": pa,
        "verdict": "supported" if passed else "refuted",
    }


def h4_block(out: Path, scenes: dict, gain: float, world: dict) -> dict:
    """H4: S3 background pixels (object id -1). Cycles stores colour · strength; Painterly stores
    that times gain / 255 (path.h:88-91)."""
    mask = scenes["s3"]["masks"].get(cfg.BACKGROUND_ID)
    if mask is None or not mask.any():
        return {"verdict": "undecided", "reason": "no interior background pixel in s3"}
    colour = np.asarray(world["background_colour"], dtype=np.float64) * world["background_strength"]
    exp_cycles = np.float32(colour)
    exp_painterly = painterly_expected(colour, gain)
    cy = [
        exact_check(np.flipud(np.load(cycles_path(out, "s3", k))), mask, exp_cycles)
        for k in cfg.CYCLES_SEEDS
    ]
    pa = [
        exact_check(np.flipud(np.load(painterly_path(out, "s3", "on", j))), mask, exp_painterly)
        for j in cfg.PAINTERLY_SEEDS
    ]
    passed = all(c["pass"] for c in cy) and all(p["pass"] for p in pa)
    # Observation, not a verdict: the stored Cycles value is reproduced by a plain float32
    # sequential sum of the N = CYCLES_SAMPLES sample values, divided by N. This checks the size of
    # the effect; it is not a check of Cycles' accumulation code.
    seq = np.zeros(3, dtype=np.float32)
    sample = exp_cycles
    for _ in range(cfg.CYCLES_SAMPLES):
        seq = (seq + sample).astype(np.float32)
    mean_f32 = (seq / np.float32(cfg.CYCLES_SAMPLES)).astype(np.float32)
    cycles_stored = np.flipud(np.load(cycles_path(out, "s3", cfg.CYCLES_SEEDS[0])))[..., :3][mask]
    return {
        "region": "background",
        "expected_R": cfg.BYTE_MAX / gain,
        "expected_cycles_value": exp_cycles.tolist(),
        "expected_painterly_value": exp_painterly.tolist(),
        "rule": "the H1 rule (exact equality), on the interior background pixels of s3",
        "cycles_checks": cy,
        "painterly_checks": pa,
        "verdict": "supported" if passed else "refuted",
        "observation_sequential_float32_sum": {
            "samples": cfg.CYCLES_SAMPLES,
            "sequential_float32_mean": mean_f32.tolist(),
            "matches_cycles_seed_1_pixels": bool(np.all(cycles_stored == mean_f32)),
            "relative_deviation_from_expected": (mean_f32 / exp_cycles - 1.0).tolist(),
        },
    }


def h2_block(report: dict) -> dict:
    """H2: S1 surfaces, one constant inside every (region, channel) 99 % interval."""
    surfaces = [r for r in cfg.CORNELL_SURFACES if r in report["scenes"]["s1"]["regions"]]
    intervals = []
    for region in surfaces:
        for ch in CHANNELS:
            d = report["scenes"]["s1"]["regions"][region]["ghost_on"][ch]
            intervals.append((region, ch, d["pi99_lo"], d["pi99_hi"]))
    defined = [(r, c, lo, hi) for r, c, lo, hi in intervals if lo is not None]
    # The registered 'supported' condition, on the defined intervals only: one value in every one.
    # An empty intersection of the defined intervals already makes 'supported' false, whatever the
    # undefined ones are.
    if defined:
        lo_max_def = max(lo for _, _, lo, _ in defined)
        hi_min_def = min(hi for _, _, _, hi in defined)
        defined_common = lo_max_def <= hi_min_def
    else:
        lo_max_def = hi_min_def = None
        defined_common = False
    block = {
        "surfaces": surfaces,
        "intervals": [
            {"region": r, "channel": c, "lo": lo, "hi": hi} for r, c, lo, hi in intervals
        ],
        "defined_intervals_intersection": ([lo_max_def, hi_min_def] if defined else None),
        "defined_intervals_common_value_exists": bool(defined_common),
        "registered_outcome_on_defined_intervals": (
            "supported"
            if defined_common and len(defined) == len(intervals)
            else "refuted"
            if not defined_common
            else "undecided"
        ),
    }
    if any(lo is None for _, _, lo, _ in intervals) or not intervals:
        block["verdict"] = "undecided"
        block["reason"] = "a surface interval is undefined"
    elif defined_common:
        block["verdict"] = "supported"
        block["common_interval"] = [lo_max_def, hi_min_def]
    else:
        block["verdict"] = "refuted"
    return block


def h3_block(report: dict, ghost: str) -> dict:
    """H3 cells for one ghost setting: the ratio of R at the small radius to R at the large radius,
    per seed, with its 99 % interval, against the predicted 10^4 and the rival 1."""
    r_small, r_large = min(cfg.POINT_RADII), max(cfg.POINT_RADII)
    predicted = (r_large / r_small) ** 2  # R proportional to 1/r^2 (Cycles' P/(4 pi^2 r^2))
    rival = 1.0
    surfaces = [r for r in cfg.CORNELL_SURFACES if r in report["scenes"]["s1"]["regions"]]
    cells = {}
    for power in cfg.POINT_POWERS:
        a = f"s2_r{r_small:g}_p{power:g}"
        b = f"s2_r{r_large:g}_p{power:g}"
        for region in surfaces:
            for ch in CHANNELS:
                qa = np.array(
                    [
                        x if x is not None else np.nan
                        for x in report["scenes"][a]["regions"][region][f"ghost_{ghost}"][ch][
                            "R_per_seed"
                        ]
                    ]
                )
                qb = np.array(
                    [
                        x if x is not None else np.nan
                        for x in report["scenes"][b]["regions"][region][f"ghost_{ghost}"][ch][
                            "R_per_seed"
                        ]
                    ]
                )
                with np.errstate(divide="ignore", invalid="ignore"):
                    q = qa / qb
                lo, hi = pi_of(q)
                if lo is None:
                    verdict = "undecided"
                elif lo <= predicted <= hi and not (lo <= rival <= hi):
                    verdict = "supported"
                elif lo <= rival <= hi and not (lo <= predicted <= hi):
                    verdict = "refuted"
                else:
                    verdict = "undecided"
                cells[f"ghost-{ghost}/P{power:g}/{region}/{ch}"] = {
                    "ratio_ens": float(np.nanmean(q)) if np.all(np.isfinite(q)) else None,
                    "pi99": [lo, hi],
                    "verdict": verdict,
                }
    values = [v["verdict"] for v in cells.values()]
    if all(v == "supported" for v in values):
        verdict = "supported"
    elif all(v == "refuted" for v in values):
        verdict = "refuted"
    else:
        verdict = "undecided"
    return {
        "predicted_ratio": predicted,
        "rival_ratio": rival,
        "radii": [r_small, r_large],
        "cells": cells,
        "verdict": verdict,
        "cell_verdict_counts": {v: values.count(v) for v in sorted(set(values))},
    }


def main() -> None:
    out = Path(sys.argv[1]).resolve()
    results_path = Path(sys.argv[2]).resolve()
    scenes = {name: load_scene(out, name) for name in SCENE_NAMES}
    (gain,) = scenes["s1"]["gains"]
    names_to_id = {name: vid for vid, name in scenes["s1"]["names"].items()}
    structure = json.loads((out / "structure.json").read_text())
    world = structure["world"]
    report: dict = {"scenes": {}, "hypotheses": {}}

    for name, scene in scenes.items():
        block = {"regions": {}, "interior_pixels": {}}
        for vid, label_name in scene["names"].items():
            if vid not in scene["masks"]:
                continue
            block["interior_pixels"][label_name] = int(scene["masks"][vid].sum())
            entry = {"object_id": vid}
            for label in scene["painterly"]:
                entry[f"ghost_{label}"] = ratio_block(scene, label, vid)
            block["regions"][label_name] = entry
        report["scenes"][name] = block

    # H1: S1 emitter, the Light object (exact equality of stored values).
    emitter_id = names_to_id[cfg.CORNELL_EMITTER]
    h1 = h1_block(out, scenes, gain, emitter_id, cfg.CORNELL_EMITTER)
    h1["R"] = {
        ch: report["scenes"]["s1"]["regions"][cfg.CORNELL_EMITTER]["ghost_on"][ch]["R"]
        for ch in CHANNELS
    }
    report["hypotheses"]["H1"] = h1

    # H2: S1 surfaces. The script's verdict plus the defined-interval outcome.
    report["hypotheses"]["H2"] = h2_block(report)

    # H3: the ghost-on cells are the decisive ones of the frozen script (see README Deviations);
    # the ghost-off cells, which the item names, are reported with their own verdict.
    h3_on = h3_block(report, "on")
    h3_off = h3_block(report, "off")
    report["hypotheses"]["H3"] = {
        "decisive_setting": "ghost_lights on (frozen script; see README Deviations)",
        "verdict_ghost_on": h3_on["verdict"],
        "verdict_ghost_off": h3_off["verdict"],
        "ghost_on": h3_on,
        "ghost_off": h3_off,
        "radii": h3_on["radii"],
        "predicted_ratio": h3_on["predicted_ratio"],
        "rival_ratio": h3_on["rival_ratio"],
    }

    # H4: S3 background (exact equality of stored values).
    report["hypotheses"]["H4"] = h4_block(out, scenes, gain, world)

    # Linearity in power (not a hypothesis): R at the two powers, same radius, ratio should be 1.
    power_check = {}
    p_lo, p_hi = min(cfg.POINT_POWERS), max(cfg.POINT_POWERS)
    for r in cfg.POINT_RADII:
        a, b = f"s2_r{r:g}_p{p_hi:g}", f"s2_r{r:g}_p{p_lo:g}"
        for region in [x for x in cfg.CORNELL_SURFACES if x in report["scenes"]["s1"]["regions"]]:
            d = {}
            for ch in CHANNELS:
                qa = np.array(
                    report["scenes"][a]["regions"][region]["ghost_on"][ch]["R_per_seed"],
                    dtype=float,
                )
                qb = np.array(
                    report["scenes"][b]["regions"][region]["ghost_on"][ch]["R_per_seed"],
                    dtype=float,
                )
                with np.errstate(divide="ignore", invalid="ignore"):
                    lo, hi = pi_of(qa / qb)
                d[ch] = {"pi99": [lo, hi]}
            power_check[f"r{r:g}/{region}"] = d
    report["power_linearity_check"] = power_check

    anchor_path = out / "anchor.json"
    report["anchor"] = (
        json.loads(anchor_path.read_text()) if anchor_path.exists() else {"status": "not run"}
    )
    report["constants"] = {
        "resolution": cfg.RESOLUTION,
        "cycles_samples": cfg.CYCLES_SAMPLES,
        "cycles_seeds": list(cfg.CYCLES_SEEDS),
        "painterly_passes": cfg.PAINTERLY_PASSES,
        "painterly_seeds": list(cfg.PAINTERLY_SEEDS),
        "painterly_chain": cfg.PAINTERLY_CHAIN,
        "emission_gain": gain,
        "emitter_colour": cfg.EMITTER_COLOUR,
        "emitter_strength": cfg.EMITTER_STRENGTH,
        "world_background_colour": world["background_colour"],
        "world_background_strength": world["background_strength"],
        "alpha": ensemble.DEFAULT_ALPHA,
    }
    results_path.write_text(
        json.dumps(report, indent=2, sort_keys=True, default=float) + "\n", encoding="utf-8"
    )
    print(f"measure: wrote {results_path}")
    for key in ("H1", "H2", "H4"):
        print(key, report["hypotheses"][key]["verdict"])
    print("H3 ghost_on", report["hypotheses"]["H3"]["verdict_ghost_on"])
    print("H3 ghost_off", report["hypotheses"]["H3"]["verdict_ghost_off"])


main()
