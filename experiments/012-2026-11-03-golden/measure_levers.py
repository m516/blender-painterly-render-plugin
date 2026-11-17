# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Measure Cycles' own float32 spread on the golden scene; write lever_set.json (experiment 012).

It renders no Painterly image. It renders Cycles' one-sample golden scene once for the reference
and once for each registered variant (the 10 levers, 5 non-levers, the filter control and the 4
stand-ins: 21 renders in all), maps each to Painterly's output space with the rule module's
``scene_linear``, and writes the statistics that fix X-golden's band: ``rule.band`` is the largest
per-pixel spread over the lever set.

Run with Blender's own executable, from the repository root::

    $BLENDER -b --factory-startup --log "*" --log-level info --python-exit-code 1 \\
      --python experiments/012-2026-11-03-golden/measure_levers.py -- \\
      --out experiments/012-2026-11-03-golden/lever_set.json

Since experiment 016 every render uses Cycles' SSE4.2 kernel and checks it from Cycles' log
(``render_golden.render_cycles_sse42``), hence the log arguments. The committed ``lever_set.json``
was measured before that change, with the AVX2 kernel Blender picks by default; re-run with the
SSE4.2 kernel (Blender 5.2.2, run on 2026-11-16) writes a file byte-identical to this one.

The output is byte-identical on every run: the renders are deterministic (fixed seeds, one sample),
the statistics are exact float64 reductions of float32 values, and the JSON is written with fixed
key order and Python's shortest float repr.

The scene and the renderer are loaded by path from the repository (``tests/blender_it``), so the
experiment adds no definition of its own.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import sys
from pathlib import Path
from types import ModuleType

import numpy as np

# The repository root: experiments/012-2026-11-03-golden/measure_levers.py has it two levels up.
REPO_ROOT = Path(__file__).resolve().parents[2]
GOLDEN_DIR = REPO_ROOT / "tests" / "blender_it"
# Scratch renders (EXR files) for this run, under the git-ignored .cache/.
SCRATCH_DIR = REPO_ROOT / ".cache" / "golden-measure"

# The card's names for the variants, in its order (step 4 of docs/tasks/M6b/B9-golden-harness.md).
DESCRIPTIONS: dict[str, str] = {
    "L1": "baked",
    "L2": "seed 1",
    "L3": "seed 2",
    "L4": "seed 3",
    "L5": "vertex x +1 ulp",
    "L6": "vertex x -1 ulp",
    "L7": "camera x +1 ulp",
    "L8": "camera x -1 ulp",
    "L9": "camera y +1 ulp",
    "L10": "camera y -1 ulp",
    "N1": "camera x +filter_width/2",
    "N2": "camera x -filter_width/2",
    "N3": "camera y +filter_width/2",
    "N4": "camera y -filter_width/2",
    "N5": "filter type BOX",
    "F1": "filter type GAUSSIAN",
    "C1": "constant 0.5 grey",
    "C2": "TexCoord UV",
    "C3": "TexCoord Object",
    "C4": "camera x +1 px",
}


def load_by_path(name: str, path: Path) -> ModuleType:
    """Import a file by path, without its package (run inside Blender, so ``bpy`` is available)."""
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


golden = load_by_path("golden_scenes", GOLDEN_DIR / "golden_scenes.py")
render = load_by_path("render_golden", GOLDEN_DIR / "render_golden.py")
rule = load_by_path("golden_rule", GOLDEN_DIR / "golden_rule.py")

# The colour values compared per lever: SIZE x SIZE pixels, three colour channels (alpha is checked
# separately by the rule).
COLOUR_CHANNELS = 3


def cycles_render(variant: dict[str, object], label: str) -> tuple[np.ndarray, object]:
    """Render the golden scene with ``variant`` in Cycles.

    Returns:
        The Render Result as (H, W, 4) float32 bottom row first, and the built scene.
    """
    scene = golden.build(**variant)
    SCRATCH_DIR.mkdir(parents=True, exist_ok=True)
    scene.render.filepath = str(SCRATCH_DIR / f"{label}-still")
    pixels = render.render_cycles_sse42(SCRATCH_DIR, label, scene, golden.SIZE)
    return pixels, scene


def compare(mapped: np.ndarray, reference: np.ndarray) -> dict[str, object]:
    """Changed-value count and largest difference of ``mapped`` against ``reference``, over RGB."""
    colour = mapped[..., :COLOUR_CHANNELS]
    ref = reference[..., :COLOUR_CHANNELS]
    difference = np.abs(colour.astype(np.float64) - ref.astype(np.float64))
    return {
        "changed": int(np.count_nonzero(colour != ref)),
        "max_abs_difference": float(difference.max()),
        "values_compared": int(colour.size),
    }


