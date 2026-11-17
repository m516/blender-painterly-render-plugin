/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* The vendored SVM's evaluation entry points (svm_eval.h). This is the only translation unit that
 * includes the generated svm_eval_nodes.h, and the only one compiled with Cycles' math flags
 * (src/painterly/kernel/CMakeLists.txt, painterly_svm_eval). The flags change how the evaluation
 * rounds (reciprocal-math, no signed zeros, no trapping or errno), which is what experiments
 * 016-018 found separates Painterly's Generated-driven node output from Blender's SSE4.2 kernel.
 */

#include "painterly/kernel/svm/svm_eval.h"

#include "svm_eval_nodes.h"

#include "painterly/kernel/svm/collect.h"

CCL_NAMESPACE_BEGIN

void painterly_svm_eval_surface(KernelGlobals kg, ccl_private ShaderData *sd)
{
  svm_eval_nodes<painterly_svm_surface_feature_mask, SHADER_TYPE_SURFACE>(
      kg, nullptr, sd, nullptr, PathRayVisibility(0), uint32_t(0));
}

void painterly_svm_eval_background(KernelGlobals kg, ccl_private ShaderData *sd)
{
  svm_eval_nodes<painterly_svm_background_feature_mask, SHADER_TYPE_SURFACE>(
      kg, nullptr, sd, nullptr, PathRayVisibility(0), uint32_t(0));
}

CCL_NAMESPACE_END
