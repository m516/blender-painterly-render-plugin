# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Experiment 022 Diagnosis: toy of the variable-stride coupling (numpy, venv python -I). 3-bounce
path, a bounce ends the path (hit) when u < 0.3."""

import numpy as np


def vdc(k):
    k = np.asarray(k, dtype=np.uint64) & np.uint64(2**23 - 1)
    r = np.zeros(k.shape, dtype=np.uint64)
    for i in range(23):
        r |= ((k >> np.uint64(i)) & np.uint64(1)) << np.uint64(22 - i)
    return r.astype(np.float64) / 2**23


rng = np.random.default_rng(1)
N = 200000
P = 60
K0 = rng.integers(0, 2**22, N).astype(np.uint64)


# toy path: 3 bounces max. a bounce "hits the light" (path ends, consumes that draw) if u<0.3 (prob
# 0.3); else continues.
def run(var, shift):
    K = K0.copy()
    a = (
        rng.random((3, N)) if shift else np.zeros((3, N))
    )  # one shift per (depth), shared by the pixels of the row/pass
    hits = np.zeros((P, N))
    for i in range(P):
        base = K0 + np.uint64(i * 3)
        k = K.copy() if var else base
        alive = np.ones(N, bool)
        used = np.zeros(N, np.uint64)
        h = np.zeros(N)
        for d in range(3):
            u = (vdc(k + np.uint64(d + 1)) + a[d]) % 1.0
            hit = alive & (u < 0.3)
            h += hit
            used += alive.astype(np.uint64)
            alive &= ~hit
        hits[i] = h
        if var:
            K = K + used
    return hits


for var in (False, True):
    for shift in (False, True):
        h = run(var, shift)
        print(
            f"var={var!s:5} shift={shift!s:5}  P(hit) pixel1 {h[1].mean():.3f}  "
            f"pixel10 {h[10].mean():.3f}  pixel59 {h[59].mean():.3f}   "
            "(exact 1-(0.7)^3 = 0.657)"
        )
