# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Window means, Painterly/Cycles ratios and the decisions of experiment 020 (run.sh step 5).

    PYTHONPATH=<checkout>/analysis <checkout>/.venv/bin/python -P -s measure.py <out_dir>
    <results_json>

Reads out/cycles, out/painterly and out/trace.json, and writes results.json (committed) with, per
scene:
the window mean of each seed and engine (RGB averaged, the plane is grey), the ratio of the seed
means
R = mean(Painterly) / mean(Cycles) for each bounce, its per-seed range, and the decisions of the
hypotheses in README.md.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import exp_config as cfg  # noqa: E402

RATIO_LOW, RATIO_HIGH = 20.0, 30.0  # H1: (0.5 / 0.1)^2 = 25 with a 20 % margin each way
RATIO_FLOOR = 10.0  # H2
GHOST_OFF_MATCH = (0.8, 1.25)  # H6, H7: ghost lights off, cycles bounce, against Cycles
FALLOFF_NONZERO_MAX = 0.2  # H3
SPEC_MATCH = (0.8, 1.25)  # H4: measured / SPEC-rule prediction


def window_mask() -> np.ndarray:
    coords = (
        np.arange(cfg.RESOLUTION) + 0.5
    ) / cfg.RESOLUTION * cfg.ORTHO_SCALE - cfg.ORTHO_SCALE / 2
    xs = (coords >= cfg.WINDOW_X[0]) & (coords <= cfg.WINDOW_X[1])
    ys = (coords >= cfg.WINDOW_Y[0]) & (coords <= cfg.WINDOW_Y[1])
    return np.outer(ys, xs)  # rows: Blender's bottom-row-first y; columns: x


def window_mean(path: Path, mask: np.ndarray) -> float:
    pixels = np.load(path)[..., :3]
    return float(pixels[mask].mean())


