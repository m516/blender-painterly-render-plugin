# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Predict Painterly's window means from SPEC §4-§6 and trace the ghost-sphere hits (experiment
020).

    PYTHONPATH=<checkout>/analysis <checkout>/.venv/bin/python -P -s trace_spot.py <out_dir>

This is an independent numerical model of one diffuse bounce from the plane into a ghost light,
written from the
SPEC and the core's formulas (src/painterly/kernel/geom/analytic.h, kernel/light/spot.h,
kernel/closure/bounce.h),
not a call into the core. For every pixel centre of the measurement window it estimates

    pred(o) = albedo · E[ cost · 1{hit} · P · f ]

over the bounce directions of one diffuse bounce, where f is the spot cone falloff at normalize(P -
c) (SPEC §5) for
spots and 1 for points, and cost = 1 + s_z for bounce = smallpaint (cost = dot(d, N) on the
unnormalized d) or
cost = 1 for bounce = cycles. Hit tests use the ghost quadratic on the unnormalized d (SPEC §5, eps
= 1e-4).

The emission of a hit is the light's Blender-unit radiance (SPEC §6, units = blender): P / (4 π² r²)
for a
normalized sphere (sync/light.py point_radiance_factor), not P. Two counterfactuals are reported for
spots only: the falloff at normalize(o - c) (the direction from the light's
centre to the receiving point) instead of normalize(P - c), and the hit fraction and the fraction of
hits with a
non-zero falloff. The spiral frame is the camera frame of the Blender default (M_s->cam, SPEC §1)
with the
camera at rotation 0, so F maps s to (s_y, -s_x, s_z). smallpaint's u2 equals u1 (SPEC §2, U2_SAME).
The output is written to <out_dir>/trace.json.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import exp_config as cfg  # noqa: E402

EPS = 1e-4
ALBEDO = cfg.ALBEDO
SAMPLES_PER_PIXEL = 4000
SEED = 20260717
SPOT_AXIS_TARGET = np.array(cfg.SPOT_TARGET, dtype=float)
NORMAL = np.array([0.0, 0.0, 1.0])
M_S_TO_CAM = np.array(
    [[0.0, 1.0, 0.0], [-1.0, 0.0, 0.0], [0.0, 0.0, 1.0]]
)  # columns (0,-1,0), (1,0,0), (0,0,1)


def ghost_hits(
    o: np.ndarray, d: np.ndarray, c: np.ndarray, r: float
) -> tuple[np.ndarray, np.ndarray]:
    """smallpaint's ghost quadratic (SPEC §5): returns (t, hit) for rays o + t d, d unnormalized."""
    oc = o - c
    b = 2.0 * (d @ oc)
    cc = float(oc @ oc) - r * r
    disc = b * b - 4.0 * cc
    ok = disc >= 0.0
    q = np.sqrt(np.where(ok, disc, 0.0))
    sol1 = -b + q
    sol2 = -b - q
    t = np.where(sol2 > EPS, sol2 / 2.0, np.where(sol1 > EPS, sol1 / 2.0, 0.0))
    t = np.where(ok, t, 0.0)
    return t, t > EPS


def spot_falloff(direction: np.ndarray, axis: np.ndarray) -> np.ndarray:
    """Blender's cone falloff (kernel/light/spot.h, SPEC §5) at unit directions (n, 3)."""
    cos_half = math.cos(cfg.SPOT_SIZE * 0.5)
    cos_angle = direction @ axis
    f = (cos_angle - cos_half) / ((1.0 - cos_half) * cfg.SPOT_BLEND)
    f = np.clip(f, 0.0, 1.0)
    return 3.0 * f * f - 2.0 * f * f * f


def window_points() -> np.ndarray:
    """Plane points (x, y, 0) at the window's pixel centres, from the camera mapping."""
    coords = (
        np.arange(cfg.RESOLUTION) + 0.5
    ) / cfg.RESOLUTION * cfg.ORTHO_SCALE - cfg.ORTHO_SCALE / 2
    xs = coords[(coords >= cfg.WINDOW_X[0]) & (coords <= cfg.WINDOW_X[1])]
    ys = coords[(coords >= cfg.WINDOW_Y[0]) & (coords <= cfg.WINDOW_Y[1])]
    gx, gy = np.meshgrid(xs, ys)
    return np.stack([gx.ravel(), gy.ravel(), np.zeros(gx.size)], axis=1)


