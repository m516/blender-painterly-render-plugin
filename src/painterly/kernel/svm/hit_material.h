/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#pragma once

/* The material of one hit, as painterly_trace_pixel samples it (SPEC §6; card M6b B4). A constant
 * material gives its flattened lobes; a node material gives the closure collector's lobes and
 * emission, from one SVM evaluation at the hit (painterly/kernel/svm/collect.h, "Contract"). */

#include "svm_eval_nodes.h"

#include "painterly/kernel/globals.h"
#include "painterly/kernel/svm/collect.h"
#include "painterly/kernel/svm/shader_data.h"
#include "painterly/kernel/types.h"
#include "painterly/util/math_double3.h"

CCL_NAMESPACE_BEGIN

/* The lobes of one hit, and its emission before emission_gain (SPEC §6). lobes points into
 * kg->lobes for a constant material and into `svm` for a node material, so both must outlive the
 * use. */
struct PainterlyHitMaterial {
  const KernelPainterlyLobe *lobes;
  int num_lobes;    /* >= 1 */
  double3 emission; /* Before emission_gain (SPEC §6). */
  /* The roughness squared of each lobe (PainterlySvmMaterial::roughness_squared), or nullptr for a
   * constant material, whose lobes have none: they widen by 0 (painterly/kernel/integrator). */
  const double *roughness_squared;
};

/* B4 (BRIEF.md:161-168). For a constant material (material.cycles_shader < 0) this is
 * kg->lobes + material.lobe_offset, material.num_lobes and material.emission, which is exactly
 * what painterly_trace_pixel read before this card, so its output cannot change. For a node
 * material it evaluates the shader at the hit and collects:
 *   painterly_svm_shader_setup -> svm_eval_nodes<surface mask> -> painterly_svm_collect.
 * `ray` is the ray as it was before the hit (Opus ruling 2): painterly_svm_shader_setup computes
 * P = ray.o + ray.d * isect.t from it. `sd` and `svm` are the caller's scratch, one per
 * painterly_trace_pixel call and reused for every bounce. They are overwritten here on every
 * node-material hit and are not read before that. The clearing below is defensive: the setup
 * already zeroes num_closure, the emission and the transparency (shader_data.h), so an earlier
 * hit's closure list is never read past num_closure. It zeroes the fields before the closure
 * array only (CORE-5); no test input makes the difference to a whole-ShaderData zeroing
 * observable (test_svm_path.cpp, "one ShaderData serves a two-closure hit, then a one-closure
 * hit" and "a poisoned closure array changes no lobe"). The evaluation follows collect.h's
 * contract: surface mask, SHADER_TYPE_SURFACE, path_visibility 0, path_flag 0, and the setup's
 * num_closure 0, num_closure_left kernel_data.max_closures, lcg_state 0. The SVM draws no random
 * number, so K is untouched (SPEC §2, §6; BRIEF.md:65-66). */
ccl_device_inline PainterlyHitMaterial
painterly_hit_material(PainterlyGlobals kg,
                       const PainterlyRay &ray,
                       const PainterlyIntersection &isect,
                       const KernelPainterlyMaterial &material,
                       ccl_private ShaderData *sd,
                       ccl_private PainterlySvmMaterial *svm)
{
  if (material.cycles_shader < 0) {
    return PainterlyHitMaterial{
        kg->lobes + material.lobe_offset, material.num_lobes, material.emission, nullptr};
  }

  /* No field of the previous hit carries over: every field before the closure array is zeroed,
   * and the SVM writes a closure before it reads it (painterly_svm_shader_data_clear, CORE-5). */
  painterly_svm_shader_data_clear(sd);
  painterly_svm_shader_setup(kg, ray, isect, material.cycles_shader, sd);
  /* The hit's shading normal, before a bump program (V1X-DISPBUMP) replaces sd->N. */
  const float3 hit_N = sd->N;
  svm_eval_nodes<painterly_svm_surface_feature_mask, SHADER_TYPE_SURFACE>(
      kg->cycles, nullptr, sd, nullptr, PathRayVisibility(0), uint32_t(0));
  painterly_svm_collect(sd, svm, hit_N);
  return PainterlyHitMaterial{svm->lobes, svm->num_lobes, svm->emission, svm->roughness_squared};
}

CCL_NAMESPACE_END