def main() -> None:
    out_dir, results_path = Path(sys.argv[1]), Path(sys.argv[2])
    mask = window_mask()
    trace = json.loads((out_dir / "trace.json").read_text(encoding="utf-8"))
    scenes: dict[str, dict] = {}
    for name in cfg.scene_names():
        kind, radius, height = cfg.scene_spec(name)
        cycles = [window_mean(out_dir / "cycles" / f"{name}-seed-{k}.npy", mask) for k in cfg.SEEDS]
        cycles_mean = float(np.mean(cycles))
        entry = {
            "kind": kind,
            "radius": radius,
            "height": height,
            "cycles_window_mean_per_seed": cycles,
            "cycles_window_mean": cycles_mean,
            "painterly": {},
        }
        for bounce in cfg.PAINTERLY_BOUNCES:
            values = [
                window_mean(out_dir / "painterly" / name / f"{bounce}-ghost-on-seed-{k}.npy", mask)
                for k in cfg.SEEDS
            ]
            mean = float(np.mean(values))
            per_seed_ratios = [v / cycles_mean for v in values]
            entry["painterly"][bounce] = {
                "window_mean_per_seed": values,
                "window_mean": mean,
                "ratio": mean / cycles_mean if cycles_mean > 0 else None,
                "ratio_per_seed_min": min(per_seed_ratios),
                "ratio_per_seed_max": max(per_seed_ratios),
                "predicted_window_mean": trace[name][bounce]["predicted_window_mean"],
                "measured_over_predicted": (
                    mean / trace[name][bounce]["predicted_window_mean"]
                    if trace[name][bounce]["predicted_window_mean"] > 0
                    else None
                ),
            }
        entry["painterly_ghost_off"] = {}
        for bounce in cfg.PAINTERLY_BOUNCES:
            values = [
                window_mean(out_dir / "painterly" / name / f"{bounce}-ghost-off-seed-{k}.npy", mask)
                for k in cfg.SEEDS
            ]
            mean = float(np.mean(values))
            entry["painterly_ghost_off"][bounce] = {
                "window_mean_per_seed": values,
                "window_mean": mean,
                "ratio": mean / cycles_mean if cycles_mean > 0 else None,
            }
        if kind == "spot":
            entry["spot_trace"] = {
                "smallpaint": trace[name]["smallpaint"],
                "cycles": trace[name]["cycles"],
                "variants_smallpaint": trace[name].get("variants_smallpaint", {}),
            }
        scenes[name] = entry

    # H1: ratio of ratios between radius 0.1 and 0.5 at each height, per bounce.
    h1 = {}
    for bounce in cfg.PAINTERLY_BOUNCES:
        h1[bounce] = {}
        for h in cfg.DISTANCES:
            r_small = scenes[f"p_r0.1_h{h:g}"]["painterly"][bounce]["ratio"]
            r_large = scenes[f"p_r0.5_h{h:g}"]["painterly"][bounce]["ratio"]
            value = r_small / r_large if r_large else None
            h1[bounce][f"h{h:g}"] = {
                "ratio_of_ratios": value,
                "inside_interval": value is not None and RATIO_LOW <= value <= RATIO_HIGH,
            }
    h1_cells = [c["inside_interval"] for b in h1.values() for c in b.values()]
    h1_verdict = "supported" if all(h1_cells) else ("refuted" if not any(h1_cells) else "undecided")

    # H2: every point cell with radius 0.1 has a ratio above RATIO_FLOOR.
    h2_cells = {
        f"{bounce}/h{h:g}": scenes[f"p_r0.1_h{h:g}"]["painterly"][bounce]["ratio"] > RATIO_FLOOR
        for bounce in cfg.PAINTERLY_BOUNCES
        for h in cfg.DISTANCES
    }
    h2_verdict = (
        "supported"
        if all(h2_cells.values())
        else ("refuted" if not any(h2_cells.values()) else "undecided")
    )

    # H3: the fraction of hits with non-zero falloff is below FALLOFF_NONZERO_MAX at h=1 and h=2,
    # and the
    # receiver-direction counterfactual mean is above the SPEC-rule mean there.
    h3 = {}
    for h in (1.0, 2.0):
        spot = trace[f"s_h{h:g}"]["smallpaint"]
        h3[f"h{h:g}"] = {
            "fraction_of_hits_with_nonzero_falloff": spot["fraction_of_hits_with_nonzero_falloff"],
            "predicted_spec_rule": spot["predicted_window_mean"],
            "predicted_receiver_direction": spot[
                "predicted_window_mean_falloff_at_receiver_direction"
            ],
            "cell_supported": spot["fraction_of_hits_with_nonzero_falloff"] < FALLOFF_NONZERO_MAX
            and spot["predicted_window_mean_falloff_at_receiver_direction"]
            > spot["predicted_window_mean"],
        }
    h3_verdict = "supported" if all(c["cell_supported"] for c in h3.values()) else "refuted"

    # H4: measured Painterly (smallpaint bounce) matches the SPEC-rule prediction, not the
    # receiver-direction one.
    h4 = {}
    for h in cfg.DISTANCES:
        name = f"s_h{h:g}"
        measured = scenes[name]["painterly"]["smallpaint"]["window_mean"]
        spec_pred = trace[name]["smallpaint"]["predicted_window_mean"]
        cf_pred = trace[name]["smallpaint"]["predicted_window_mean_falloff_at_receiver_direction"]
        h4[f"h{h:g}"] = {
            "measured": measured,
            "measured_over_spec_rule": measured / spec_pred if spec_pred else None,
            "measured_over_receiver_direction": measured / cf_pred if cf_pred else None,
            "matches_spec_rule": spec_pred > 0
            and SPEC_MATCH[0] <= measured / spec_pred <= SPEC_MATCH[1],
        }
    h4_verdict = "supported" if all(c["matches_spec_rule"] for c in h4.values()) else "refuted"

    # H4b (the decisive check of the falloff, bounce = cycles): the same rule with the cycles
    # bounce's prediction.
    # Its directions are uniform on the sphere and frame-invariant in law, so it isolates the ghost
    # and falloff model.
    h4b = {}
    for h in cfg.DISTANCES:
        name = f"s_h{h:g}"
        measured = scenes[name]["painterly"]["cycles"]["window_mean"]
        spec_pred = trace[name]["cycles"]["predicted_window_mean"]
        cf_pred = trace[name]["cycles"]["predicted_window_mean_falloff_at_receiver_direction"]
        h4b[f"h{h:g}"] = {
            "measured": measured,
            "measured_over_spec_rule": measured / spec_pred if spec_pred else None,
            "measured_over_receiver_direction": measured / cf_pred if cf_pred else None,
            "matches_spec_rule": spec_pred > 0
            and SPEC_MATCH[0] <= measured / spec_pred <= SPEC_MATCH[1],
        }
    h4b_verdict = "supported" if all(c["matches_spec_rule"] for c in h4b.values()) else "refuted"

    # H5: a radius-0 point light gives Painterly exactly 0 (the light is skipped, SPEC §6).
    h5 = {f"h{h:g}": scenes[f"p_r0_h{h:g}"]["painterly"] for h in cfg.DISTANCES}
    h5_verdict = (
        "supported"
        if all(v["window_mean"] == 0.0 for d in h5.values() for v in d.values())
        else "refuted"
    )

    zero_model = trace.get("zero_pixels", {})
    # H6: with ghost lights off (the exact quadratic), the cycles bounce matches Cycles on the
    # radius-0.1 point lights.
    h6 = {
        f"h{h:g}": scenes[f"p_r0.1_h{h:g}"]["painterly_ghost_off"]["cycles"]["ratio"]
        for h in cfg.DISTANCES
    }
    h6_verdict = (
        "supported"
        if all(GHOST_OFF_MATCH[0] <= r <= GHOST_OFF_MATCH[1] for r in h6.values())
        else "refuted"
    )
    # H7: the same for the spot lights.
    h7 = {
        f"h{h:g}": scenes[f"s_h{h:g}"]["painterly_ghost_off"]["cycles"]["ratio"]
        for h in cfg.DISTANCES
    }
    h7_verdict = (
        "supported"
        if all(GHOST_OFF_MATCH[0] <= r <= GHOST_OFF_MATCH[1] for r in h7.values())
        else "refuted"
    )

    unit_check = trace.get("unit_direction_check", {})
    result = {
        "experiment": cfg.EXPERIMENT,
        "zero_pixels": {
            name: {
                "measured_fraction_smallpaint": float(
                    np.mean(
                        [
                            (
                                np.load(
                                    out_dir
                                    / "painterly"
                                    / name
                                    / f"smallpaint-ghost-on-seed-{k}.npy"
                                )[..., :3][mask]
                                == 0
                            )
                            .all(axis=-1)
                            .mean()
                            for k in cfg.SEEDS
                        ]
                    )
                ),
                "model_fraction": zero_model.get(name, {}).get("model_zero_pixel_fraction"),
            }
            for name in (f"s_h{h:g}" for h in cfg.DISTANCES)
        },
        "resolution": cfg.RESOLUTION,
        "window_x": cfg.WINDOW_X,
        "window_y": cfg.WINDOW_Y,
        "window_pixels": int(mask.sum()),
        "seeds": list(cfg.SEEDS),
        "power_W": cfg.POWER,
        "scenes": scenes,
        "decisions": {
            "H1_ratio_of_ratios_0.1_over_0.5": {"verdict": h1_verdict, "cells": h1},
            "H2_point_ratio_above_10_at_r0.1": {"verdict": h2_verdict, "cells": h2_cells},
            "H3_spot_hits_mostly_zero_falloff": {"verdict": h3_verdict, "cells": h3},
            "H4_code_follows_spec_rule": {"verdict": h4_verdict, "cells": h4},
            "H4b_code_follows_spec_rule_cycles_bounce": {"verdict": h4b_verdict, "cells": h4b},
            "H5_radius_zero_point_is_zero": {
                "verdict": h5_verdict,
                "cells": {k: {b: v[b]["window_mean"] for b in v} for k, v in h5.items()},
            },
            "H6_ghost_off_point_cycles_bounce_matches_cycles": {"verdict": h6_verdict, "cells": h6},
            "H7_ghost_off_spot_cycles_bounce_matches_cycles": {"verdict": h7_verdict, "cells": h7},
        },
        "unit_direction_check": unit_check,
    }
    results_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    for name, e in scenes.items():
        p = e["painterly"]
        print(
            f"{name}: cycles={e['cycles_window_mean']:.4f} "
            f"smallpaint R={p['smallpaint']['ratio']:.3f} cycles R={p['cycles']['ratio']:.3f}"
        )
    print({k: v["verdict"] for k, v in result["decisions"].items()})


main()
