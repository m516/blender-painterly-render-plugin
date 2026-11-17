# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Look metric of experiment 022: separates brushstrokes, row-locked streaks and structureless
grain.

Input is an ensemble: n >= 3 renders of one scene made with one setting and different seeds, as
float32 linear (H, W, 4) .npy files (bottom row first). For each render the residual is
r_i = x_i - mean_{j != i} x_j (leave-one-out ensemble mean, Rec.709 luminance), normalised by its
own
local scale (Gaussian-blurred r^2, sigma 12 px) so that bright areas do not dominate. All statistics
are computed on that residual, over a mask (converged image above a floor, local scale defined,
eroded 3 px). One value per render per statistic.

Python API: ``ensemble_stats(paths) -> {stat: [per-render values]}``; ``residuals(stack)``.
Command line (venv python, -I, numpy + scipy only; see the README):

    look_metric.py stats  --out stats.json  NAME=GLOB [NAME=GLOB ...]
    look_metric.py judge  --reference GLOB_SMALLPAINT --candidate GLOB [--thresholds results.json]
    look_metric.py viz    --out PNG  GLOB   (residual, orientation field, edge field of render 0)
"""

from __future__ import annotations

import argparse
import glob
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))  # python -I drops the script directory
from scipy import ndimage as ndi  # noqa: E402

REC709 = np.array([0.2126, 0.7152, 0.0722])
SCALE_SIGMA = 12.0  # px, local-scale normalisation of the residual
PRESMOOTH = 1.0  # px, Gaussian before the structure tensor of the residual
EDGE_SIGMA = 2.0  # px, Gaussian before the structure tensor of the converged image
TILE = 40  # px, structure-tensor tile
ACF_TILE = 64  # px, autocorrelation tile
ACF_SIGMA = 2.0  # px, smoothing before the autocorrelation moments
ACF_RADIUS = 12  # px, lags used for the correlation-length moments
MAX_LAG = 16  # lags used for the integral correlation lengths
ERODE = 3
FLOOR = (
    0.05  # a pixel counts when its local residual scale is above this fraction of the median scale
)
CLIP = 3.0  # winsorise the normalised residual (fireflies are white and would hide the structure)
MIN_COVER = 0.5  # fraction of a tile inside the mask for the tile to count
EDGE_COH_MIN = 0.5  # image-structure coherence a tile needs to count for the alignment
HIST_BINS = 12  # orientation histogram bins over 180 degrees

STAT_NAMES = (
    "rho_row",
    "rho_col",
    "aniso",
    "log_ratio",
    "L_row",
    "L_col",
    "coh_mean",
    "orient_R",
    "horiz_frac",
    "orient_entropy",
    "len_major",
    "len_minor",
    "elong",
    "acf_axis_R",
    "edge_align",
)


def luminance(a: np.ndarray) -> np.ndarray:
    return (a[..., :3] * REC709).sum(-1).astype(np.float64)


def load_stack(paths) -> np.ndarray:
    return np.stack([luminance(np.load(p)) for p in sorted(paths)])


def residuals(stack: np.ndarray):
    """(r, mean) with r_i = x_i - mean_{j != i} x_j, normalised by the local scale; plus the
    mask."""
    n = stack.shape[0]
    total = stack.sum(0)
    mean = total / n
    raw = np.stack([stack[i] - (total - stack[i]) / (n - 1) for i in range(n)])
    scale = np.sqrt(ndi.gaussian_filter(np.mean(raw**2, 0), SCALE_SIGMA))
    ok = (scale > FLOOR * np.median(scale[scale > 0])) & (mean > 0)
    mask = ndi.binary_erosion(ok, iterations=ERODE)
    r = np.clip(raw / np.where(scale > 0, scale, 1.0), -CLIP, CLIP)
    return r, mean, mask


def _lag_corr(r, mask, axis, k):
    a = np.take(r, range(0, r.shape[axis] - k), axis=axis)
    b = np.take(r, range(k, r.shape[axis]), axis=axis)
    ma = np.take(mask, range(0, r.shape[axis] - k), axis=axis)
    mb = np.take(mask, range(k, r.shape[axis]), axis=axis)
    m = ma & mb
    if m.sum() < 100:
        return np.nan
    a, b = a[m], b[m]
    return float((a * b).sum() / np.sqrt((a * a).sum() * (b * b).sum()))


def _tensor(img, sigma, mask, tile):
    """Per-tile structure tensor sums of img. Returns dict of arrays over tiles (nan where not
    valid)."""
    g = ndi.gaussian_filter(img, sigma)
    gy, gx = np.gradient(g)
    H, W = img.shape
    ty, tx = H // tile, W // tile
    out = {k: np.full((ty, tx), np.nan) for k in ("jxx", "jyy", "jxy")}
    for i in range(ty):
        for j in range(tx):
            sl = (slice(i * tile, (i + 1) * tile), slice(j * tile, (j + 1) * tile))
            m = mask[sl]
            if m.mean() < MIN_COVER:
                continue
            x, y = gx[sl][m], gy[sl][m]
            out["jxx"][i, j] = (x * x).mean()
            out["jyy"][i, j] = (y * y).mean()
            out["jxy"][i, j] = (x * y).mean()
    jxx, jyy, jxy = out["jxx"], out["jyy"], out["jxy"]
    tr = jxx + jyy
    coh = np.sqrt((jxx - jyy) ** 2 + 4 * jxy**2) / np.where(tr > 0, tr, np.nan)
    # Gradient direction theta_g; the stripe (structure) direction is theta_g + 90 degrees.
    theta_g = 0.5 * np.arctan2(2 * jxy, jxx - jyy)
    phi = theta_g + np.pi / 2
    phi = (phi + np.pi / 2) % np.pi - np.pi / 2  # (-90, 90], 0 = along the rows
    return coh, phi


def _acf_moments(r, mask):
    """Median over tiles of the correlation-length moments of the 2-D autocorrelation of r."""
    r = ndi.gaussian_filter(
        r * mask, ACF_SIGMA
    )  # matched smoothing: long weak structure rises above the floor
    H, W = r.shape
    R = ACF_RADIUS
    ys, xs = np.mgrid[-R : R + 1, -R : R + 1]
    major, minor, ang, wts = [], [], [], []
    for i in range(H // ACF_TILE):
        for j in range(W // ACF_TILE):
            sl = (slice(i * ACF_TILE, (i + 1) * ACF_TILE), slice(j * ACF_TILE, (j + 1) * ACF_TILE))
            m = mask[sl].astype(float)
            if m.mean() < MIN_COVER:
                continue
            t = r[sl] * m
            t = t - (t.sum() / m.sum()) * m
            P = 2 * ACF_TILE
            F = np.fft.rfft2(t, (P, P))
            Fm = np.fft.rfft2(m, (P, P))
            ac = np.fft.fftshift(np.fft.irfft2(F * np.conj(F), (P, P)))
            cn = np.fft.fftshift(np.fft.irfft2(Fm * np.conj(Fm), (P, P)))
            c = P // 2
            ac = ac[c - R : c + R + 1, c - R : c + R + 1]
            cn = np.maximum(cn[c - R : c + R + 1, c - R : c + R + 1], 1.0)
            rho = (ac / cn) / (ac[R, R] / cn[R, R])
            # lags above the noise floor of a correlation estimate (3 sigma = 3 / sqrt(n pixels))
            # and
            # connected to the origin; the rest of the window is noise and would dominate the
            # moments
            floor = 3.0 / np.sqrt(
                max(m.sum() / (4 * np.pi * ACF_SIGMA**2), 1.0)
            )  # n_eff after the smoothing
            lab, _ = ndi.label(rho > floor)
            w = np.where(lab == lab[R, R], rho, 0.0) if lab[R, R] > 0 else np.zeros_like(rho)
            w[R, R] = 1.0
            s = w.sum()
            sxx, syy, sxy = (
                (w * xs * xs).sum() / s,
                (w * ys * ys).sum() / s,
                (w * xs * ys).sum() / s,
            )
            tr, det = sxx + syy, sxx * syy - sxy**2
            disc = np.sqrt(max(tr * tr / 4 - det, 0.0))
            l1, l2 = tr / 2 + disc, max(tr / 2 - disc, 0.0)
            major.append(2 * np.sqrt(l1))
            minor.append(2 * np.sqrt(l2))
            ang.append(0.5 * np.arctan2(2 * sxy, sxx - syy))
            wts.append(1.0)
    if not major:
        return np.nan, np.nan, np.nan
    ang = np.array(ang)
    axis_R = float(np.abs(np.mean(np.exp(2j * ang))))
    return float(np.median(major)), float(np.median(minor)), axis_R


def render_stats(r, mean, mask, edge_phi, edge_coh):
    """Statistics of one normalised residual r (H, W) over the mask."""
    rm = r - r[mask].mean()
    rho_row = _lag_corr(rm, mask, 1, 1)
    rho_col = _lag_corr(rm, mask, 0, 1)

    def excess(axis):
        # sum of the autocorrelation over lags 2..MAX_LAG: zero for white noise, the streak length
        # for streaks
        return float(np.nansum([_lag_corr(rm, mask, axis, k) for k in range(2, MAX_LAG + 1)]))

    L_row, L_col = excess(1), excess(0)
    coh, phi = _tensor(rm, PRESMOOTH, mask, TILE)
    ok = np.isfinite(coh)
    w = coh[ok]
    p = phi[ok]
    orient_R = float(np.abs((w * np.exp(2j * p)).sum()) / w.sum())
    horiz = float(w[np.abs(p) < np.deg2rad(15)].sum() / w.sum())
    hist, _ = np.histogram(p, bins=HIST_BINS, range=(-np.pi / 2, np.pi / 2), weights=w)
    q = hist / hist.sum()
    ent = float(-(q[q > 0] * np.log(q[q > 0])).sum() / np.log(HIST_BINS))
    major, minor, axis_R = _acf_moments(rm, mask)
    sel = ok & np.isfinite(edge_coh) & (edge_coh > EDGE_COH_MIN)
    if sel.sum() >= 3:
        wa = coh[sel]
        edge_align = float((wa * np.cos(2 * (phi[sel] - edge_phi[sel]))).sum() / wa.sum())
    else:
        edge_align = np.nan
    return {
        "rho_row": rho_row,
        "rho_col": rho_col,
        "aniso": L_row - L_col,
        "log_ratio": float(np.log(max(rho_row, 1e-3) / max(rho_col, 1e-3))),
        "L_row": L_row,
        "L_col": L_col,
        "coh_mean": float(np.nanmean(coh)),
        "orient_R": orient_R,
        "horiz_frac": horiz,
        "orient_entropy": ent,
        "len_major": major,
        "len_minor": minor,
        "elong": major / max(minor, 1e-9),
        "acf_axis_R": axis_R,
        "edge_align": edge_align,
        "hist": [float(v) for v in q],
    }


def geometry_image(paths) -> np.ndarray:
    """Converged luminance of a render ensemble (the mean), used as the geometry reference of
    edge_align."""
    return load_stack(paths).mean(0)


def ensemble_stats(paths, geometry=None):
    """Per-render statistics of an ensemble. ``geometry`` is the luminance image whose gradient
    field
    (relative brightness, i.e. shading and edges) the residual's orientation is compared with: pass
    the
    converged Cycles image of the scene so every class is compared with the same surfaces. Default:
    the
    ensemble's own mean, which for bounce = smallpaint is itself a stroke image and so a weaker
    reference."""
    stack = load_stack(paths)
    r, mean, mask = residuals(stack)
    g = mean if geometry is None else geometry
    ecoh, ephi = _tensor(g / np.maximum(ndi.gaussian_filter(g, 8), 1e-6), EDGE_SIGMA, mask, TILE)
    rows = [render_stats(r[i], mean, mask, ephi, ecoh) for i in range(len(r))]
    out = {k: [row[k] for row in rows] for k in STAT_NAMES}
    out["hist"] = [row["hist"] for row in rows]
    out["mask_fraction"] = float(mask.mean())
    return out


def _expand(g):
    return sorted(glob.glob(g))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("stats")
    a.add_argument("--out", type=Path, required=True)
    a.add_argument("groups", nargs="+")
    a.add_argument("--geometry", help="glob of a converged Cycles ensemble of the same scene")
    j = sub.add_parser("judge")
    j.add_argument("--reference", required=True)
    j.add_argument("--candidate", required=True)
    j.add_argument(
        "--geometry", help="glob of a converged (Cycles) ensemble of the same scene for edge_align"
    )
    v = sub.add_parser("viz")
    v.add_argument("--out", type=Path, required=True)
    v.add_argument("glob")
    args = ap.parse_args(argv)
    if args.cmd == "stats":
        res = {}
        for g in args.groups:
            name, pat = g.split("=", 1)
            res[name] = ensemble_stats(
                _expand(pat), geometry_image(_expand(args.geometry)) if args.geometry else None
            )
            print(
                name, {k: round(float(np.nanmean(res[name][k])), 3) for k in STAT_NAMES}, flush=True
            )
        args.out.write_text(json.dumps(res, indent=1))
    elif args.cmd == "judge":
        from judge import judge  # noqa: PLC0415

        sys.exit(judge(args))
    else:
        from viz import visualise  # noqa: PLC0415

        visualise(args.glob, args.out)


if __name__ == "__main__":
    main()