def main(argv: list[str]) -> int:
    """Measure, and write and print lever_set.json at ``--out``."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", required=True, type=Path, help="where to write lever_set.json")
    args = parser.parse_args(argv)

    # Reference: the scene with no variant, which every lever is compared with.
    raw_ref, ref_scene = cycles_render({}, "reference")
    ref = rule.scene_linear(raw_ref)
    ref_rgb = ref[..., :COLOUR_CHANNELS]
    cycles = ref_scene.cycles
    hard_min = float(type(cycles).bl_rna.properties["filter_width"].hard_min)

    result: dict[str, object] = {}
    result["scene"] = {
        "size_px": golden.SIZE,
        "passes": golden.PASSES,
        "exposure": golden.EXPOSURE,
        "samples": cycles.samples,
        "pixel_filter_type": cycles.pixel_filter_type,
        "filter_width_set": golden.FILTER_WIDTH,
        "filter_width_stored": float(cycles.filter_width),
        "view_transform": ref_scene.view_settings.view_transform,
        "ortho_scale": golden.ORTHO_SCALE,
        "world_units_per_pixel": golden.WORLD_UNITS_PER_PIXEL,
    }
    # The stored width is the property's hard minimum, which the golden test checks as well.
    if float(cycles.filter_width) != hard_min:
        raise SystemExit("the stored filter width is not the property's hard minimum")

    row0 = ref_rgb[0, :, 0]
    result["reference_render"] = {
        "min": float(ref_rgb.min()),
        "max": float(ref_rgb.max()),
        "mean_per_channel": [float(m) for m in ref_rgb.astype(np.float64).mean(axis=(0, 1))],
        "distinct_values_per_channel": [
            int(np.unique(ref_rgb[..., c]).size) for c in range(COLOUR_CHANNELS)
        ],
        "zeros": int(np.count_nonzero(ref_rgb == 0)),
        "nans": int(np.count_nonzero(~np.isfinite(ref_rgb))),
        "alpha_values": sorted({float(a) for a in ref[..., 3].ravel()}),
        "row0_r_first_four": [float(v) for v in row0[:4]],
    }

    def render_group(group: dict[str, dict[str, object]], prefix: str) -> dict[str, np.ndarray]:
        """Render each variant of ``group`` once; return each render in Painterly's output space."""
        return {
            key: rule.scene_linear(cycles_render(variant, f"{prefix}-{key}")[0])
            for key, variant in group.items()
        }

    def entries(group: dict[str, dict[str, object]], maps: dict[str, np.ndarray]) -> dict:
        """The statistics of each variant's map against the reference, with its name and variant."""
        return {
            key: {"name": DESCRIPTIONS[key], "variant": variant} | compare(maps[key], ref)
            for key, variant in group.items()
        }

    # Every variant is rendered once: its map gives the statistics here and feeds the band below.
    lever_maps = render_group(golden.LEVERS, "lever")
    not_lever_maps = render_group(golden.NOT_LEVERS, "not")
    filter_maps = render_group(golden.FILTER_CONTROL, "filter")
    stand_in_maps = render_group(golden.STAND_INS, "stand")
    result["levers"] = entries(golden.LEVERS, lever_maps)
    result["not_levers"] = entries(golden.NOT_LEVERS, not_lever_maps)
    result["filter_control"] = entries(golden.FILTER_CONTROL, filter_maps)

    # The band: the largest per-pixel spread (max minus min over the levers) of the mapped values.
    # The spread is taken in float64, where the difference of two float32 values is exact.
    lever_stack = np.stack([lever_maps[key][..., :COLOUR_CHANNELS] for key in golden.LEVERS])
    spread = lever_stack.max(axis=0).astype(np.float64) - lever_stack.min(axis=0).astype(np.float64)
    band = float(spread.max())
    ref_max = float(ref_rgb.max())
    ref_min = float(ref_rgb.min())
    spacing_max = float(np.spacing(np.float32(ref_max)))
    spacing_min = float(np.spacing(np.float32(ref_min)))
    mantissa, _ = math.frexp(band)
    result["rule"] = {
        "band": band,
        "values_with_spread": int(np.count_nonzero(spread > 0)),
        "band_over_max": band / ref_max,
        "float32_spacing_at_max": spacing_max,
        "band_in_float32_ulps_at_max": band / spacing_max,
        "float32_spacing_at_min": spacing_min,
        "band_in_float32_ulps_at_min": band / spacing_min,
        "band_is_a_power_of_two": mantissa == 0.5,
    }

    stand_ins: dict[str, object] = {}
    for key, variant in golden.STAND_INS.items():
        stats = compare(stand_in_maps[key], ref)
        stand_ins[key] = (
            {"name": DESCRIPTIONS[key], "variant": variant}
            | stats
            | {
                "band_units": stats["max_abs_difference"] / band,  # type: ignore[operator]
            }
        )
    result["stand_ins"] = stand_ins

    # The pixel centre. The Cycles value of Generated is the coordinate itself: R is x, G is y and
    # B is the constant z, so R minus the centre of its column, times the pixel count, is the
    # sample's offset in pixels, and the same for G on the rows. Averaged over the image.
    size = golden.SIZE
    centres = (np.arange(size, dtype=np.float64) + 0.5) / size
    raw64 = raw_ref.astype(np.float64)
    offset_x = float(((raw64[..., 0] - centres[None, :]) * size).mean())
    offset_y = float(((raw64[..., 1] - centres[:, None]) * size).mean())
    exact = np.ones(raw_ref.shape, dtype=np.float32)
    exact[..., 0] = np.broadcast_to(centres[None, :], (size, size)).astype(np.float32)
    exact[..., 1] = np.broadcast_to(centres[:, None], (size, size)).astype(np.float32)
    exact[..., 2] = np.float32(0.5)
    exact_diff = rule.max_abs_difference(rule.scene_linear(exact), raw_ref)
    result["pixel_centre"] = {
        "sample_offset_x_px": offset_x,
        "sample_offset_y_px": offset_y,
        "exact_ramp_max_abs_difference": exact_diff,
        "exact_ramp_band_units": exact_diff / band,
    }

    text = json.dumps(result, indent=2) + "\n"
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8")
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    # `--python file -- a b`: everything after the "--" is in sys.argv.
    arguments = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    sys.exit(main(arguments))
