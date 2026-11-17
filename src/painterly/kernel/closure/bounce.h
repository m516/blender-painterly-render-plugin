/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#pragma once

/* The three bounces of the path: spiral diffuse (SPEC §4), mirror and Snell-only glass (SPEC §6).
 * Every function is a pure function of its arguments. The caller passes in the sequence counter K
 * (SPEC §2) and the indices of the stateless RNG, so nothing is stored between calls.
 *
 * The arithmetic keeps smallpaint's operand order and parenthesization (trace(),
 * smallpaint_painterly.cpp:189-239), so the results are bit-identical to the oracle. Never
 * "simplify" these expressions: a reordered sum or product changes the last bit. */

#include <algorithm>
#include <cmath>
#include <cstdint>

#include "painterly/kernel/globals.h"
#include "painterly/kernel/sample/sampler.h"
#include "painterly/kernel/smallpaint.h"
#include "painterly/util/math_double3.h"

CCL_NAMESPACE_BEGIN

/* SPEC §4. ray->o is already the hit point. Advances *K by one, and the increment comes before the
 * draw (smallpaint_painterly.cpp:203-205). Writes the new unnormalized direction into ray->d and
 * returns cost = dot(d, N). The cost uses the unnormalized d (smallpaint_painterly.cpp:206).
 * A zero d stays zero, and its cost is 0 (SPEC §4, zero-length d). */
ccl_device_inline double painterly_diffuse_bounce(const KernelPainterlyIntegrator &p,
                                                  double3 N,
                                                  uint64_t *K,
                                                  int row,
                                                  int col,
                                                  int pass,
                                                  int depth,
                                                  PainterlyRay *ray)
{
  *K += 1;
  const double u1 = painterly_vdc(*K);
  /* Both spiral dimensions use u (SPEC §2), so u2 = u1 unless u2_mode is independent. */
  const double u2 = (p.u2_mode == U2_SAME) ?
                        u1 :
                        painterly_rng_unit(
                            p.seed, PURPOSE_U2, uint(depth), uint(row), uint(col), uint(pass));

  /* hemisphere() (smallpaint_painterly.cpp:183-187). The angle is 2 pi u2 (SPEC §4), with
   * smallpaint's PI. */
  const double r = std::sqrt(1.0 - u1 * u1);
  const double phi = 2 * SMALLPAINT_PI * u2;
  const double3 s = make_double3(std::cos(phi) * r, std::sin(phi) * r, u1);

  /* d = N + F s (smallpaint_painterly.cpp:205). The spiral is not rotated into N's frame
   * (SPEC §4). */
  double3 d = N + transform_direction_3x3(p.spiral_frame, s);
  /* Normalization blend (SPEC §4). For alpha = 0, pow(|d|, -0) = 1 exactly, so d is unchanged.
   * Zero-length d (SPEC §4): d = 0 stays 0 and pow is not evaluated, because 0 * |0|^-alpha is
   * 0 * inf = NaN for alpha > 0. The cost is then dot(0, N) = 0. d = 0 needs F s = -N exactly,
   * for example u1 = u2 = 0 at K = 0 mod 2^23 (SPEC §2) on a surface with N = -F (1, 0, 0).
   * -0.0 == 0, so a signed zero component counts as zero. */
  /* For alpha = 0 the factor is pow(|d|, -0) = 1 exactly for every |d| (C11 F.10.4.4), and d * 1
   * is d bit for bit, so the blend is skipped: the default alpha then costs no pow() and no len()
   * per diffuse bounce (docs/research/R2-render-performance.md). */
  if (p.alpha != 0.0 && (d.x != 0.0 || d.y != 0.0 || d.z != 0.0)) {
    d = d * std::pow(len(d), -p.alpha);
  }

  ray->d = d;
  return dot(d, N);
}

/* SPEC §4, Cycles-consistent bounce: base(pixel), the pixel's index within its chain for the pass,
 * times max_depth, plus the chain's K0. width and height are the image size, used by CHAIN_IMAGE
 * only (its index runs over the whole image, SPEC §4). The lane index is col / lane_length and
 * j0 = lane_length * lane index, as in SPEC §3; the row chain is lane 0 of its row. */
ccl_device_inline uint64_t painterly_bounce_base(
    const KernelPainterlyIntegrator &p, int width, int height, int row, int col, int pass)
{
  const uint64_t max_depth = uint64_t(p.max_depth);
  if (p.chain == CHAIN_IMAGE) {
    /* SPEC §4: ((pass * H + row) * W + col) * max_depth; the image chain has K0 = 0 (SPEC §3). */
    return ((uint64_t(pass) * uint64_t(height) + uint64_t(row)) * uint64_t(width) +
            uint64_t(col)) *
           max_depth;
  }
  /* The row chain is lane 0, so its lane_in_row is 0 and j0 = 0 (lane_length only matters for
   * CHAIN_LANE). */
  const int lane_in_row = (p.chain == CHAIN_LANE) ? col / p.lane_length : 0;
  const int j0 = lane_in_row * p.lane_length;
  return painterly_chain_start(p, row, lane_in_row, pass) + uint64_t(col - j0) * max_depth;
}

