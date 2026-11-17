# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""EXP-018: measure the golden band (experiment 012's lever set) on references in one sample mode.

Run inside Blender, from the repository root::

    $BLENDER -b --factory-startup --log "*" --log-level info --python-exit-code 1 \\
      --python experiments/018-2026-11-16-centred-references/measure_centred_levers.py -- \\
      --mode centred --out <file.json>

``--mode default`` renders with Cycles' default sample position and must reproduce experiment 012's
``lever_set.json`` ``rule.band`` (2^-30) and its per-lever counts: the validation of this script.
``--mode centred`` renders every variant, the reference included, with ``C_centre``'s sample
(``use_pixel_jitter``, ``override_pixel_jitter_sample = (-0.5, -0.5)``).

The statistics are those of ``experiments/012-2026-11-03-golden/measure_levers.py``: each variant's
mapped render (``golden_rule.scene_linear``) is compared with the reference's, and the band is the
largest per-pixel spread (max minus min) over the ten levers L1-L10, in float64.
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

REPO_ROOT = Path(__file__).resolve().parents[2]
GOLDEN_DIR = REPO_ROOT / "tests" / "blender_it"
SCRATCH_DIR = REPO_ROOT / ".cache" / "centred-levers"
COLOUR_CHANNELS = 3
CENTRE_JITTER = (-0.5, -0.5)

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
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


golden = load_by_path("golden_scenes", GOLDEN_DIR / "golden_scenes.py")
render = load_by_path("render_golden", GOLDEN_DIR / "render_golden.py")
rule = load_by_path("golden_rule", GOLDEN_DIR / "golden_rule.py")


def cycles_render(variant: dict[str, object], label: str, centred: bool) -> np.ndarray:
    """Render the golden scene with ``variant`` in Cycles (SSE4.2, log-checked).

    Returns the raw Render Result.
    """
    scene = golden.build(**variant)
    if centred:
        scene.cycles.use_pixel_jitter = True
        scene["override_pixel_jitter_sample"] = CENTRE_JITTER
    SCRATCH_DIR.mkdir(parents=True, exist_ok=True)
    scene.render.filepath = str(SCRATCH_DIR / f"{label}-still")
    return render.render_cycles_sse42(SCRATCH_DIR, label, scene, golden.SIZE)


def compare(mapped: np.ndarray, reference: np.ndarray) -> dict[str, object]:
    colour = mapped[..., :COLOUR_CHANNELS]
    ref = reference[..., :COLOUR_CHANNELS]
    difference = np.abs(colour.astype(np.float64) - ref.astype(np.float64))
    return {
        "changed": int(np.count_nonzero(colour != ref)),
        "max_abs_difference": float(difference.max()),
        "values_compared": int(colour.size),
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", required=True, choices=["default", "centred"])
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    centred = args.mode == "centred"
    tag = args.mode

    ref = rule.scene_linear(cycles_render({}, f"{tag}-reference", centred))

    def maps(group: dict[str, dict[str, object]], prefix: str) -> dict[str, np.ndarray]:
        return {
            key: rule.scene_linear(cycles_render(variant, f"{tag}-{prefix}-{key}", centred))
            for key, variant in group.items()
        }

    def entries(
        group: dict[str, dict[str, object]], rendered: dict[str, np.ndarray]
    ) -> dict[str, object]:
        return {
            key: {"name": DESCRIPTIONS[key], "variant": variant} | compare(rendered[key], ref)
            for key, variant in group.items()
        }

    lever_maps = maps(golden.LEVERS, "lever")
    not_lever_maps = maps(golden.NOT_LEVERS, "not")
    stand_in_maps = maps(golden.STAND_INS, "stand")
    filter_maps = maps(golden.FILTER_CONTROL, "filter")

    lever_stack = np.stack([lever_maps[key][..., :COLOUR_CHANNELS] for key in golden.LEVERS])
    spread = lever_stack.max(axis=0).astype(np.float64) - lever_stack.min(axis=0).astype(np.float64)
    band = float(spread.max())
    ref_rgb = ref[..., :COLOUR_CHANNELS]
    ref_max = float(ref_rgb.max())
    result: dict[str, object] = {
        "mode": args.mode,
        "centre_jitter": list(CENTRE_JITTER) if centred else None,
        "reference": {
            "max": ref_max,
            "min": float(ref_rgb.min()),
            "distinct_values_per_channel": [
                int(np.unique(ref_rgb[..., c]).size) for c in range(COLOUR_CHANNELS)
            ],
        },
        "levers": entries(golden.LEVERS, lever_maps),
        "not_levers": entries(golden.NOT_LEVERS, not_lever_maps),
        "filter_control": entries(golden.FILTER_CONTROL, filter_maps),
        "rule": {
            "band": band,
            "values_with_spread": int(np.count_nonzero(spread > 0)),
            "band_is_a_power_of_two": math.frexp(band)[0] == 0.5,
            "band_equals_golden_band": band == rule.BAND,
            "band_over_max": band / ref_max,
        },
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

    text = json.dumps(result, indent=2) + "\n"
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8")
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []))
