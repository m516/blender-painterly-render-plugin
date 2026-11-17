"""Experiment 025: per-region profiles and noise floors of the oracle renders against the original.

Usage: python -I analyze.py SELECTED, where SELECTED is the label of the dynamic run chosen for
the figures (for example "omp-dynamic:8 vertices"). It analyses every run in RUNS whose renders
exist, including the image chain from the scratch folder of the experiment session. Writes
results.json, row_profiles.png and triptych.png beside this file.

Differences are in grey levels (0-255 scale). mean |d| is the mean over R, G, B of
|oracle - reference|. rms^2 is the mean over R, G, B of (oracle - reference)^2. Regions (Opus's
definition): interior = rows 40-389 and columns 20-389; top = rows 0-39 (all columns); whole =
the full image.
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

RUNS = {
    "image": {
        "1024": os.path.join(SCRATCH, "oracle1024", "image.ppm"),
        "4096": os.path.join(SCRATCH, "oracle4096", "image.ppm"),
    },
    "omp-restart:8": {
        "1024": os.path.join(OUT, "r8-1024", "image.ppm"),
        "4096": os.path.join(OUT, "r8-4096", "image.ppm"),
    },
    "omp-dynamic:8 vertices": {
        "1024": os.path.join(OUT, "p1024-dyn8-vertices", "image.ppm"),
        "4096": os.path.join(OUT, "p4096-dyn8-vertices", "image.ppm"),
    },
    "omp-dynamic:8 k": {
        "1024": os.path.join(OUT, "p1024-dyn8-k", "image.ppm"),
        "4096": os.path.join(OUT, "p4096-dyn8-k", "image.ppm"),
    },
    "omp-dynamic:6 vertices": {"1024": os.path.join(OUT, "p1024-dyn6-vertices", "image.ppm")},
    "omp-dynamic:6 k": {"1024": os.path.join(OUT, "p1024-dyn6-k", "image.ppm")},
    "omp-dynamic:12 vertices": {"1024": os.path.join(OUT, "p1024-dyn12-vertices", "image.ppm")},
    "omp-dynamic:12 k": {"1024": os.path.join(OUT, "p1024-dyn12-k", "image.ppm")},
}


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


def to_u8(a):
    return np.clip(a, 0, 255).astype(np.uint8)


def triptych(ref, best, path, gap=8, gain=8.0):
    d = np.abs(best - ref).mean(axis=2)
    diff_panel = to_u8(np.stack([d * gain] * 3, axis=2))
    h, w, _ = ref.shape
    canvas = np.full((h, 3 * w + 2 * gap, 3), 255, dtype=np.uint8)
    canvas[:, 0:w] = to_u8(ref)
    canvas[:, w + gap : 2 * w + gap] = to_u8(best)
    canvas[:, 2 * (w + gap) :] = diff_panel
    write_png(path, canvas)


def main():
    selected = sys.argv[1] if len(sys.argv) > 1 else None
    ref = read_ppm(REF)
    results = {
        "selected": selected,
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
        per_pass = {}
        for P, path in present.items():
            per_pass[P] = region_stats(read_ppm(path), ref)
        entry = {"passes": {P: s for P, s in per_pass.items()}}
        if len(per_pass) == 2:
            entry["floor"] = {}
            for region in ("whole", "interior", "top"):
                entry["floor"][region] = floor_fit(
                    per_pass["1024"][region]["rms2"], per_pass["4096"][region]["rms2"]
                )
            b_whole = entry["floor"]["whole"]["b"]
            a_whole = entry["floor"]["whole"]["a"]
            excess = b_whole - QUANT_RMS2
            entry["implied_original_passes_whole"] = a_whole / excess if excess > 0 else None
        results["runs"][label] = entry
        stats[label] = per_pass
        line = f"{label:24s}"
        for P in sorted(per_pass):
            s = per_pass[P]
            line += (
                f" [{P}] whole {s['whole']['mean_abs']:.3f} int {s['interior']['mean_abs']:.3f} "
                f"top {s['top']['mean_abs']:.3f} rms2 w/i/t {s['whole']['rms2']:.2f}/"
                f"{s['interior']['rms2']:.2f}/{s['top']['rms2']:.2f}"
            )
        print(line)
        print(
            "   bands 0-59 by 5:",
            " ".join(f"{v:.2f}" for v in per_pass[sorted(per_pass)[-1]]["row_bands_5_0_59"]),
        )
        print(
            "   col0 rows 0-10:",
            " ".join(f"{v:.0f}" for v in per_pass[sorted(per_pass)[-1]]["col0_rows_0_10"]),
        )
        if "floor" in entry:
            f = entry["floor"]
            imp = entry["implied_original_passes_whole"]
            imp_text = "n/a" if imp is None else f"{imp:.0f}"
            print(
                f"   floor a/b whole {f['whole']['a']:.1f}/{f['whole']['b']:.3f} "
                f"interior {f['interior']['a']:.1f}/{f['interior']['b']:.3f} "
                f"top {f['top']['a']:.1f}/{f['top']['b']:.3f}  "
                f"implied original passes (whole) {imp_text}"
            )
    with open(os.path.join(HERE, "results.json"), "w") as fh:
        json.dump(results, fh, indent=1)

    profiles = {}
    for label in ["image", "omp-restart:8", selected]:
        if label is None or label not in stats:
            continue
        key = sorted(stats[label])[-1]
        profiles[f"{label} [{key}]"] = stats[label][key]["row_bands_5_0_59"]
    if profiles:
        draw_profiles(profiles, os.path.join(HERE, "row_profiles.png"))
    if selected in RUNS and "4096" in RUNS[selected]:
        triptych(ref, read_ppm(RUNS[selected]["4096"]), os.path.join(HERE, "triptych.png"))


if __name__ == "__main__":
    sys.exit(main())
