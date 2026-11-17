"""Experiment 027: robustness of the omp-dynamic timing-noise model (experiment 026).

Usage: python -I analyze.py. It reads out/ and writes results.json and robustness.png
beside this file.

Criterion (A): the 1024-pass grid (E in 4, 8, 16, 64, uniform; seeds 0, 1, 2; cost k).
S = interior rms^2 + top rms^2; E* is the grid point with the lowest mean of S over seeds.

Criterion (B): the 4096-pass runs of E* for seeds 0, 1, 2; floors per seed
(rms^2 = a/P + b). ADOPT if on every seed interior b <= 1.471 and top b < 17.220.

Criterion (C): whole-image mean |d|, per-channel fractions within 1 and 2 grey
levels, and column 0 of rows 0-10, at 4096 passes.

Differences are in grey levels (0-255). mean_abs = mean over R, G, B of
|oracle - reference|. rms2 = mean over R, G, B of (oracle - reference)^2.
Regions: interior = rows 40-389 and columns 20-389; top = rows 0-39;
whole = all pixels.
"""

import json
import os
import struct
import sys
import zlib

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
REF = os.path.join(REPO, "tests", "data", "reference", "smallpaint_painterly.ppm")
OUT = os.path.join(HERE, "out")
PASSES = (1024, 4096)
SEEDS = (0, 1, 2)
GRID = ("4", "8", "16", "64", "uniform")
ADOPT_INTERIOR_B = 1.471  # image chain's interior floor (experiment 024/025)
ADOPT_TOP_B = 17.220  # omp-restart:8's top floor (experiment 024/025)
# Experiment 026's seed-0 values at E = 4 (cost k), from its README Tables 1
# and 3, for the reproduction check.
REPRO_026 = {
    "rms2_1024": {"whole": 10.37, "interior": 8.95, "top": 19.24},
    "floor_b": {"interior": 1.226, "top": 10.398},
}


def path_1024(e, s):
    return os.path.join(OUT, f"p1024-n{e}-k-s{s}", "image.ppm")


def path_4096(e, s):
    return os.path.join(OUT, f"p4096-n{e}-k-s{s}", "image.ppm")


def read_ppm(path):
    with open(path, "rb") as f:
        data = f.read()
    parts = data.split(maxsplit=4)
    assert parts[0] == b"P6", path
    w, h, maxval = int(parts[1]), int(parts[2]), int(parts[3])
    assert maxval == 255
    pixels = np.frombuffer(parts[4], dtype=np.uint8, count=w * h * 3).reshape(h, w, 3)
    return pixels.astype(np.float64)


def regions(n):
    return {
        "whole": (slice(0, n), slice(0, n)),
        "interior": (slice(40, n - 10), slice(20, n - 10)),
        "top": (slice(0, 40), slice(0, n)),
    }


def region_stats(a, ref):
    n = a.shape[0]
    diff = a - ref
    d_abs = np.abs(diff).mean(axis=2)
    d_sq = (diff**2).mean(axis=2)
    out = {}
    for name, (rs, cs) in regions(n).items():
        out[name] = {"mean_abs": float(d_abs[rs, cs].mean()), "rms2": float(d_sq[rs, cs].mean())}
    out["col0_rows_0_10"] = [float(v) for v in a[:11, 0].mean(axis=1)]
    channel_abs = np.abs(diff)
    out["frac_channel_within_1"] = float((channel_abs <= 1.0).mean())
    out["frac_channel_within_2"] = float((channel_abs <= 2.0).mean())
    return out


def floor_fit(m1, m2):
    """rms^2 = a / P + b from two pass counts: exact two-point solution."""
    a = (m1 - m2) / (1.0 / PASSES[0] - 1.0 / PASSES[1])
    b = m2 - a / PASSES[1]
    return {"a": a, "b": b}


def write_png(path, img):
    h, w, _ = img.shape
    raw = b"".join(b"\x00" + img[r].tobytes() for r in range(h))

    def chunk(tag, body):
        c = struct.pack(">I", len(body)) + tag + body
        return c + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)


def draw_lines(series, labels, path):
    """Plot series: list of (colour, values over GRID, width) against the E order."""
    W, H, M = 640, 400, 60
    img = np.full((H, W, 3), 255, dtype=np.uint8)
    x0, x1, y0, y1 = M, W - 20, H - M, 20
    vals_all = [v for _, vals, _ in series for v in vals]
    ymax = max(vals_all) * 1.1
    img[y0, x0:x1] = 0
    img[y1:y0, x0] = 0
    n = len(labels)
    xs = [int(x0 + (x1 - x0) * (i + 0.5) / n) for i in range(n)]
    for colour, vals, width in series:
        col = np.array(colour, dtype=np.uint8)
        pts = [(xs[i], int(y0 - (y0 - y1) * v / ymax)) for i, v in enumerate(vals)]
        for (xa, ya), (xb, yb) in zip(pts[:-1], pts[1:], strict=True):
            for t in np.linspace(0, 1, 120):
                xx = int(round(xa + (xb - xa) * t))
                yy = int(round(ya + (yb - ya) * t))
                img[max(yy - width, 0) : yy + width + 1, max(xx - width, 0) : xx + width + 1] = col
        for xx, yy in pts:
            img[max(yy - 3, 0) : yy + 4, max(xx - 3, 0) : xx + 4] = col
    write_png(path, img)


