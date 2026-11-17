"""Experiment 022 Diagnosis: montage of one seed (crop) of chosen variants. usage: montage.py
OUT.png scene v1 v2 ... (4 per row)"""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from viz import write_png  # noqa: E402

DATA = Path("/scratch/code/little-puzzles/43-blender-smallpaint/test-builds/look-6a1a221/diag/out")
out, scene, names = sys.argv[1], sys.argv[2], sys.argv[3:]


def srgb(a):
    a = np.clip(a, 0, 1)
    return np.where(a <= 0.0031308, 12.92 * a, 1.055 * a ** (1 / 2.4) - 0.055)


tiles = []
for n in names:
    f = (
        DATA / scene / n / "seed-01.npy"
        if n != "cycles" or scene != "cornell"
        else DATA.parent.parent / "e15/cycles/seed-01.npy"
    )
    a = np.load(f)[::-1, :, :3]
    tiles.append((srgb(a) * 255).astype(np.uint8)[130:400, 100:400])
rows = [
    np.concatenate(tiles[i : i + 4] + [np.zeros_like(tiles[0])] * (4 - len(tiles[i : i + 4])), 1)
    for i in range(0, len(tiles), 4)
]
write_png(out, np.concatenate(rows, 0))
