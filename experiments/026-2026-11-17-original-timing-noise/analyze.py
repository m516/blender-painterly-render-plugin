"""Experiment 026: do noisy row costs in the omp-dynamic emulation reproduce the original?

Usage: python -I analyze.py. It analyses every run in RUNS whose renders exist and writes
results.json and row_profiles.png beside this file. The 1024-pass candidates are the eight
omp-dynamic:8 noise runs (E in 0.25, 1, 4 and uniform; cost vertices and k) and the E = 0 run
of experiment 025. The selection is the candidate with the lowest interior rms^2 + top rms^2
at 1024 passes. The selected candidate's 4096-pass run is SELECTED_PATH_4096.

Differences are in grey levels (0-255 scale). mean |d| is the mean over R, G, B of
|oracle - reference|. rms^2 is the mean over R, G, B of (oracle - reference)^2. Regions (as in
025): interior = rows 40-389 and columns 20-389; top = rows 0-39 (all columns); whole = the full
image.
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
SCRATCH = (
    "/tmp/claude-1001/-scratch-code-little-puzzles-43-blender-smallpaint/"
    "44c4a59c-b3c5-4430-84ef-5481e696a217/scratchpad/orig-vs"
)
# 8-bit quantisation: each side is rounded to an integer grey level (variance 1/12 each), so the
# difference of the two has variance 2/12.
QUANT_RMS2 = 2.0 / 12.0
PASSES = (1024, 4096)

CANDIDATES = {}
for _E in ("0.25", "1", "4", "uniform"):
    for _C in ("vertices", "k"):
        CANDIDATES[f"omp-dynamic:8 noise {_E} {_C}"] = os.path.join(
            OUT, f"p1024-n{_E}-{_C}", "image.ppm"
        )
CANDIDATES["omp-dynamic:8 noise 0 vertices (025)"] = os.path.join(
    OUT, "p1024-n0-vertices", "image.ppm"
)

RUNS = {
    "image": {
        "1024": os.path.join(SCRATCH, "oracle1024", "image.ppm"),
        "4096": os.path.join(SCRATCH, "oracle4096", "image.ppm"),
    },
    "omp-restart:8": {
        "1024": os.path.join(OUT, "r8-1024", "image.ppm"),
        "4096": os.path.join(OUT, "r8-4096", "image.ppm"),
    },
}
for _label, _path in CANDIDATES.items():
    RUNS[_label] = {"1024": _path}
SELECTED_PATH_4096 = os.path.join(OUT, "p4096-n4-k", "image.ppm")


def read_ppm(path):
    with open(path, "rb") as f:
        data = f.read()
    parts = data.split(maxsplit=4)
    assert parts[0] == b"P6", path
    w, h, maxval = int(parts[1]), int(parts[2]), int(parts[3])
    assert maxval == 255
    pixels = np.frombuffer(parts[4], dtype=np.uint8, count=w * h * 3).reshape(h, w, 3)
    return pixels.astype(np.float64)


def region_slices(n):
    return {
        "whole": (slice(0, n), slice(0, n)),
        "interior": (slice(40, n - 10), slice(20, n - 10)),
        "top": (slice(0, 40), slice(0, n)),
    }


def region_stats(a, ref):
    n = a.shape[0]
    d_abs = np.abs(a - ref).mean(axis=2)
    d_sq = ((a - ref) ** 2).mean(axis=2)
    out = {}
    for name, (rs, cs) in region_slices(n).items():
        out[name] = {
            "mean_abs": float(d_abs[rs, cs].mean()),
            "rms2": float(d_sq[rs, cs].mean()),
        }
    band = [float(d_abs[k : k + 5, :].mean()) for k in range(0, 60, 5)]
    out["row_bands_5_0_59"] = band
    out["col0_rows_0_10"] = [float(v) for v in a[:11, 0].mean(axis=1)]
    out["ref_col0_rows_0_10"] = [float(v) for v in ref[:11, 0].mean(axis=1)]
    out["frac_within_1"] = float((d_abs <= 1.0).mean())
    return out


def floor_fit(m1, m2):
    """rms^2 = a / P + b from two pass counts (1024, 4096): exact two-point solution."""
    a = (m1 - m2) / (1.0 / PASSES[0] - 1.0 / PASSES[1])
    b = m2 - a / PASSES[1]
    return {"a": a, "b": b}


def write_png(path, img):
    """img: uint8 array (h, w, 3). Writes an 8-bit RGB PNG using only zlib."""
    h, w, _ = img.shape
    raw = b"".join(b"\x00" + img[r].tobytes() for r in range(h))

    def chunk(tag, body):
        c = struct.pack(">I", len(body)) + tag + body
        return c + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)


def draw_profiles(profiles, path, ymax=12.0):
    """Line plot of the 5-row band means for rows 0-59; y is mean |d| clipped at ymax."""
    W, H, M = 720, 420, 50
    img = np.full((H, W, 3), 255, dtype=np.uint8)
    x0, x1, y0, y1 = M, W - 10, H - M, 20
    img[y0, x0:x1] = 0
    img[y1:y0, x0] = 0
    colours = [
        (31, 119, 180),
        (255, 127, 14),
        (44, 160, 44),
        (214, 39, 40),
        (148, 103, 189),
        (140, 86, 75),
    ]
    for k, vals in enumerate(profiles.values()):
        col = np.array(colours[k % len(colours)], dtype=np.uint8)
        pts = []
        for b, v in enumerate(vals):
            x = int(x0 + (x1 - x0) * (b + 0.5) / len(vals))
            y = int(y0 - (y0 - y1) * min(v, ymax) / ymax)
            pts.append((x, y))
        for (xa, ya), (xb, yb) in zip(pts[:-1], pts[1:], strict=True):
            for t in np.linspace(0, 1, 80):
                xx = int(round(xa + (xb - xa) * t))
                yy = int(round(ya + (yb - ya) * t))
                img[max(yy - 1, 0) : yy + 2, max(xx - 1, 0) : xx + 2] = col
    write_png(path, img)


def selection_rule(stats):
    """The candidate with the lowest interior rms^2 + top rms^2 at 1024 passes."""
    best, best_score = None, None
    for label in CANDIDATES:
        if label not in stats or "1024" not in stats[label]:
            continue
        s = stats[label]["1024"]
        score = s["interior"]["rms2"] + s["top"]["rms2"]
        if best_score is None or score < best_score:
            best, best_score = label, score
    return best, best_score


def main():
    ref = read_ppm(REF)
    results = {
        "reference": "tests/data/reference/smallpaint_painterly.ppm",
        "units": "grey levels; mean_abs = mean over R,G,B of |oracle-reference|; "
        "rms2 = mean over R,G,B of (oracle-reference)^2",
        "regions": {
            "interior": "rows 40-389, cols 20-389",
            "top": "rows 0-39",
            "whole": "all pixels",
        },
        "runs": {},
    }
    stats = {}
    for label, paths in RUNS.items():
        present = {P: path for P, path in paths.items() if os.path.exists(path)}
        if not present:
            print(f"{label}: missing, skipped")
            continue
        per_pass = {P: region_stats(read_ppm(path), ref) for P, path in present.items()}
        stats[label] = per_pass
        entry = {"passes": per_pass}
        if len(per_pass) == 2:
            entry["floor"] = {}
            for region in ("whole", "interior", "top"):
                entry["floor"][region] = floor_fit(
                    per_pass["1024"][region]["rms2"], per_pass["4096"][region]["rms2"]
                )
            a_whole = entry["floor"]["whole"]["a"]
            excess = entry["floor"]["whole"]["b"] - QUANT_RMS2
            entry["implied_original_passes_whole"] = a_whole / excess if excess > 0 else None
        results["runs"][label] = entry
        line = f"{label:40s}"
        for P in sorted(per_pass):
            s = per_pass[P]
            line += (
                f" [{P}] rms2 w/i/t {s['whole']['rms2']:.2f}/"
                f"{s['interior']['rms2']:.2f}/{s['top']['rms2']:.2f}"
                f" mean|d| i {s['interior']['mean_abs']:.3f} t {s['top']['mean_abs']:.3f}"
            )
        print(line)

    selected, score = selection_rule(stats)
    results["selection"] = {
        "rule": "lowest interior rms2 + top rms2 at 1024 passes, over the eight noise candidates",
        "selected": selected,
        "score_1024": score,
    }
    print("selected at 1024 passes:", selected, score)

    # The 4096-pass run of the selected candidate. Its floors are fitted only if it exists.
    if os.path.exists(SELECTED_PATH_4096) and selected is not None:
        label = "selected 4096 (" + selected + ")"
        per_pass_4096 = region_stats(read_ppm(SELECTED_PATH_4096), ref)
        per_pass = dict(stats[selected])
        per_pass["4096"] = per_pass_4096
        stats[label] = per_pass
        entry = {"passes": per_pass, "label": selected}
        entry["floor"] = {}
        for region in ("whole", "interior", "top"):
            entry["floor"][region] = floor_fit(
                per_pass["1024"][region]["rms2"], per_pass["4096"][region]["rms2"]
            )
        a_whole = entry["floor"]["whole"]["a"]
        excess = entry["floor"]["whole"]["b"] - QUANT_RMS2
        entry["implied_original_passes_whole"] = a_whole / excess if excess > 0 else None
        results["runs"][label] = entry
        f = entry["floor"]
        print(
            f"{label}: floor a/b whole {f['whole']['a']:.1f}/{f['whole']['b']:.3f} "
            f"interior {f['interior']['a']:.1f}/{f['interior']['b']:.3f} "
            f"top {f['top']['a']:.1f}/{f['top']['b']:.3f}"
        )
        bands = per_pass_4096["row_bands_5_0_59"]
        print("   bands 0-59 by 5 (4096):", " ".join(f"{v:.2f}" for v in bands))

    with open(os.path.join(HERE, "results.json"), "w") as fh:
        json.dump(results, fh, indent=1)

    profiles = {}
    for label in ("image", "omp-restart:8"):
        if label in stats and "4096" in stats[label]:
            profiles[f"{label} [4096]"] = stats[label]["4096"]["row_bands_5_0_59"]
    sel_label = "selected 4096 (" + selected + ")" if selected else None
    if sel_label in stats:
        bands = stats[sel_label]["4096"]["row_bands_5_0_59"]
        profiles["026 selected, 4096 (" + selected + ")"] = bands
    if profiles:
        draw_profiles(profiles, os.path.join(HERE, "row_profiles.png"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