def main():
    ref = read_ppm(REF)
    stats = {}  # (E, seed) -> {passes: region_stats}
    for e in GRID:
        for s in SEEDS:
            per = {}
            for p, pathfn in ((1024, path_1024),):
                if os.path.exists(pathfn(e, s)):
                    per[str(p)] = region_stats(read_ppm(pathfn(e, s)), ref)
            if per:
                stats[(e, s)] = per
    grid_table = {}
    complete = True
    for e in GRID:
        row = {}
        for s in SEEDS:
            if (e, s) in stats and "1024" in stats[(e, s)]:
                st = stats[(e, s)]["1024"]
                row[str(s)] = {
                    "rms2_whole": st["whole"]["rms2"],
                    "rms2_interior": st["interior"]["rms2"],
                    "rms2_top": st["top"]["rms2"],
                    "S": st["interior"]["rms2"] + st["top"]["rms2"],
                    "mean_abs_interior": st["interior"]["mean_abs"],
                    "mean_abs_top": st["top"]["mean_abs"],
                }
            else:
                complete = False
        grid_table[e] = row
    mean_S = {}
    for e in GRID:
        vals = [grid_table[e][str(s)]["S"] for s in SEEDS if str(s) in grid_table[e]]
        if len(vals) == len(SEEDS):
            mean_S[e] = float(np.mean(vals))
    ranking = sorted(mean_S.items(), key=lambda kv: kv[1])
    selection = None
    if len(mean_S) == len(GRID):
        selection = {
            "rule": "lowest mean over seeds 0,1,2 of (interior rms2 + top rms2) at 1024 passes",
            "E_star": ranking[0][0],
            "mean_S": ranking[0][1],
            "runner_up": ranking[1][0],
            "runner_up_mean_S": ranking[1][1],
            "margin": ranking[1][1] - ranking[0][1],
            "ranking": [[e, v] for e, v in ranking],
        }
    results = {
        "reference": "tests/data/reference/smallpaint_painterly.ppm",
        "units": "grey levels; mean_abs = mean over R,G,B of |oracle-reference|; "
        "rms2 = mean over R,G,B of (oracle-reference)^2",
        "regions": {
            "interior": "rows 40-389, cols 20-389",
            "top": "rows 0-39",
            "whole": "all pixels",
        },
        "criteria_thresholds": {"interior_b_max": ADOPT_INTERIOR_B, "top_b_max": ADOPT_TOP_B},
        "grid_1024_cost_k": grid_table,
        "criterion_A": selection,
        "reproduction_026_seed0_E4": REPRO_026,
    }
    if complete:
        print("criterion A: " + ", ".join(f"E={e}: mean S {v:.3f}" for e, v in ranking))
        print("E* =", selection["E_star"], "margin", round(selection["margin"], 4))
    else:
        print("grid incomplete; criterion A not decided")

    e_star = selection["E_star"] if selection else None
    if e_star is not None:
        per_seed = {}
        for s in SEEDS:
            if not os.path.exists(path_4096(e_star, s)):
                per_seed[str(s)] = {"status": "4096 pending"}
                continue
            st4 = region_stats(read_ppm(path_4096(e_star, s)), ref)
            st1 = stats[(e_star, s)]["1024"]
            floor = {}
            for region in ("whole", "interior", "top"):
                floor[region] = floor_fit(st1[region]["rms2"], st4[region]["rms2"])
            per_seed[str(s)] = {
                "passes_1024": st1,
                "passes_4096": st4,
                "floor": floor,
                "criterion_C_4096": {
                    "mean_abs_whole": st4["whole"]["mean_abs"],
                    "frac_channel_within_1": st4["frac_channel_within_1"],
                    "frac_channel_within_2": st4["frac_channel_within_2"],
                    "col0_rows_0_10": st4["col0_rows_0_10"],
                },
            }
        ok = all("floor" in per_seed[str(s)] for s in SEEDS)
        adopted = None
        if ok:
            adopted = all(
                per_seed[str(s)]["floor"]["interior"]["b"] <= ADOPT_INTERIOR_B
                and per_seed[str(s)]["floor"]["top"]["b"] < ADOPT_TOP_B
                for s in SEEDS
            )
        results["criterion_B"] = {"E_star": e_star, "per_seed": per_seed, "adopted": adopted}
        for s in SEEDS:
            entry = per_seed[str(s)]
            if "floor" not in entry:
                print(f"seed {s}: {entry['status']}")
                continue
            f = entry["floor"]
            print(
                f"seed {s} E*={e_star}: floors whole {f['whole']['b']:.3f} interior a/b "
                f"{f['interior']['a']:.1f}/{f['interior']['b']:.3f} "
                f"top a/b {f['top']['a']:.1f}/{f['top']['b']:.3f}"
            )
        print("ADOPTED:", adopted)
        # Reproduction against 026 (seed 0 only when E* = 4).
        if adopted is not None and e_star == "4" and "floor" in per_seed["0"]:
            fl0 = per_seed["0"]["floor"]
            print(
                "026 reproduction (seed 0, E=4): interior b",
                round(fl0["interior"]["b"], 3),
                "top b",
                round(fl0["top"]["b"], 3),
            )

    with open(os.path.join(HERE, "results.json"), "w") as fh:
        json.dump(results, fh, indent=1)

    series = []
    colours = [(31, 119, 180), (255, 127, 14), (44, 160, 44)]
    for k, s in enumerate(SEEDS):
        vals = [grid_table[e][str(s)]["S"] if str(s) in grid_table[e] else 0.0 for e in GRID]
        series.append((colours[k], vals, 1))
    if mean_S:
        series.append(((0, 0, 0), [mean_S.get(e, 0.0) for e in GRID], 2))
    draw_lines(series, list(GRID), os.path.join(HERE, "robustness.png"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
