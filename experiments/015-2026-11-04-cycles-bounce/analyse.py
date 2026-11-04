# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Analyse experiment 015.

Computes the masks, the eight keys, the ensemble tests H1-H3, the H4 statistic, the scene check,
the exploratory numbers and the previews. Writes results.json and preview-*.png beside this file.

    PYTHONPATH=<checkout>/analysis <venv python> -P -s analyse.py <extension zip>

Inputs are the .npy renders under out/ (written by render_cycles.py and render_painterly.py), the
mask labels under out/labels/, and scene.json. Every statistic is computed with jax.numpy in
float64. The tests are those of painterly_analysis.ensemble only: compare_ensembles (H1-H3, with
its power guard), permutation_pvalue (H4) and min_attainable_pvalue (the H4 power check).
"""

from __future__ import annotations

import hashlib
import json
import struct
import sys
import zlib
from pathlib import Path

import jax.numpy as jnp
import numpy as np
from painterly_analysis import ensemble

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import exp_config as cfg  # noqa: E402

OUT = HERE / "out"
# Rec.709 luma weights (ITU-R BT.709 definition of relative luminance), for H4's luminance residual.
LUMA_WEIGHTS = (0.2126, 0.7152, 0.0722)
# sRGB transfer function (IEC 61966-2-1 definition), for the previews only.
SRGB_LINEAR_CUTOFF = 0.0031308
SRGB_LINEAR_SLOPE = 12.92
SRGB_GAMMA = 2.4
SRGB_OFFSET = 0.055
# PNG colour type 2 (truecolour RGB) and bit depth 8, from the PNG specification.
PNG_BIT_DEPTH = 8
PNG_COLOUR_TYPE_RGB = 2
PREVIEW_MAX_BYTES = 1_000_000
LABEL_NAMES = {value: name for name, value in cfg.LABELS.items()}


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def erode(mask):
    """One iteration of binary erosion with the 4-neighbour cross; pixels outside the image are
    False."""
    p = jnp.pad(mask, 1, constant_values=False)
    return p[1:-1, 1:-1] & p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:]


def load_labels() -> tuple[np.ndarray, dict]:
    labels = np.load(OUT / "labels" / "rebuilt" / "seed-01.npy")[..., 0]
    rounded = np.round(labels)
    original = np.load(OUT / "labels" / "original" / "seed-01.npy")[..., 0]
    info = {
        "labels_identical_to_original": bool(np.array_equal(labels, original)),
        "max_abs_deviation_from_integer": float(np.max(np.abs(labels - rounded))),
    }
    return rounded.astype(np.int64), info


def build_masks(labels: np.ndarray) -> tuple[dict, dict]:
    """Per label: the raw mask and its eroded mask (jnp bool), and the pixel counts before and
    after."""
    lab = jnp.asarray(labels)
    masks, counts = {}, {}
    for name, value in cfg.LABELS.items():
        raw = lab == value
        eroded = raw
        for _ in range(cfg.MASK_ERODE_ITERATIONS):
            eroded = erode(eroded)
        masks[name] = eroded
        counts[name] = {
            "label": value,
            "raw_pixels": int(jnp.sum(raw)),
            "eroded_pixels": int(jnp.sum(eroded)),
        }
    counts["background"] = {"label": 0, "raw_pixels": int(jnp.sum(lab == 0))}
    return masks, counts


def key_values(image: np.ndarray, masks: dict) -> dict[str, float]:
    """The eight keys of one render: the mean of one RGB channel over one eroded mask."""
    rgb = jnp.asarray(image[..., :3], dtype=jnp.float64)
    values = {}
    for key, (label, channel) in cfg.KEYS.items():
        mask = masks[label]
        values[key] = float(jnp.sum(rgb[..., channel] * mask) / jnp.sum(mask))
    return values


def load_group(directory: Path) -> list[np.ndarray]:
    files = sorted(directory.glob("seed-*.npy"))
    if not files:
        raise RuntimeError(f"no renders in {directory}")
    return [np.load(f) for f in files]


def keys_of_group(directory: Path, masks: dict) -> list[dict[str, float]]:
    return [key_values(img, masks) for img in load_group(directory)]


def luminance(image) -> jnp.ndarray:
    rgb = jnp.asarray(image[..., :3], dtype=jnp.float64)
    weights = jnp.asarray(LUMA_WEIGHTS, dtype=jnp.float64)
    return rgb @ weights


def lag1_correlation(residual_luma, mask) -> float:
    """Pearson correlation of horizontally adjacent residual pairs with both pixels in the mask."""
    pairs = mask[:, :-1] & mask[:, 1:]
    a = residual_luma[:, :-1]
    b = residual_luma[:, 1:]
    count = jnp.sum(pairs)
    mean_a = jnp.sum(jnp.where(pairs, a, 0.0)) / count
    mean_b = jnp.sum(jnp.where(pairs, b, 0.0)) / count
    da = jnp.where(pairs, a - mean_a, 0.0)
    db = jnp.where(pairs, b - mean_b, 0.0)
    return float(jnp.sum(da * db) / jnp.sqrt(jnp.sum(da * da) * jnp.sum(db * db)))


def h4_statistics(images: list[np.ndarray], mask) -> list[float]:
    """One lag-1 value per render: the residual against the variant's ensemble mean, over the white
    mask."""
    stack = jnp.asarray(np.stack(images), dtype=jnp.float64)
    ensemble_mean = jnp.mean(stack, axis=0)
    residual_mean = luminance(np.asarray(ensemble_mean))
    values = []
    for img in images:
        residual = luminance(img) - residual_mean
        values.append(lag1_correlation(residual, mask))
    return values


def summarise(values: list[float]) -> dict:
    arr = np.asarray(values, dtype=np.float64)
    return {"mean": float(arr.mean()), "sd": float(arr.std(ddof=1)), "n": int(arr.size)}


def to_png(path: Path, rgb8: np.ndarray) -> int:
    height, width, _ = rgb8.shape
    raw = b"".join(b"\x00" + rgb8[row].tobytes() for row in range(height))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", width, height, PNG_BIT_DEPTH, PNG_COLOUR_TYPE_RGB, 0, 0, 0)
    blob = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )
    path.write_bytes(blob)
    return len(blob)


def preview(image: np.ndarray, path: Path) -> int:
    """sRGB preview of the linear RGB, top row first, clipped to [0, 1]."""
    linear = np.clip(np.flipud(image[..., :3]).astype(np.float64), 0.0, 1.0)
    encoded = np.where(
        linear <= SRGB_LINEAR_CUTOFF,
        SRGB_LINEAR_SLOPE * linear,
        (1 + SRGB_OFFSET) * np.power(linear, 1 / SRGB_GAMMA) - SRGB_OFFSET,
    )
    rgb8 = np.round(encoded * 255).astype(np.uint8)
    size = to_png(path, rgb8)
    if size > PREVIEW_MAX_BYTES:
        raise RuntimeError(f"{path.name} is {size} bytes, over the 1 MB limit")
    return size


def comparison_block(variant_keys, cycles_keys, label: str) -> dict:
    """compare_ensembles of a variant against Cycles, with the per-key table of Results."""
    comparison = ensemble.compare_ensembles(variant_keys, cycles_keys, cfg.KEYS.keys())
    effects = ensemble.effect_summary(variant_keys, cycles_keys, cfg.KEYS.keys())
    table = {}
    for key in cfg.KEYS:
        e = effects[key]
        table[key] = {
            "cycles_mean": e["mean_b"],
            "variant_mean": e["mean_a"],
            "ratio": e["mean_a"] / e["mean_b"],
            "variant_sd": e["sd_a"],
            "cycles_sd": e["sd_b"],
            "p": comparison.pvalues[key],
            "holm_rejected": comparison.rejected[key],
        }
    return {
        "name": label,
        "min_attainable_p": comparison.min_attainable_p,
        "indistinguishable": comparison.indistinguishable,
        "keys": table,
    }


def scene_check(masks: dict) -> dict:
    """The original file's Cycles render against the rebuilt scene's, per key (means over the check
    seeds)."""
    originals = [
        key_values(np.load(p), masks)
        for p in sorted((OUT / "check" / "original-cycles").glob("seed-*.npy"))
    ]
    rebuilts = [
        key_values(np.load(p), masks)
        for p in sorted((OUT / "check" / "rebuilt-cycles").glob("seed-*.npy"))
    ]
    if not originals or not rebuilts:
        raise RuntimeError("the scene check needs both check renders")
    rows = {}
    for key in cfg.KEYS:
        o = np.mean([row[key] for row in originals])
        r = np.mean([row[key] for row in rebuilts])
        rows[key] = {
            "original_mean": float(o),
            "rebuilt_mean": float(r),
            "ratio_original_over_rebuilt": float(o / r),
        }
    return {
        "original_seeds": len(originals),
        "rebuilt_seeds": len(rebuilts),
        "keys": rows,
    }


def filter_check(masks: dict, cycles_keys: list[dict]) -> dict:
    """Deviation 5 (Results): the reference renders used GAUSSIAN, the Method's default is
    BLACKMAN_HARRIS. Seeds 1-4 rendered with BLACKMAN_HARRIS are compared with the same seeds of
    the reference. The paired difference is set against the standard error of the 16-seed Cycles
    mean."""
    bh = [
        key_values(np.load(p), masks)
        for p in sorted((OUT / "filter" / "blackman-harris").glob("seed-*.npy"))
    ]
    seeds = len(bh)
    if seeds == 0:
        raise RuntimeError("the filter check needs the Blackman-Harris renders")
    rows = {}
    for key in cfg.KEYS:
        gauss = np.array([row[key] for row in cycles_keys[:seeds]])
        blackman = np.array([row[key] for row in bh])
        ensemble_sd = np.std([row[key] for row in cycles_keys], ddof=1)
        standard_error = ensemble_sd / np.sqrt(len(cycles_keys))
        diff = blackman - gauss
        rows[key] = {
            "gaussian_mean_seeds": float(gauss.mean()),
            "blackman_harris_mean_seeds": float(blackman.mean()),
            "ratio_blackman_over_gaussian": float(blackman.mean() / gauss.mean()),
            "mean_paired_difference": float(diff.mean()),
            "difference_over_cycles_standard_error": float(diff.mean() / standard_error),
        }
    return {"seeds": seeds, "filter_type": "BLACKMAN_HARRIS", "reference": "GAUSSIAN", "keys": rows}


def mask_faces(scene: dict, material: str) -> list[dict]:
    """The planes of the faces of one material, from scene.json: the axis all corners share."""
    planes = []
    axes = "xyz"
    for obj in scene["objects"]:
        for face in obj["faces"]:
            if face.get("material") != material:
                continue
            corners = np.array([obj["vertices"][i] for i in face["vertices"]], dtype=np.float64)
            spread = corners.max(axis=0) - corners.min(axis=0)
            axis = int(np.argmin(spread))
            planes.append(
                {"object": obj["name"], "axis": axes[axis], "value": float(corners[0, axis])}
            )
    return planes


def main() -> None:
    zip_path = Path(sys.argv[sys.argv.index("--") + 1]) if "--" in sys.argv else None
    scene = json.loads((HERE / "scene.json").read_text(encoding="utf-8"))
    labels, label_info = load_labels()
    masks, mask_counts = build_masks(labels)

    cycles_keys = keys_of_group(OUT / "cycles", masks)
    cycles_images = [np.load(p) for p in sorted((OUT / "cycles").glob("seed-*.npy"))]

    groups = {}
    for variant in cfg.VARIANTS:
        for passes in (cfg.PASSES_MAIN, cfg.PASSES_H4):
            name = f"{variant}-p{passes}"
            directory = OUT / "painterly" / name
            if directory.is_dir() and any(directory.glob("seed-*.npy")):
                groups[name] = {
                    "keys": keys_of_group(directory, masks),
                    "images": load_group(directory),
                }

    results = {
        "experiment": "015-2026-11-04-cycles-bounce",
        "source": scene["source"],
        "scene": {
            "unit_scale_length": scene["unit_scale_length"],
            "camera": scene["camera"],
            "objects": [o["name"] for o in scene["objects"]],
            "emitter_material": scene["materials"]["Emitter"],
        },
        "masks": {
            "labels": mask_counts,
            **label_info,
            "erode_iterations": cfg.MASK_ERODE_ITERATIONS,
        },
        "keys": list(cfg.KEYS),
        "cycles": {"n": len(cycles_keys), "samples": cfg.CYCLES_SAMPLES, "keys": cycles_keys},
        "scene_check": scene_check(masks),
        "filter_check": filter_check(masks, cycles_keys),
        "variants": {name: {"n": len(g["keys"]), "keys": g["keys"]} for name, g in groups.items()},
    }

    # H1-H3: compare_ensembles per variant at 256 passes, against Cycles. V2 is exploratory (no
    # claim, no test) and is reported descriptively below.
    main_comparisons = {}
    for variant in ("V0", "V1", "V3"):
        name = f"{variant}-p{cfg.PASSES_MAIN}"
        if name in groups:
            main_comparisons[variant] = comparison_block(groups[name]["keys"], cycles_keys, name)
    results["comparisons"] = main_comparisons
    h1 = not main_comparisons["V0"]["indistinguishable"]
    h2 = main_comparisons["V1"]["indistinguishable"]
    h3 = main_comparisons["V3"]["indistinguishable"]
    results["H1"] = {
        "rule": "V0 differs from Cycles on at least one Holm-rejected key",
        "rejected_keys": [
            k for k, v in main_comparisons["V0"]["keys"].items() if v["holm_rejected"]
        ],
        "supported": h1,
    }
    results["H2"] = {
        "rule": "no key of V1 is Holm-rejected against Cycles",
        "rejected_keys": [
            k for k, v in main_comparisons["V1"]["keys"].items() if v["holm_rejected"]
        ],
        "supported": h2,
    }
    results["H3"] = {
        "rule": "no key of V3 is Holm-rejected against Cycles",
        "rejected_keys": [
            k for k, v in main_comparisons["V3"]["keys"].items() if v["holm_rejected"]
        ],
        "supported": h3,
    }

    # H4: lag-1 of the residual over the white mask, 64 passes, one-sided permutation test V3 > V1.
    white = masks[cfg.H4_LABEL]
    h4_v1 = h4_statistics(groups[f"V1-p{cfg.PASSES_H4}"]["images"], white)
    h4_v3 = h4_statistics(groups[f"V3-p{cfg.PASSES_H4}"]["images"], white)
    h4_p = ensemble.permutation_pvalue(h4_v3, h4_v1, "greater")
    h4_min = ensemble.min_attainable_pvalue(len(h4_v3), len(h4_v1), "greater")
    if h4_min > ensemble.DEFAULT_ALPHA:
        raise RuntimeError(f"H4 power guard: min attainable p {h4_min:.3g} exceeds alpha")
    h4_supported = h4_p <= ensemble.DEFAULT_ALPHA
    results["H4"] = {
        "rule": "one-sided permutation p (V3 > V1) of the lag-1 residual statistic <= alpha",
        "alpha": ensemble.DEFAULT_ALPHA,
        "mask": cfg.H4_LABEL,
        "mask_planes": mask_faces(scene, cfg.H4_LABEL),
        "v1": h4_v1,
        "v3": h4_v3,
        "v1_summary": summarise(h4_v1),
        "v3_summary": summarise(h4_v3),
        "difference_of_means": float(np.mean(h4_v3) - np.mean(h4_v1)),
        "p": h4_p,
        "min_attainable_p": h4_min,
        "supported": h4_supported,
    }

    # Exploratory (no claim, not tested): the 64-pass lag-1 of V0 and V2, and V2's 256-pass
    # per-surface means and ratios (descriptive: effect_summary, no p-value, no Holm decision).
    exploratory = {"lag1_64": {}}
    for variant in ("V0", "V1", "V2", "V3"):
        name = f"{variant}-p{cfg.PASSES_H4}"
        exploratory["lag1_64"][variant] = summarise(h4_statistics(groups[name]["images"], white))
    v2_name = f"V2-p{cfg.PASSES_MAIN}"
    if v2_name in groups:
        effects = ensemble.effect_summary(groups[v2_name]["keys"], cycles_keys, cfg.KEYS.keys())
        exploratory["V2_256_means"] = {
            key: {
                "cycles_mean": effects[key]["mean_b"],
                "variant_mean": effects[key]["mean_a"],
                "ratio": effects[key]["mean_a"] / effects[key]["mean_b"],
            }
            for key in cfg.KEYS
        }
    results["exploratory"] = exploratory

    # Previews: seed 1 of Cycles and of each variant at 256 passes.
    previews = []
    previews.append(("preview-cycles-seed01.png", cycles_images[0]))
    for variant in cfg.PREVIEW_VARIANTS:
        name = f"{variant}-p{cfg.PASSES_MAIN}"
        first = sorted((OUT / "painterly" / name).glob("seed-01.npy"))
        if first:
            previews.append((f"preview-{name}-seed01.png", np.load(first[0])))
    results["previews"] = {}
    for filename, image in previews:
        results["previews"][filename] = preview(image, HERE / filename)

    if zip_path is not None:
        results["extension_zip_sha256"] = sha256_of(zip_path)
    results["alpha"] = ensemble.DEFAULT_ALPHA
    results["holm_threshold_first"] = ensemble.DEFAULT_ALPHA / len(cfg.KEYS)
    results["knobs"] = {
        "resolution": cfg.RESOLUTION,
        "cycles_samples": cfg.CYCLES_SAMPLES,
        "cycles_filter_width": cfg.CYCLES_FILTER_WIDTH,
        "cycles_filter_type": cfg.CYCLES_FILTER_TYPE,
        "cycles_max_bounces": cfg.CYCLES_MAX_BOUNCES,
        "cycles_clamp": cfg.CYCLES_CLAMP,
        "mask_samples": cfg.MASK_SAMPLES,
        "mask_filter_width": cfg.MASK_FILTER_WIDTH,
        "mask_max_bounces": cfg.MASK_MAX_BOUNCES,
        "painterly_chain": cfg.PAINTERLY_CHAIN,
        "painterly_max_depth": cfg.PAINTERLY_MAX_DEPTH,
        "painterly_units": cfg.PAINTERLY_UNITS,
        "painterly_spiral_frame": cfg.PAINTERLY_SPIRAL_FRAME,
        "painterly_threads": cfg.PAINTERLY_THREADS,
        "passes_main": cfg.PASSES_MAIN,
        "passes_h4": cfg.PASSES_H4,
        "variants": cfg.VARIANTS,
    }

    (HERE / "results.json").write_text(json.dumps(results, indent=1) + "\n", encoding="utf-8")
    print_summary(results)


def print_summary(results: dict) -> None:
    print("masks:", {k: v for k, v in results["masks"]["labels"].items()})
    print("labels identical to original:", results["masks"]["labels_identical_to_original"])
    print("scene check:")
    for key, row in results["scene_check"]["keys"].items():
        print(
            f"  {key}: original {row['original_mean']:.6g} rebuilt {row['rebuilt_mean']:.6g} "
            f"ratio {row['ratio_original_over_rebuilt']:.6g}"
        )
    for variant, block in results["comparisons"].items():
        print(f"{variant}-p256 min attainable p {block['min_attainable_p']:.3g}")
        for key, row in block["keys"].items():
            print(
                f"  {key}: cycles {row['cycles_mean']:.6g} variant {row['variant_mean']:.6g} "
                f"ratio {row['ratio']:.4f} p {row['p']:.3g} holm {row['holm_rejected']}"
            )
    for h in ("H1", "H2", "H3"):
        print(h, results[h]["supported"], results[h]["rejected_keys"])
    print(
        "filter check:",
        {
            k: round(v["ratio_blackman_over_gaussian"], 5)
            for k, v in results["filter_check"]["keys"].items()
        },
    )
    print(
        "filter check (diff / SE):",
        {
            k: round(v["difference_over_cycles_standard_error"], 3)
            for k, v in results["filter_check"]["keys"].items()
        },
    )
    print("H4 mask planes:", results["H4"]["mask_planes"])
    print(
        "H4",
        results["H4"]["supported"],
        "p",
        results["H4"]["p"],
        "v1",
        results["H4"]["v1_summary"],
        "v3",
        results["H4"]["v3_summary"],
    )
    print("exploratory lag1_64:", results["exploratory"]["lag1_64"])


main()
