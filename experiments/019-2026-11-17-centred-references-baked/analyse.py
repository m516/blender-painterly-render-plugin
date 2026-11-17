# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""EXP-019 analysis (host, numpy only): reads out/, writes results.json.

Run from the repository root with the project environment: ``python
experiments/019-2026-11-17-centred-references-baked/analyse.py``. Compares the renders with the
golden rule's own functions (``golden_rule.py``), decides D1-D2 and the H1-H10 verdicts exactly as
README.md's Hypothesis and Method state them, and prints a table.

The only change from experiment 018's analyse.py is condition (b) of D1: in centred mode N5 (the BOX
filter) is excluded, because the centred sample does not reach the filter table (README, Method).
N5's centred count is still reported (H9).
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
# The condition-(b) non-levers in centred mode: N5 is excluded (README, Method).
CENTRED_NON_LEVERS = ("N1", "N2", "N3", "N4")
CENTRED_STAND_INS = ("C1", "C2", "C3", "C4")
ALL_SCENES = (
    "gen",
    "gen_baked",
    "noise",
    "noise_baked",
    "voronoi",
    "voronoi_distance_scaled",
    "voronoi_distance_scaled_baked",
    "magic",
    "magic_baked",
    "wave_bands",
    "wave_bands_baked",
    "wave_rings",
    "wave_rings_baked",
    "hsv",
    "hsl",
)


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
    if scenes != list(ALL_SCENES):
        raise SystemExit(f"analyse.py: scene list {scenes} is not the pre-registered list")
    results: dict[str, object] = {"band": BAND}
    det: dict[str, bool] = {}
    for variant in ("C-r", "C_centre-r", "P-r"):
        det[variant] = determinism(f"{variant}1", f"{variant}2", scenes)
    results["determinism"] = det

    table: dict[str, dict[str, object]] = {}
    for s in scenes:
        c = rule.scene_linear(load("C-r1", s))
        cc = rule.scene_linear(load("C_centre-r1", s))
        p = load("P-r1", s)
        table[s] = {
            "P_vs_C": {"values": differing(p, c), "band_units": gap(p, c)},
            "P_vs_C_centre": {"values": differing(p, cc), "band_units": gap(p, cc)},
            "C_vs_C_centre": {"values": differing(c, cc), "band_units": gap(c, cc)},
        }
    results["scenes"] = table

    # Lever band, default and centred, each run twice (D1 (a), H6 and the script's validation).
    levers = {}
    for mode in ("default", "centred"):
        r1 = OUT / f"levers-{mode}-r1.json"
        r2 = OUT / f"levers-{mode}-r2.json"
        same = filecmp.cmp(r1, r2, shallow=False)
        levers[mode] = {"deterministic": same, **json.loads(r1.read_text())}
    results["levers"] = levers
    lc = levers["centred"]
    band_c = lc["rule"]["band"]
    non_lever_gaps = {
        k: lc["not_levers"][k]["max_abs_difference"] / band_c for k in CENTRED_NON_LEVERS
    }
    stand_in_gaps = {k: lc["stand_ins"][k]["band_units"] for k in CENTRED_STAND_INS}
    n5_centred = lc["not_levers"]["N5"]
    results["H9_N5_centred"] = {
        "changed_values": n5_centred["changed"],
        "band_units": n5_centred["max_abs_difference"] / band_c,
        "in_D1": False,
    }

    # The switch and the band used for each scene (D1, D2).
    p_gen_r1 = table["gen"]["P_vs_C_centre"]["band_units"]
    p_gen_r2 = gap(load("P-r2", "gen"), rule.scene_linear(load("C_centre-r1", "gen")))
    d1 = {
        "a_centred_band_equals_golden_band": band_c == BAND,
        "b_N1_N4_and_C1_C4_outside_centred_band": all(x > 1 for x in non_lever_gaps.values())
        and all(x > 1 for x in stand_in_gaps.values()),
        "c_gen_within_band_centred_both_reps": p_gen_r1 <= 1 and p_gen_r2 <= 1,
        "d_determinism": all(det.values()) and levers["centred"]["deterministic"],
    }
    d1["switch"] = all(d1.values())
    results["D1"] = d1
    results["D1_inputs"] = {
        "non_lever_gap_band_units": non_lever_gaps,
        "stand_in_gap_band_units": stand_in_gaps,
        "gen_P_vs_C_centre_band_units": [p_gen_r1, p_gen_r2],
    }
    reference = "C_centre" if d1["switch"] else "C"
    results["D2"] = {
        "reference": reference,
        "band": BAND,
        "centred_band_measured": band_c,
        "band_per_scene": {s: BAND for s in scenes},
        "golden_gaps": {
            s: table[s][f"P_vs_{reference}"]["band_units"]
            for s in scenes
            if table[s][f"P_vs_{reference}"]["band_units"] > 1
        },
    }

    def within(s: str, key: str = "P_vs_C_centre") -> bool:
        return table[s][key]["band_units"] <= 1

    H = {
        "H1": sum(sum(table[s]["C_vs_C_centre"]["values"]) > 0 for s in scenes) == 14
        and sum(table["voronoi"]["C_vs_C_centre"]["values"]) == 0,
        "H2": table["gen"]["P_vs_C_centre"]["values"] == [0, 0, 0]
        and table["magic"]["P_vs_C_centre"]["values"] == [0, 0, 0],
        "H3": within("noise") and within("voronoi_distance_scaled"),
        "H4": all(
            table[s]["P_vs_C_centre"]["band_units"] >= 1.004
            for s in ("wave_bands", "wave_bands_baked", "wave_rings", "wave_rings_baked")
        ),
        "H5": within("voronoi"),
        "H6": band_c == BAND and levers["default"]["rule"]["band"] == BAND,
        "H7": table["hsv"]["P_vs_C_centre"]["band_units"] > 1
        and table["hsl"]["P_vs_C_centre"]["band_units"] > 1,
        "H8": all(det.values())
        and levers["default"]["deterministic"]
        and levers["centred"]["deterministic"],
        "H9": n5_centred["changed"] == 0,
        "H10": d1["switch"],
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
    print("default band", levers["default"]["rule"]["band"], "centred band", band_c)
    print("D1", d1)
    print("D2 reference", reference, "gaps", results["D2"]["golden_gaps"])
    print("H", H)


if __name__ == "__main__":
    main()
