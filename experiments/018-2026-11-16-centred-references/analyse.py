# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""EXP-018 analysis (host, numpy only): reads out/, writes results.json.

Run from the repository root with the project environment: ``python
experiments/018-2026-11-16-centred-references/analyse.py``.
Compares the renders with the golden rule's own functions (``golden_rule.py``), decides D1-D2 and
the H1-H8 verdicts
as stated in README.md's Hypothesis and Method, and prints a table.
"""

from __future__ import annotations

import filecmp
import importlib.util
import json
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
OUT = HERE / "out"
RGB = 3


def _load(name: str, path: Path):  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


rule = _load("golden_rule", REPO_ROOT / "tests" / "blender_it" / "golden_rule.py")
BAND = rule.BAND


def differing(a: np.ndarray, b: np.ndarray) -> list[int]:
    return [int(v) for v in np.count_nonzero(a[..., :RGB] != b[..., :RGB], axis=(0, 1))]


def gap(a: np.ndarray, b: np.ndarray) -> float:
    """max |a - b| over RGBA in band units; both are in Painterly's output space."""
    diff = np.abs(a.astype(np.float64) - b.astype(np.float64)).max()
    return float(diff / BAND)


def determinism(name_a: str, name_b: str, scenes: list[str]) -> bool:
    return all(
        filecmp.cmp(OUT / name_a / f"{s}.npy", OUT / name_b / f"{s}.npy", shallow=False)
        for s in scenes
    )


def load(sub: str, scene: str) -> np.ndarray:
    return np.load(OUT / sub / f"{scene}.npy")


def main() -> None:
    scenes = json.loads((OUT / "scenes" / "scenes.json").read_text())
    results: dict[str, object] = {"band": BAND, "scenes": {}}
    det: dict[str, bool] = {}
    for variant in ("C-r", "C_centre-r", "P-r"):
        det[variant] = determinism(f"{variant}1", f"{variant}2", scenes)
    results["determinism"] = det

    table: dict[str, dict[str, object]] = {}
    for s in scenes:
        c = rule.scene_linear(load("C-r1", s))
        cc = rule.scene_linear(load("C_centre-r1", s))
        p = load("P-r1", s)
        row = {
            "P_vs_C": {"values": differing(p, c), "band_units": gap(p, c)},
            "P_vs_C_centre": {"values": differing(p, cc), "band_units": gap(p, cc)},
            "C_vs_C_centre": {"values": differing(c, cc), "band_units": gap(c, cc)},
        }
        table[s] = row
    results["scenes"] = table

    # Lever band, default and centred, each run twice (D1 a, H6, and validation of the script).
    levers = {}
    for mode in ("default", "centred"):
        r1 = OUT / f"levers-{mode}-r1.json"
        r2 = OUT / f"levers-{mode}-r2.json"
        same = filecmp.cmp(r1, r2, shallow=False)
        levers[mode] = {"deterministic": same, **json.loads(r1.read_text())}
    results["levers"] = levers
    lc = levers["centred"]
    not_lever_gaps = {
        k: v["max_abs_difference"] / lc["rule"]["band"] for k, v in lc["not_levers"].items()
    }
    stand_in_gaps = {k: v["band_units"] for k, v in lc["stand_ins"].items()}
    d1 = {
        "a_band_equals_2_pow_minus_30": lc["rule"]["band"] == BAND,
        "b_non_levers_and_stand_ins_outside_band": all(x > 1 for x in not_lever_gaps.values())
        and all(x > 1 for x in stand_in_gaps.values()),
        "c_gen_within_band_centred": table["gen"]["P_vs_C_centre"]["band_units"] <= 1,
        "d_determinism": all(det.values()) and levers["centred"]["deterministic"],
    }
    d1["switch"] = all(d1.values())
    results["D1"] = d1
    results["D2_band_per_scene"] = lc["rule"]["band"]

    within = {s: table[s]["P_vs_C_centre"]["band_units"] <= 1 for s in scenes}
    H = {
        "H1": all(sum(table[s]["C_vs_C_centre"]["values"]) > 0 for s in scenes),
        "H2": table["gen"]["P_vs_C_centre"]["band_units"] <= 1
        and table["gen_baked"]["P_vs_C_centre"]["band_units"] <= 1,
        "H3": within["noise_baked"]
        and not within["noise"]
        and within["magic_baked"]
        and not within["magic"]
        and within["voronoi_distance_scaled_baked"]
        and not within["voronoi_distance_scaled"],
        "H4": all(
            table[s]["P_vs_C_centre"]["band_units"] >= 1.004
            for s in ("wave_bands", "wave_bands_baked", "wave_rings", "wave_rings_baked")
        ),
        "H5": table["voronoi"]["P_vs_C_centre"]["band_units"] <= 1,
        "H6": lc["rule"]["band_equals_golden_band"],
        "H7": table["hsv"]["P_vs_C_centre"]["band_units"] > 1
        and table["hsl"]["P_vs_C_centre"]["band_units"] > 1,
        "H8": all(det.values())
        and levers["default"]["deterministic"]
        and levers["centred"]["deterministic"],
    }
    results["H"] = H
    (HERE / "results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    print("scene | P vs C | P vs C_centre | C vs C_centre (values, band units)")
    for s in scenes:
        r = table[s]
        print(
            f"{s} | {r['P_vs_C']['values']} {r['P_vs_C']['band_units']:.4g} | "
            f"{r['P_vs_C_centre']['values']} {r['P_vs_C_centre']['band_units']:.4g} | "
            f"{r['C_vs_C_centre']['values']} {r['C_vs_C_centre']['band_units']:.4g}"
        )
    print("determinism", det, "levers", {m: levers[m]["deterministic"] for m in levers})
    print("default band", levers["default"]["rule"]["band"], "centred band", lc["rule"]["band"])
    print("D1", d1)
    print("H", H)


if __name__ == "__main__":
    main()
