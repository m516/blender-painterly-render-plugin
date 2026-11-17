/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* The vendored SVM's evaluation entry points (svm_eval.h). This is the only translation unit that
 * includes the generated svm_eval_nodes.h, and the only one compiled with Cycles' math flags
 * (src/painterly/kernel/CMakeLists.txt, painterly_svm_eval). The flags change how the evaluation
 * rounds (reciprocal-math, no signed zeros, no trapping or errno), which is what experiments
 * 016-018 found separates Painterly's Generated-driven node output from Blender's SSE4.2 kernel.
 */

#include "painterly/kernel/svm/svm_eval.h"

/* The ray-trace entry points of Cycles' Raycast node, before the generated evaluation includes the
 * node headers that call them (V1X-N31, painterly/kernel/bvh/raytrace_shim.h). */
#include "painterly/kernel/bvh/raytrace_shim.h"

#include "svm_eval_nodes.h"

#include "painterly/kernel/svm/collect.h"

CCL_NAMESPACE_BEGIN

void painterly_svm_eval_surface(KernelGlobals kg,
                                const PainterlyPathState *path,
                                ccl_private ShaderData *sd)
{
  /* R2 (SPEC §6, "Path state"): the node graph sees the path state of the ray that made the hit,
   * its visibility unmasked and its flag (kernel/integrator/shade_surface.h:774-789). */
  const PathRayVisibility visibility = path ? path->visibility : PathRayVisibility(0);
  svm_eval_nodes<painterly_svm_surface_feature_mask, SHADER_TYPE_SURFACE>(
      kg, path, sd, nullptr, visibility, path ? path->flag : uint32_t(0));
}

void painterly_svm_eval_background(KernelGlobals kg,
                                   const PainterlyPathState *path,
                                   ccl_private ShaderData *sd)
{
  /* R2: a miss sees the path state of the ray that missed, with PATH_RAY_EMISSION added to its
   * flag (kernel/integrator/shade_background.h:46-47, :86-87). */
  const PathRayVisibility visibility = path ? path->visibility : PathRayVisibility(0);
  const uint32_t path_flag = path ? (path->flag | PATH_RAY_EMISSION) : uint32_t(0);
  svm_eval_nodes<painterly_svm_background_feature_mask, SHADER_TYPE_SURFACE>(
      kg, path, sd, nullptr, visibility, path_flag);
}

CCL_NAMESPACE_END
