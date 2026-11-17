"""Experiment 024: profiles of oracle renders against the original smallpaint_painterly reference
(PPM).

Usage: python -I analyze.py. Reads out/restart<T>/image.ppm (omp-restart:T, 1024 passes) and the
image chain (1024 passes), compares each with tests/data/reference/smallpaint_painterly.ppm, and
writes results.json and row_profiles.png beside this file. Differences are per channel, |oracle -
reference|, averaged over R, G, B (grey levels on the 0-255 scale).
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
IMAGE_CHAIN = (
    "/tmp/claude-1001/-scratch-code-little-puzzles-43-blender-smallpaint/"
    "44c4a59c-b3c5-4430-84ef-5481e696a217/scratchpad/orig-vs/oracle1024/image.ppm"
)
THREADS = [1, 2, 3, 4, 6, 8, 12, 16]
TOP_BANDS = 8  # rows 0-39 are the first eight 5-row bands


def read_ppm(path):
    with open(path, "rb") as f:
        data = f.read()
    parts = data.split(maxsplit=4)
    assert parts[0] == b"P6", path
    w, h, maxval = int(parts[1]), int(parts[2]), int(parts[3])
    assert maxval == 255
    pixels = np.frombuffer(parts[4], dtype=np.uint8, count=w * h * 3).reshape(h, w, 3)
    return pixels.astype(np.float64)


def band_means(values, band, count):
    return [float(values[k : k + band].mean()) for k in range(0, count, band)]


def metrics(a, ref):
    d = np.abs(a - ref).mean(axis=2)
    n = d.shape[0]
    interior = d[10 : n - 10, 10 : n - 10]
    row_bands = band_means(d[:60], 5, 60)
    col_bands = band_means(d[:, :40].T, 5, 40)
    m = {
        "whole_mean_abs": float(d.mean()),
        "interior_mean_abs": float(interior.mean()),
        "frac_within_1": float((d <= 1.0).mean()),
        "frac_within_4": float((d <= 4.0).mean()),
        "row_bands_5_0_60": row_bands,
        "col_bands_5_0_40": col_bands,
        "col0_rows_0_10": [float(v) for v in a[:11, 0].mean(axis=1)],
        "ref_col0_rows_0_10": [float(v) for v in ref[:11, 0].mean(axis=1)],
        "signed_mean_all": float((a - ref).mean()),
    }
    m["top_rows_0_39_mean_abs"] = float(np.mean(row_bands[:TOP_BANDS]))
    m["top_over_interior"] = m["top_rows_0_39_mean_abs"] / m["interior_mean_abs"]
    m["left_cols_0_39_mean_abs"] = float(np.mean(col_bands))
    m["left_over_interior"] = m["left_cols_0_39_mean_abs"] / m["interior_mean_abs"]
    return m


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
    """Line plot of the 5-row band means for rows 0-59.

    x is the band, y is mean |d| in grey levels, clipped at ymax.
    """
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
    for k, (_, vals) in enumerate(profiles.items()):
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


def main():
    ref = read_ppm(REF)
    results = {
        "reference": "tests/data/reference/smallpaint_painterly.ppm",
        "units": "grey levels: mean over R,G,B of |oracle - reference| (0-255 scale)",
        "runs": {},
    }
    labels = [("image", IMAGE_CHAIN)] + [
        (f"omp-restart:{t}", os.path.join(HERE, "out", f"restart{t}", "image.ppm")) for t in THREADS
    ]
    for label, path in labels:
        results["runs"][label] = metrics(read_ppm(path), ref)
    with open(os.path.join(HERE, "results.json"), "w") as f:
        json.dump(results, f, indent=1)
    for label, m in results["runs"].items():
        print(
            f"{label:16s} whole {m['whole_mean_abs']:.3f} interior {m['interior_mean_abs']:.3f} "
            f"<=1 {m['frac_within_1']:.3f} <=4 {m['frac_within_4']:.3f} "
            f"top/int {m['top_over_interior']:.2f} left/int {m['left_over_interior']:.2f} "
            f"signed {m['signed_mean_all']:+.3f}"
        )
        print("   rows 0-59 by 5:", " ".join(f"{v:.2f}" for v in m["row_bands_5_0_60"]))
        print("   cols 0-39 by 5:", " ".join(f"{v:.2f}" for v in m["col_bands_5_0_40"]))
        print(
            "   col0 rows 0-10:",
            " ".join(f"{v:.0f}" for v in m["col0_rows_0_10"]),
            "| ref:",
            " ".join(f"{v:.0f}" for v in m["ref_col0_rows_0_10"]),
        )
    sys.stdout.flush()
    keep = ["image", "omp-restart:4", "omp-restart:6", "omp-restart:8"]
    draw_profiles(
        {k: results["runs"][k]["row_bands_5_0_60"] for k in keep},
        os.path.join(HERE, "row_profiles.png"),
    )


if __name__ == "__main__":
    main()