/* The fractional part, x - floor(x), for x >= 0 (SPEC §4, frac()). */
ccl_device_inline double painterly_frac(double x)
{
  return x - std::floor(x);
}

/* SPEC §4, Cycles-consistent bounce (bounce = cycles). base is painterly_bounce_base of the pixel.
 * Advances *K by one, as smallpaint's draw does, but the draw index k_f = base + depth + 1 ignores
 * *K, so the direction depends only on the pixel, the pass and the depth (a fixed stride). The two
 * Cranley-Patterson shifts a_0, a_1 are rng_unit(seed, PURPOSE_BOUNCE_SHIFT, depth, dimension, 0,
 * pass), so one value is shared by every pixel of the pass. The direction is uniform on the whole
 * sphere, z = 2 u1 - 1, where 2 and 1 map [0, 1) affinely onto [-1, 1). The sphere is the
 * definition of the uniform distribution on it, not a tuned shape. d = N + F s is not normalized
 * (SPEC §4), and cost = 1, so the bounce's weight is the albedo. When d = 0, d is set to N and the
 * cost is 0 (SPEC §4). */
ccl_device_inline double painterly_cycles_bounce(const KernelPainterlyIntegrator &p,
                                                 double3 N,
                                                 uint64_t *K,
                                                 uint64_t base,
                                                 int pass,
                                                 int depth,
                                                 PainterlyRay *ray)
{
  *K += 1;
  const uint64_t k_f = base + uint64_t(depth) + 1;
  const double x = painterly_vdc(k_f);
  const double a0 = painterly_rng_unit(
      p.seed, PURPOSE_BOUNCE_SHIFT, uint(depth), 0u, 0u, uint(pass));
  const double a1 = painterly_rng_unit(
      p.seed, PURPOSE_BOUNCE_SHIFT, uint(depth), 1u, 0u, uint(pass));
  const double u1 = painterly_frac(x + a0);
  const double u2 = painterly_frac(x + a1);

  /* Uniform on the sphere (SPEC §4): z = 2 u1 - 1, the azimuth 2 pi u2 with smallpaint's PI. */
  const double z = 2.0 * u1 - 1.0;
  const double r = std::sqrt(std::max(0.0, 1.0 - z * z));
  const double phi = 2 * SMALLPAINT_PI * u2;
  const double3 s = make_double3(std::cos(phi) * r, std::sin(phi) * r, z);

  double3 d = N + transform_direction_3x3(p.spiral_frame, s);
  /* Zero-length d (SPEC §4): the direction is N and the weight is 0, so no pow is evaluated. */
  if (d.x == 0.0 && d.y == 0.0 && d.z == 0.0) {
    ray->d = N;
    return 0.0;
  }
  ray->d = d;
  return 1.0;
}

/* smallpaint_painterly.cpp:214-220 (SPEC §6). d <- normalize(d - N (2 cost)), with cost = dot(d,
 * N) and normalize as smallpaint's norm(). The factor 2 is the reflection coefficient. The origin
 * is unchanged. */
ccl_device_inline void painterly_mirror_bounce(double3 N, PainterlyRay *ray)
{
  const double cost = dot(ray->d, N);
  ray->d = normalize(ray->d - N * (cost * 2));
}

/* smallpaint_painterly.cpp:222-238 (SPEC §6). ior is the index of the medium (smallpaint's
 * refr_index). When dot(N, d) > 0 the ray leaves the medium: N is flipped and n is inverted. Then
 * n is inverted again, unconditionally. The two inversions are applied in this order, because 1 /
 * (1 / x) is not always x in float64. Returns false on total internal reflection: the path ends
 * and ray is unchanged. The incoming d may be unnormalized (SPEC §6). The caller passes the
 * unflipped normal, since the glass lobe is never two-sided (SPEC §6). */
ccl_device_inline bool painterly_glass_bounce(double3 N, double ior, PainterlyRay *ray)
{
  double n = ior;
  if (dot(N, ray->d) > 0) {
    N = N * -1.0;
    n = 1.0 / n;
  }
  n = 1.0 / n;

  const double cost1 = dot(N, ray->d) * -1.0;
  const double cost2 = 1.0 - n * n * (1.0 - cost1 * cost1);
  if (cost2 > 0) {
    ray->d = (ray->d * n) + (N * (n * cost1 - std::sqrt(cost2)));
    ray->d = normalize(ray->d);
    return true;
  }
  return false;
}

CCL_NAMESPACE_END
