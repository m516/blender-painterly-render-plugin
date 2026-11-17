"""Experiment 024: triptych of the original, omp-restart:8 at 4096 passes, and |difference| x 8.

Usage: python -I figure.py. Writes triptych.png beside this file. The difference panel is the
mean over R, G, B of |oracle - reference|, times DIFF_GAIN, clipped at 255 and shown as grey.
"""

import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # python -I drops the script's folder from sys.path

from analyze import REF, read_ppm, write_png  # noqa: E402

BEST = os.path.join(HERE, "out", "p4096-restart8", "image.ppm")
GAP = 8  # px of white between panels
DIFF_GAIN = 8.0


def to_u8(a):
    return np.clip(a, 0, 255).astype(np.uint8)


def main():
    ref = read_ppm(REF)
    best = read_ppm(BEST)
    d = np.abs(best - ref).mean(axis=2)
    diff_panel = to_u8(np.stack([d * DIFF_GAIN] * 3, axis=2))
    h, w, _ = ref.shape
    canvas = np.full((h, 3 * w + 2 * GAP, 3), 255, dtype=np.uint8)
    canvas[:, 0:w] = to_u8(ref)
    canvas[:, w + GAP : 2 * w + GAP] = to_u8(best)
    canvas[:, 2 * (w + GAP) :] = diff_panel
    write_png(os.path.join(HERE, "triptych.png"), canvas)


if __name__ == "__main__":
    main()
