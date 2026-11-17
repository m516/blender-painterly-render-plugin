/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#pragma once

/* The material of one hit, as painterly_trace_pixel samples it (SPEC §6; card M6b B4). A constant
 * material gives its flattened lobes; a node material gives the closure collector's lobes and
 * emission, from one SVM evaluation at the hit (painterly/kernel/svm/collect.h, "Contract"). */

#include "painterly/kernel/closure/filter_glossy.h"
#include "painterly/kernel/globals.h"
#include "painterly/kernel/integrator/path_state.h"
#include "painterly/kernel/svm/collect.h"
#include "painterly/kernel/svm/shader_data.h"
#include "painterly/kernel/svm/svm_eval.h"
#include "painterly/kernel/types.h"
#include "painterly/util/math_double3.h"

CCL_NAMESPACE_BEGIN

/* The lobes of one hit, and its emission before emission_gain (SPEC §6). lobes points into
 * kg->lobes for a constant material and into `svm` for a node material, so both must outlive the
 * use. */
struct PainterlyHitMaterial {
  const KernelPainterlyLobe *lobes;
  /* closures[k] is the ShaderData closure index of lobes[k] (collect.h). nullptr for a constant
   * material, whose lobes have no closure. */
  const int *closures;
  int num_lobes;    /* >= 1 */
  double3 emission; /* Before emission_gain (SPEC §6). */
  /* A surface whose closures are all holdout: no lobe, so the path ends here with its emission
   * (D7, SPEC §6). A holdout beside a lobe does not end the path; its share is black. */
  bool holdout;
  /* select_weights[k] is lobes[k]'s Cycles selection weight (collect.h), or nullptr for a constant
   * material, whose lobes select by their weights (SPEC §6). */
  const double *select_weights;
  /* The roughness squared of each lobe (PainterlySvmMaterial::roughness_squared), or nullptr for a
   * constant material, whose lobes have none: they widen by 0 (painterly/kernel/integrator). */
  const double *roughness_squared;
};

/* B4 (BRIEF.md:161-168). For a constant material (material.cycles_shader < 0) this is
 * kg->lobes + material.lobe_offset, material.num_lobes and material.emission, which is exactly
 * what painterly_trace_pixel read before this card, so its output cannot change. For a node
 * material it evaluates the shader at the hit and collects:
 *   painterly_svm_shader_setup -> svm_eval_nodes<surface mask> -> painterly_svm_collect.
 * `path` is the path state of that ray (path_state.h; R2; nullptr for none): the node graph's
 * Light Path reads it. `ray` is the ray as it was before the hit (Opus ruling 2):
 * painterly_svm_shader_setup computes P = ray.o + ray.d * isect.t from it. `sd` and `svm` are the
 * caller's scratch, one per painterly_trace_pixel call and reused for every bounce. They are
 * overwritten here on every node-material hit and are not read before that. The clearing below is
 * defensive: the setup already zeroes num_closure, the emission and the transparency
 * (shader_data.h), so an earlier hit's closure list is never read past num_closure. It zeroes the
 * fields before the closure array only (CORE-5); no test input makes the difference to a
 * whole-ShaderData zeroing observable (test_svm_path.cpp, "one ShaderData serves a two-closure
 * hit, then a one-closure hit" and "a poisoned closure array changes no lobe"). The evaluation
 * follows collect.h's contract: surface mask, SHADER_TYPE_SURFACE, the path state of the ray
 * (path_visibility and path_flag from it, R2), and the setup's num_closure 0, num_closure_left
 * kernel_data.max_closures, lcg_state 0. The SVM draws no random number, so K is untouched (SPEC
 * §2, §6; BRIEF.md:65-66). */
ccl_device_inline PainterlyHitMaterial
painterly_hit_material(PainterlyGlobals kg,
                       const PainterlyRay &ray,
                       const PainterlyIntersection &isect,
                       const KernelPainterlyMaterial &material,
                       ccl_private ShaderData *sd,
                       ccl_private PainterlySvmMaterial *svm,
                       const PainterlyPathState *path = nullptr)
{
  if (material.cycles_shader < 0) {
    return PainterlyHitMaterial{kg->lobes + material.lobe_offset,
                                nullptr,
                                material.num_lobes,
                                material.emission,
                                false,
                                nullptr,
                                nullptr};
  }

  /* No field of the previous hit carries over: every field before the closure array is zeroed,
   * and the SVM writes a closure before it reads it (painterly_svm_shader_data_clear, CORE-5). */
  painterly_svm_shader_data_clear(sd);
  painterly_svm_shader_setup(kg, ray, isect, material.cycles_shader, sd);
  /* The normal the SVM starts from (SPEC §6, "Lobe normal"): the hit's shading normal, negated on
   * a back face. The lobes' default test compares against it, not against sd->N after the program,
   * which NODE_CLOSURE_SET_NORMAL may have changed. */
  const float3 setup_N = sd->N;
  /* R2 (SPEC §6, "Path state"): the node graph sees the path state of the ray that made the hit,
   * its visibility unmasked and its flag, as Cycles' surface shader gets them
   * (kernel/integrator/shade_surface.h:774-789). nullptr (no path, as the SVM tests evaluate)
   * gives visibility 0 and flag 0, as before. The wrapper computes both (svm_eval.cpp). */
  painterly_svm_eval_surface(kg->cycles, path, sd);
  /* V1X-LIGHTPATHS: Filter Glossy blurs the closures of this hit before they are collected, as
   * Cycles blurs them before the lobes are sampled (kernel/integrator/surface_shader.h:185-213).
   * The collector then sees a smooth closure as the rough lobe it has become. Only bounce = cycles
   * (smallpaint's closures are never blurred), and only with a path: the first hit, whose
   * min_ray_pdf is FLT_MAX, is never blurred. */
  if (kg->data->integrator.bounce == BOUNCE_CYCLES && path != nullptr && kg->cycles != nullptr) {
    painterly_filter_glossy(sd, kg->cycles->data.integrator.filter_glossy, path->min_ray_pdf);
  }
  painterly_svm_collect(sd, svm, setup_N);
  return PainterlyHitMaterial{svm->lobes,
                              svm->closure,
                              svm->num_lobes,
                              svm->emission,
                              svm->holdout && svm->no_lobe,
                              svm->select_weight,
                              svm->roughness_squared};
}

CCL_NAMESPACE_END
