# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Experiment 023: cells of the contact sheet. Linear .npy -> sRGB PPM (Cornell); showcase: PNGs.
usage: make_sheet.py OUTDIR   (writes cell PPMs/PNGs; ImageMagick montage is run by the caller)"""

import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

TB = Path("/scratch/code/little-puzzles/43-blender-smallpaint/test-builds/look-6a1a221")
OUT = Path(sys.argv[1])
OUT.mkdir(parents=True, exist_ok=True)


def srgb8(a):
    a = np.clip(a[::-1, :, :3], 0, 1)  # npy is bottom row first
    s = np.where(a <= 0.0031308, 12.92 * a, 1.055 * a ** (1 / 2.4) - 0.055)
    return (np.clip(s, 0, 1) * 255 + 0.5).astype(np.uint8)


def ppm(path, img):
    h, w, _ = img.shape
    Path(path).write_bytes(b"P6\n%d %d\n255\n" % (w, h) + img.tobytes())


def cornell(name, f):
    ppm(OUT / f"cornell_{name}.ppm", srgb8(np.load(f)))


cornell("S0", TB / "diag/out/cornell/S0/seed-01.npy")
cornell("C0", TB / "diag/out/cornell/C0/seed-01.npy")
cornell("P0", TB / "diag/out/cornell/P0/seed-01.npy")
cornell("P2s1", TB / "diag/out/cornell/P2/seed-01.npy")
cornell("P2s2", TB / "diag/out/cornell/P2/seed-02.npy")
cornell("Cyc", TB / "e15/cycles/seed-01.npy")
ppm(
    OUT / "cornell_P2mean.ppm",
    srgb8(
        np.mean([np.load(f) for f in sorted((TB / "diag/out/cornell/P2").glob("seed-*.npy"))], 0)
    ),
)
for sc in ("materials", "suzanne", "reference"):
    S = TB / "showcase"
    D = TB / "showcase023"
    shutil.copy(S / f"{sc}__painterly-smallpaint__s01.png", OUT / f"{sc}_S.png")
    shutil.copy(S / f"{sc}__painterly-cycles__s01.png", OUT / f"{sc}_C0.png")
    shutil.copy(D / f"{sc}__P0__s01__p64.png", OUT / f"{sc}_P0.png")
    shutil.copy(D / f"{sc}__P2__s01__p256.png", OUT / f"{sc}_P2s1.png")
    shutil.copy(D / f"{sc}__P2__s02__p256.png", OUT / f"{sc}_P2s2.png")
    shutil.copy(S / f"{sc}__cycles__s01.png", OUT / f"{sc}_Cyc.png")
    subprocess.run(
        [
            "convert",
            *[str(D / f"{sc}__P2__s{s:02d}__p64.png") for s in range(1, 9)],
            "-average",
            str(OUT / f"{sc}_P2mean.png"),
        ],
        check=True,
    )
print("cells written", OUT)