def sample_directions(
    rng: np.random.Generator,
    bounce: str,
    n: int,
    frame: np.ndarray = M_S_TO_CAM,
    u2_same: bool = True,
) -> tuple[np.ndarray, np.ndarray]:
    """n bounce directions d = N + F s (unnormalized) and their cost, for one pixel.

    smallpaint: s = (cos φ r, sin φ r, u) with u = u1 and φ = 2π u2; u2 = u1 when u2_same (SPEC §2,
    the default).
    cycles: s uniform on the sphere, z = 2 u1 - 1, φ = 2π u2 with u1 and u2 independent; cost = 1.
    """
    if bounce == "smallpaint":
        u = rng.random(n)
        phi = 2.0 * math.pi * (u if u2_same else rng.random(n))
        s = np.stack(
            [np.cos(phi) * np.sqrt(1.0 - u * u), np.sin(phi) * np.sqrt(1.0 - u * u), u], axis=1
        )
        d = NORMAL + s @ frame.T
        return d, d @ NORMAL
    z = 2.0 * rng.random(n) - 1.0
    phi = 2.0 * math.pi * rng.random(n)
    r = np.sqrt(np.maximum(0.0, 1.0 - z * z))
    s = np.stack([np.cos(phi) * r, np.sin(phi) * r, z], axis=1)
    d = NORMAL + s @ frame.T
    return d, np.ones(n)


def radiance_factor(radius: float) -> float:
    """Blender units (SPEC §6, sync/light.py): P / (4 π² r²) for a normalized sphere light."""
    return 1.0 / (4.0 * math.pi * math.pi * radius * radius)


def predict(
    kind: str,
    radius: float,
    height: float,
    bounce: str,
    rng: np.random.Generator,
    frame: np.ndarray = M_S_TO_CAM,
    u2_same: bool = True,
) -> dict:
    light = np.array([cfg.LIGHT_X, 0.0, height])
    emission = cfg.POWER * radiance_factor(radius)
    axis = None
    if kind == "spot":
        axis = (SPOT_AXIS_TARGET - light) / np.linalg.norm(SPOT_AXIS_TARGET - light)
    pts = window_points()
    values = np.zeros(len(pts))
    values_cf = np.zeros(len(pts))
    hit_total = 0
    falloff_pos = 0
    total = 0
    dsum = 0.0
    for i, o in enumerate(pts):
        d, cost = sample_directions(rng, bounce, SAMPLES_PER_PIXEL, frame, u2_same)
        t, hit = ghost_hits(o, d, light, radius)
        if not hit.any():
            continue
        P = o + t[:, None] * d
        hits = hit.astype(float)
        if kind == "spot":
            normal = P[hit] - light
            normal /= np.linalg.norm(normal, axis=1, keepdims=True)
            f = np.zeros(len(d))
            f[hit] = spot_falloff(normal, axis)
            recv = (o - light) / np.linalg.norm(o - light)
            f_cf = np.zeros(len(d))
            f_cf[hit] = spot_falloff(np.broadcast_to(recv, (int(hit.sum()), 3)), axis)
            values_cf[i] = ALBEDO * np.mean(cost * hits * emission * f_cf)
            falloff_pos += int((f[hit] > 0).sum())
        else:
            f = hits
        values[i] = ALBEDO * np.mean(cost * hits * emission * f)
        hit_total += int(hit.sum())
        total += len(d)
        dsum += float(np.linalg.norm(d[hit], axis=1).sum())
    result = {
        "predicted_window_mean": float(values.mean()),
        "hit_fraction": hit_total / total if total else 0.0,
        "mean_abs_d_of_hits": dsum / max(hit_total, 1),
    }
    if kind == "spot":
        result["predicted_window_mean_falloff_at_receiver_direction"] = float(values_cf.mean())
        result["fraction_of_hits_with_nonzero_falloff"] = falloff_pos / max(hit_total, 1)
    result["emission_radiance"] = emission
    return result


