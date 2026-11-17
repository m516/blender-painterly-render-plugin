# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Analytic mirror sphere: the radiance of a perfect mirror (F = 1) under the plate."""

import numpy as np


def mirror_image(res, view, r, plate_c, plate_half, strength, zc=None, ss=8):
    zc = max(r, 0.05) if zc is None else zc
    n = res * ss
    g = (np.arange(n) + 0.5) / n - 0.5
    x, y = np.meshgrid(g * view, -g * view)
    rr2 = x * x + y * y
    hit = rr2 < r * r
    z = zc + np.sqrt(np.where(hit, r * r - rr2, 0))
    N = np.stack([x, y, z - zc], -1) / r
    d = np.array([0, 0, -1.0])
    R = d - 2 * (N @ d)[..., None] * N
    P = np.stack([x, y, z], -1)
    t = (plate_c[2] - P[..., 2]) / np.where(R[..., 2] == 0, 1e-9, R[..., 2])
    Q = P + t[..., None] * R
    ok = (
        hit
        & (t > 0)
        & (np.abs(Q[..., 0] - plate_c[0]) < plate_half)
        & (np.abs(Q[..., 1] - plate_c[1]) < plate_half)
    )
    img = np.where(ok, strength, 0.0)
    return img.reshape(res, ss, res, ss).mean(axis=(1, 3)), hit.reshape(res, ss, res, ss).mean(
        axis=(1, 3)
    )
