# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""PNG writer (numpy + zlib, there is no PIL in the venv) and the residual/orientation figure of
experiment 022."""

from __future__ import annotations

import colorsys
import struct
import zlib
from pathlib import Path

import numpy as np


def write_png(path, rgb: np.ndarray) -> None:
    """rgb: (H, W, 3) uint8, top row first."""
    h, w, _ = rgb.shape
    raw = b"".join(b"\x00" + rgb[y].tobytes() for y in range(h))

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")
    Path(path).write_bytes(png)


def _gray(a):
    return np.repeat(np.clip(a, 0, 1)[..., None], 3, -1)


def panel_set(stack_paths, tile=None):
    """Returns a list of RGB float panels for the first render of an ensemble: image, residual,
    orientation."""
    import look_metric as lm  # noqa: PLC0415

    st = lm.load_stack(stack_paths)
    r, mean, mask = lm.residuals(st)
    img = (mean / np.percentile(mean, 99)) ** 0.45
    res = r[0] * 0.15 + 0.5
    res = np.where(mask, res, 0.5)
    # per-tile orientation of the residual: hue = orientation of the stripes, value = coherence
    T = lm.TILE
    coh, phi = lm._tensor(r[0] - r[0][mask].mean(), lm.PRESMOOTH, mask, T)
    ori = np.zeros(img.shape + (3,))
    for i in range(coh.shape[0]):
        for j in range(coh.shape[1]):
            if np.isfinite(coh[i, j]):
                hue = (phi[i, j] + np.pi / 2) / np.pi
                ori[i * T : (i + 1) * T, j * T : (j + 1) * T] = colorsys.hsv_to_rgb(
                    hue, 1.0, min(1.0, coh[i, j] * 3)
                )
    # the image's edge-tangent field, same colouring
    ecoh, ephi = lm._tensor(
        mean / np.maximum(lm.ndi.gaussian_filter(mean, 8), 1e-6), lm.EDGE_SIGMA, mask, T
    )
    edg = np.zeros_like(ori)
    for i in range(ecoh.shape[0]):
        for j in range(ecoh.shape[1]):
            if np.isfinite(ecoh[i, j]):
                hue = (ephi[i, j] + np.pi / 2) / np.pi
                edg[i * T : (i + 1) * T, j * T : (j + 1) * T] = colorsys.hsv_to_rgb(
                    hue, 1.0, min(1.0, ecoh[i, j])
                )
    return [_gray(img), _gray(res), ori, edg]


def visualise(pattern, out):
    import glob  # noqa: PLC0415

    panels = panel_set(sorted(glob.glob(pattern)))
    img = np.concatenate(panels, 1)
    write_png(out, (img[::-1] * 255).astype(np.uint8))  # npy is bottom row first
