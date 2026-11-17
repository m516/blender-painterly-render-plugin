/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#pragma once

/* The world radiance seen by a ray that escapes the scene (SPEC §6). The function is a pure
 * function of its arguments and of the device scene. */

#include "painterly/kernel/globals.h"
#include "painterly/kernel/svm/background_shader.h"
#include "painterly/util/math_double3.h"

CCL_NAMESPACE_BEGIN

/* The world's radiance along normalize(d), plus every sun whose angular disk contains it, summed
 * in sun order (SPEC §6): a sun is hit iff dot(normalize(d), sun.direction) >= sun.cos_half_angle.
 * The world is the constant radiance, or, when cycles_shader >= 0, the Background closures of that
 * shader (M6b B5). `sd` is the caller's ShaderData scratch and is read and written only in the
 * shader case. The result is before emission_gain, which the path applies. */
ccl_device_inline double3 painterly_background_radiance(PainterlyGlobals kg,
                                                        const double3 d,
                                                        ccl_private ShaderData *sd,
                                                        const PainterlyPathState *path = nullptr)
{
  const KernelPainterlyBackground &background = kg->data->background;
  const double3 dir = normalize(d);
  /* SPEC §6 (:226): the world is constant in M3-M5 and a node graph from M6. `cycles_shader < 0`
   * is today's line, and it neither reads nor writes `sd`. */
  double3 L = (background.cycles_shader >= 0) ?
                  painterly_svm_background_radiance(kg, dir, background.cycles_shader, sd, path) :
                  background.radiance;
  for (int i = 0; i < background.num_suns; i++) {
    const KernelPainterlySun &sun = kg->suns[i];
    if (dot(dir, sun.direction) >= sun.cos_half_angle) {
      L = L + sun.radiance;
    }
  }
  return L;
}

CCL_NAMESPACE_END
