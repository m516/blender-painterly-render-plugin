/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#pragma once

/* The sequence counter K, the stateless random numbers and the chain starts (SPEC §2, §3).
 * Every function is a pure function of its arguments. Nothing is stored between calls, so lanes,
 * rows and passes can be evaluated in any order and on any thread. */

#include <cmath>
#include <cstdint>

#include "painterly/kernel/types.h"
#include "util/hash.h"

CCL_NAMESPACE_BEGIN

/* SPEC §2. vdc(K) depends only on K mod 2^PAINTERLY_VDC_BITS: 2^23 is the period of smallpaint's
 * incremental Halton::next() in IEEE double (smallpaint_painterly.cpp:147-169). */
constexpr int PAINTERLY_VDC_BITS = 23;
/* SPEC §3. K0 is the low 22 bits of a hash. A chain that consumes fewer than 2^22 draws never
 * reaches the 2^23 wrap. */
constexpr int PAINTERLY_K0_BITS = 22;
/* 2^-23 is the mathematical definition of the van der Corput scale. bitrev23 is an integer in
 * [0, 2^23), so bitrev23 * 2^-23 lies in [0, 1). */
constexpr double PAINTERLY_VDC_SCALE = 0x1p-23;
/* 2^-32 is the mathematical definition of the u32 scale: it maps [0, 2^32) onto [0, 1) (SPEC §2).
 */
constexpr double PAINTERLY_RNG_U32_SCALE = 0x1p-32;

/* Reverse the low PAINTERLY_VDC_BITS bits of k. Bit i of k moves to bit (PAINTERLY_VDC_BITS - 1 -
 * i). Bits above PAINTERLY_VDC_BITS are ignored. SPEC §2. */
ccl_device_inline uint painterly_bitrev23(uint k)
{
  /* Reverse all 32 bits by swapping adjacent bits, then pairs, nibbles, bytes and half-words (the
   * standard divide-and-conquer bit reversal), so bit i moves to bit 31 - i. The shift by
   * 32 - PAINTERLY_VDC_BITS then puts bit i at PAINTERLY_VDC_BITS - 1 - i and drops the bits that
   * came from above PAINTERLY_VDC_BITS. The same integer as one bit per loop step, in 5 steps
   * instead of 23 (docs/research/R2-render-performance.md). test_sampler.cpp checks painterly_vdc,
   * and so this, against smallpaint's Halton::next() bit for bit for every K in [1, 2^23). */
  uint r = k;
  r = ((r >> 1) & 0x55555555u) | ((r & 0x55555555u) << 1);
  r = ((r >> 2) & 0x33333333u) | ((r & 0x33333333u) << 2);
  r = ((r >> 4) & 0x0F0F0F0Fu) | ((r & 0x0F0F0F0Fu) << 4);
  r = ((r >> 8) & 0x00FF00FFu) | ((r & 0x00FF00FFu) << 8);
  r = (r >> 16) | (r << 16);
  return r >> (32 - PAINTERLY_VDC_BITS);
}

/* vdc(K) = bitrev23(K mod 2^23) * 2^-23; exact in double. SPEC §2. */
ccl_device_inline double painterly_vdc(uint64_t K)
{
  const uint64_t period_mask = (uint64_t(1) << PAINTERLY_VDC_BITS) - 1;
  return double(painterly_bitrev23(uint(K & period_mask))) * PAINTERLY_VDC_SCALE;
}

/* SPEC §2: rng_u32(seed, purpose, depth, a, b, c) = hash_uint4(hash_uint3(seed, purpose, depth),
 * a, b, c), with Cycles' hash functions (util/hash.h, vendored verbatim). */
ccl_device_inline uint
painterly_rng_u32(uint seed, uint purpose, uint depth, uint a, uint b, uint c)
{
  return hash_uint4(hash_uint3(seed, purpose, depth), a, b, c);
}

/* SPEC §2: rng_unit = (double)rng_u32 * 2^-32, in [0, 1). Evaluated in double, because in float32
 * the top 128 values round to 1.0. */
ccl_device_inline double painterly_rng_unit(
    uint seed, uint purpose, uint depth, uint a, uint b, uint c)
{
  return double(painterly_rng_u32(seed, purpose, depth, a, b, c)) * PAINTERLY_RNG_U32_SCALE;
}

/* SPEC §2: rng_signed = 2 * rng_unit - 1, in [-1, 1). The 2 and the 1 map [0, 1) affinely onto
 * [-1, 1). */
ccl_device_inline double painterly_rng_signed(
    uint seed, uint purpose, uint depth, uint a, uint b, uint c)
{
  return 2.0 * painterly_rng_unit(seed, purpose, depth, a, b, c) - 1.0;
}

/* The fractional part, x - floor(x), for x >= 0 (SPEC §4, frac()). */
ccl_device_inline double painterly_frac(double x)
{
  return x - std::floor(x);
}

/* SPEC §4, cycles-mode draw (bounce = cycles, and every lobe sampled in that mode): u_i =
 * frac(vdc(k_f)
 * + a_i), where a_i = rng_unit(seed, PURPOSE_BOUNCE_SHIFT, depth, i, 0, pass) is the per-pass
 * Cranley-Patterson shift of dimension i (i = 0, 1, 2). k_f = base + depth + 1 is the draw index
 * of the pixel's chain (painterly_bounce_base). One shift per dimension: u1 and u2 never share a
 * shift (experiment R1). The diffuse bounce and the glossy lobes both call this, so there is one
 * implementation. */
ccl_device_inline double painterly_cycles_uniform(
    const KernelPainterlyIntegrator &p, uint64_t k_f, int pass, int depth, uint dimension)
{
  const double x = painterly_vdc(k_f);
  const double a = painterly_rng_unit(
      p.seed, PURPOSE_BOUNCE_SHIFT, uint(depth), dimension, 0u, uint(pass));
  return painterly_frac(x + a);
}

/* K0 of the chain that starts at (row, lane_in_row, pass), after the phase lock (SPEC §3, §8).
 *   CHAIN_ROW:   K0 = rng_u32(seed, PURPOSE_LANE_K0, 0, row, 0, pass) mod 2^22.
 *   CHAIN_LANE:  K0 = rng_u32(seed, PURPOSE_LANE_K0, 0, row, lane_in_row, pass) mod 2^22.
 *   Then K0 &= ~((1 << q) - 1) with q = k0_phase_lock_bits, in the range 0 to PAINTERLY_K0_BITS.
 * A row chain is lane 0 of its row, so CHAIN_ROW ignores lane_in_row and uses the lane-0 hash.
 * CHAIN_IMAGE has no per-pass start: K starts at 0 for the whole render and is never reset (SPEC
 * §3). It returns 0, the render-start value. The caller must not reset K between passes. */
ccl_device_inline uint64_t painterly_chain_start(const KernelPainterlyIntegrator &p,
                                                 int row,
                                                 int lane_in_row,
                                                 int pass)
{
  if (p.chain == CHAIN_IMAGE) {
    return 0;
  }
  const uint lane = (p.chain == CHAIN_ROW) ? 0u : uint(lane_in_row);
  const uint hash = painterly_rng_u32(p.seed, PURPOSE_LANE_K0, 0, uint(row), lane, uint(pass));
  const uint k0_mask = (1u << PAINTERLY_K0_BITS) - 1u;
  const uint phase_lock_mask = (1u << p.k0_phase_lock_bits) - 1u;
  return uint64_t((hash & k0_mask) & ~phase_lock_mask);
}

CCL_NAMESPACE_END
