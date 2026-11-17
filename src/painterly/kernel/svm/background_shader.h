/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#pragma once

/* The world shader on a miss (SPEC §6; card M6b B5). Cycles fills the ShaderData of a background
 * ray in shader_setup_from_background() and evaluates it with the surface mask of a background;
 * this header writes the same fields and runs the same evaluation through painterly's own
 * ShaderData (BRIEF.md:58-66, :186-189). */

#include <cfloat> /* FLT_MAX, upstream geom/shader_data.h:406. */

#include "svm_eval_nodes.h"

#include "painterly/kernel/globals.h"
#include "painterly/kernel/integrator/path_state.h"
#include "painterly/kernel/svm/collect.h"
#include "painterly/kernel/svm/shader_data.h"
#include "painterly/kernel/types.h"

#include "util/math_float3.h" /* The unary minus of -ray_D (upstream :399-401). */

CCL_NAMESPACE_BEGIN

/* See ## Interface. Every field is the one upstream geom/shader_data.h:387-428 writes; the fields
 * it leaves alone (num_closure, lcg_state) are zero, as surface_shader_eval() leaves them
 * (upstream integrator/surface_shader.h:1273-1275) and as collect.h:11-23 requires. The caller's
 * `sd` may hold an earlier bounce's fields, so every field before the closure array is zeroed
 * first (painterly_svm_shader_data_clear, CORE-5); the SVM writes a closure before it reads it, so
 * the closure array is left as it is. */
ccl_device_inline void painterly_svm_background_setup(PainterlyGlobals kg,
                                                      const double3 dir,
                                                      const int cycles_shader,
                                                      ccl_private ShaderData *sd)
{
  painterly_svm_shader_data_clear(sd);

  /* The direction as a float3. `dir` is the unit direction `painterly_background_radiance`
   * computed with normalize() (util/math_double3.h:67-70); the float3 is the precision upstream's
   * setup takes (a float3 ray_D). */
  const float3 d = make_float3(float(dir.x), float(dir.y), float(dir.z));

  sd->P = d;   /* :398: P = ray_D, already normalized by the caller */
  sd->N = -d;  /* :399 */
  sd->Ng = -d; /* :400 */
  sd->wi = -d; /* :401 */

  /* :402-403: the shader and its KernelShader flags. `shader` selects the jump word
   * (svm_eval_nodes_head.inc:13); the flags are the value shader_setup_from_ray() gives a surface
   * hit too (B3). `kg` is the painterly globals, so the Cycles globals are `kg->cycles`, and the
   * shader array is the one B2 bound there. */
  sd->shader = cycles_shader;
  sd->flag = kg->cycles->shaders.fetch(cycles_shader & SHADER_MASK).flags;

  sd->ray_length = FLT_MAX; /* :406 */

  sd->object = OBJECT_NONE;  /* :408 */
  sd->prim = PRIM_NONE;      /* :409 */
  sd->type = PRIMITIVE_NONE; /* :410 */
  sd->u = 0.0f;              /* :411 */
  sd->v = 0.0f;              /* :412 */

  /* :414-418 (dPdu, dPdv) and :420-427 (dP, dI, du, dv) stay zero: painterly has no ray
   * differentials and no tangents (BRIEF.md:64, :188). `time` (:405) and `object_flag` (:404) are
   * zero for the same reason: painterly has no motion blur and no object. */
}

/* See ## Interface. The value is the summed weight of the Background closures, which is what
 * surface_shader_background() returns (upstream integrator/surface_shader.h:1191-1197) and the
 * expression painterly_svm_collect() uses for a material's emission (collect.h:170-174). */
ccl_device_inline double3
painterly_svm_background_radiance(PainterlyGlobals kg,
                                  const double3 dir,
                                  const int cycles_shader,
                                  ccl_private ShaderData *sd,
                                  const PainterlyPathState *path = nullptr)
{
  painterly_svm_background_setup(kg, dir, cycles_shader, sd);
  /* collect.h:17-18 and upstream surface_shader.h:1270-1274: the closure budget is
   * kernel_data.max_closures, written after the setup so it is the value this evaluation runs
   * with. */
  sd->num_closure_left = int(kg->cycles->data.max_closures);
  /* R2: a miss sees the path state of the ray that missed, as Cycles' background shader gets it:
   * the visibility unmasked and the flag with PATH_RAY_EMISSION
   * (kernel/integrator/shade_background.h:46-47, :86-87), so Light Path's Ray Depth is the bounce
   * plus one (kernel/svm/light_path.h:65-69). nullptr (no path) gives visibility 0 and flag 0, as
   * the evaluation did before the path state. */
  const PathRayVisibility visibility = path ? path->visibility : PathRayVisibility(0);
  const uint32_t path_flag = path ? (path->flag | PATH_RAY_EMISSION) : uint32_t(0);
  svm_eval_nodes<painterly_svm_background_feature_mask, SHADER_TYPE_SURFACE>(
      kg->cycles, path, sd, nullptr, visibility, path_flag);
  if ((sd->flag & SD_EMISSION) == 0) {
    return make_double3(0.0);
  }
  return make_double3(double(sd->closure_emission_background.x),
                      double(sd->closure_emission_background.y),
                      double(sd->closure_emission_background.z));
}

CCL_NAMESPACE_END
