/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#pragma once

/* Lobe selection for a hit (SPEC §6). A material with several lobes picks one per hit. The choice
 * uses only the stateless RNG, never the sequence counter K (SPEC §2). Every function is a pure
 * function of its arguments. */

#include "painterly/kernel/globals.h"
#include "painterly/kernel/sample/sampler.h"
#include "painterly/kernel/types.h"
#include "painterly/util/math_double3.h"

CCL_NAMESPACE_BEGIN

/* Rec.709 luma coefficients: Y = 0.2126 R + 0.7152 G + 0.0722 B (ITU-R BT.709). They define
 * luminance, so they are not tuning values. SPEC §6. */
constexpr double PAINTERLY_LUMA_RED = 0.2126;
constexpr double PAINTERLY_LUMA_GREEN = 0.7152;
constexpr double PAINTERLY_LUMA_BLUE = 0.0722;

/* Rec.709 luminance of a lobe weight (SPEC §6). */
ccl_device_inline double painterly_luminance(const double3 w)
{
  return w.x * PAINTERLY_LUMA_RED + w.y * PAINTERLY_LUMA_GREEN + w.z * PAINTERLY_LUMA_BLUE;
}

/* Cycles' closure sample weight (kernel/closure/alloc.h:55-62, closure_sample_weight): the channel
 * mean of the non-negative weight, max(w, 0) per channel, divided by the channel count. SPEC §6,
 * bounce = cycles (ruling R5). It does not depend on the working colour space. */
constexpr double PAINTERLY_CHANNEL_COUNT = 3.0;

ccl_device_inline double painterly_lobe_sample_weight(const double3 w)
{
  const double x = (w.x > 0.0) ? w.x : 0.0;
  const double y = (w.y > 0.0) ? w.y : 0.0;
  const double z = (w.z > 0.0) ? w.z : 0.0;
  return (x + y + z) / PAINTERLY_CHANNEL_COUNT;
}

/* The selection weight s(w) of SPEC §6: the Rec.709 luma in bounce = smallpaint (v1.0 behaviour),
 * the closure sample weight in bounce = cycles. */
ccl_device_inline double painterly_select_weight(const int bounce, const double3 w)
{
  return (bounce == BOUNCE_CYCLES) ? painterly_lobe_sample_weight(w) : painterly_luminance(w);
}

/* The selection weight of lobe k (SPEC §6, "Lobe selection"). With `select_weights` (the node
 * material's per-closure sample weights, collect.h) and bounce = cycles, it is the closure's
 * sample_weight, as Cycles selects closures; otherwise it is painterly_select_weight of the lobe's
 * weight, bit for bit the v1.0 and constant-material arithmetic. */
ccl_device_inline double painterly_lobe_select_weight(const int bounce,
                                                      const KernelPainterlyLobe &lobe,
                                                      const double *select_weights,
                                                      const int k)
{
  if (select_weights != nullptr && bounce == BOUNCE_CYCLES) {
    return select_weights[k];
  }
  return painterly_select_weight(bounce, lobe.weight);
}

/* The outcome of one lobe selection (SPEC §6): the chosen lobe with its weight already divided
 * by p, the index of the lobe in the hit's list, and the selection probability p_k. */
struct PainterlyLobeChoice {
  KernelPainterlyLobe lobe; /* lobe.weight = w_k / p_k */
  int index;                /* k, the position of the chosen lobe in `lobes` */
  double p;                 /* p_k, the selection probability (1 for one lobe) */
};

/* SPEC §6. One lobe: returned unchanged, with p = 1 and no RNG draw, so it is bit-exact. Several
 * lobes: lobe k is chosen with probability p_k = s(w_k) / sum_j s(w_j), where s is the Rec.709
 * luma in bounce = smallpaint and the closure sample weight in bounce = cycles (SPEC §6), from u =
 * rng_unit(seed, PURPOSE_CLOSURE, depth, row, col, pass). When every s is 0 the choice is uniform.
 * The returned weight is w_k / p_k. `lobes` is the hit's lobe list, `num_lobes` >= 1: a constant
 * material's (kg->lobes + lobe_offset) or a node material's, from the SVM at the hit
 * (painterly/kernel/integrator/path.h). kg is read for the seed and for the bounce knob.
 * `depth` is the vertex index of the hit: the non-transparent depth plus the transparent depth in
 * bounce = cycles (SPEC §6), which is the non-transparent depth in smallpaint mode.
 * `select_weights` (default nullptr) gives the node material's closure sample weights, used as
 * s_k in bounce = cycles only (painterly_lobe_select_weight). */
ccl_device_inline PainterlyLobeChoice painterly_choose_lobe(PainterlyGlobals kg,
                                                            const KernelPainterlyLobe *lobes,
                                                            const int num_lobes,
                                                            int row,
                                                            int col,
                                                            int pass,
                                                            int depth,
                                                            const double *select_weights = nullptr)
{
  if (num_lobes == 1) {
    return PainterlyLobeChoice{lobes[0], 0, 1.0};
  }

  /* The total is summed in lobe order, and the cumulative sums below use the same order, so the
   * final cumulative sum equals the total bit for bit. */
  const int bounce = kg->data->integrator.bounce;
  double total = 0.0;
  for (int k = 0; k < num_lobes; k++) {
    total = total + painterly_lobe_select_weight(bounce, lobes[k], select_weights, k);
  }

  const uint seed = kg->data->integrator.seed;
  const double u = painterly_rng_unit(
      seed, PURPOSE_CLOSURE, uint(depth), uint(row), uint(col), uint(pass));

  KernelPainterlyLobe chosen;
  int index;
  double p;
  if (total == 0.0) {
    /* Uniform choice. u < 1 (SPEC §2), so floor(u * N) lies in [0, N). */
    index = int(u * num_lobes);
    chosen = lobes[index];
    p = 1.0 / num_lobes;
  }
  else {
    /* u < 1 and the rounding of u * total is monotonic, so x < total: the search below always
     * stops at some lobe k with lum(w_k) > 0. */
    const double x = u * total;
    int k = num_lobes - 1;
    double cumulative = 0.0;
    for (int i = 0; i < num_lobes; i++) {
      cumulative = cumulative + painterly_lobe_select_weight(bounce, lobes[i], select_weights, i);
      if (x < cumulative) {
        k = i;
        break;
      }
    }
    index = k;
    chosen = lobes[k];
    p = painterly_lobe_select_weight(bounce, chosen, select_weights, k) / total;
  }

  chosen.weight = chosen.weight / p;
  return PainterlyLobeChoice{chosen, index, p};
}

/* painterly_choose_lobe without the index and the probability: the lobe with its weight w_k / p_k
 * (SPEC §6). Callers that need the closure of the chosen lobe use painterly_choose_lobe. */
ccl_device_inline KernelPainterlyLobe painterly_select_lobe(PainterlyGlobals kg,
                                                            const KernelPainterlyLobe *lobes,
                                                            const int num_lobes,
                                                            int row,
                                                            int col,
                                                            int pass,
                                                            int depth)
{
  return painterly_choose_lobe(kg, lobes, num_lobes, row, col, pass, depth).lobe;
}

CCL_NAMESPACE_END