# The frame and u2 variants checked against the renders (smallpaint only; cycles does not use u2 or
# F's
# orientation in distribution).
VARIANTS = {
    "F_camera_u2_same": (M_S_TO_CAM, True),
    "F_identity_u2_same": (np.eye(3), True),
    "F_camera_transposed_u2_same": (M_S_TO_CAM.T, True),
    "F_camera_u2_independent": (M_S_TO_CAM, False),
}


def zero_pixel_fraction(height: float, passes: int, rng: np.random.Generator) -> dict:
    """Painterly's sample of one pixel is `passes` values of u (one per pass, the 64 values of a
    van der Corput run, shifted by a per-pixel offset), with u2 = u1 (SPEC §2). A pixel's output is
    zero iff no
    pass hits the ghost where the falloff is non-zero. Returns the fraction of window pixels with
    zero
    output, from this model, for the spot (the Painterly window has the same pixel set as the
    renders)."""
    light = np.array([cfg.LIGHT_X, 0.0, height])
    axis = (SPOT_AXIS_TARGET - light) / np.linalg.norm(SPOT_AXIS_TARGET - light)
    grid = (np.arange(passes) + 0.5) / passes
    pts = window_points()
    zero = 0
    for o in pts:
        u = (grid + rng.random()) % 1.0
        phi = 2.0 * math.pi * u
        s = np.stack(
            [np.cos(phi) * np.sqrt(1.0 - u * u), np.sin(phi) * np.sqrt(1.0 - u * u), u], axis=1
        )
        d = NORMAL + s @ M_S_TO_CAM.T
        t, hit = ghost_hits(o, d, light, cfg.SPOT_RADIUS)
        f = np.zeros(len(d))
        if hit.any():
            P = o + t[:, None] * d
            normal = P[hit] - light
            normal /= np.linalg.norm(normal, axis=1, keepdims=True)
            f[hit] = spot_falloff(normal, axis)
        zero += int(not (f > 0).any())
    return {"model_zero_pixel_fraction": zero / len(pts), "passes": passes, "pixels": len(pts)}


def unit_direction_check(rng: np.random.Generator) -> dict:
    """The point light of radius 0.1 with the bounce directions normalized to |d| = 1 (a
    counterfactual: the
    ghost quadratic is then the true sphere), for the smallpaint bounce. Shows how much of the ratio
    the
    |d| != 1 displacement of the ghost accounts for."""
    original = sample_directions

    def normalized(rng_, bounce, n, frame=M_S_TO_CAM, u2_same=True):
        d, cost = original(rng_, bounce, n, frame, u2_same)
        return d / np.linalg.norm(d, axis=1, keepdims=True), cost

    globals()["sample_directions"] = normalized
    try:
        out = {}
        for h in cfg.DISTANCES:
            out[f"h{h:g}"] = predict("point", cfg.SPOT_RADIUS, h, "smallpaint", rng)
    finally:
        globals()["sample_directions"] = original
    return out


def main() -> None:
    out_dir = Path(sys.argv[1])
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(SEED)
    report: dict[str, dict] = {}
    for name in cfg.scene_names():
        kind, radius, height = cfg.scene_spec(name)
        if kind == "point" and radius == 0.0:
            # SPEC §6 and sync/light.py: a radius-0 point light has no area factor and is skipped,
            # so no emission.
            report[name] = {
                bounce: {"predicted_window_mean": 0.0, "note": "light skipped (radius 0)"}
                for bounce in cfg.PAINTERLY_BOUNCES
            }
            continue
        report[name] = {
            bounce: predict(kind, radius, height, bounce, rng) for bounce in cfg.PAINTERLY_BOUNCES
        }
        if kind == "spot" or radius == 0.1:
            report[name]["variants_smallpaint"] = {
                label: predict(kind, radius, height, "smallpaint", rng, frame, same)
                for label, (frame, same) in VARIANTS.items()
            }
        print(
            name,
            {b: round(report[name][b]["predicted_window_mean"], 4) for b in cfg.PAINTERLY_BOUNCES},
        )
    report["unit_direction_check"] = unit_direction_check(rng)
    report["zero_pixels"] = {
        f"s_h{h:g}": zero_pixel_fraction(h, cfg.PAINTERLY_PASSES, rng) for h in cfg.DISTANCES
    }
    (out_dir / "trace.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


main()
