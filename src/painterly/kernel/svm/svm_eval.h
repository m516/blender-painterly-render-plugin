/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#pragma once

/* The vendored SVM's node evaluation, as painterly's shader code calls it (SPEC §6; experiments
 * 016-018, Opus ruling 2026-11-16). The evaluation lives in svm/svm_eval.cpp, which is compiled
 * with Cycles' math flags (CYCLES_MATH_FLAGS, intern/cycles/CMakeLists.txt:163-192, plus
 * CYCLES_SSE42_FLAGS), so that it rounds as Blender's Cycles SSE4.2 kernel does. Everything else
 * in painterly, the smallpaint path included, keeps -ffp-contract=off -fno-fast-math
 * (cmake/painterly_embree_config.cmake:34-40).
 *
 * The interface is two non-inline functions, one per shader type. They take the Cycles globals,
 * the path state of the ray (nullptr for none) and a ShaderData that the caller has already set
 * up, and they write the closures into sd in place, as svm_eval_nodes() does (collect.h,
 * "Contract"). The masks and the path visibility and flag are the ones painterly_hit_material and
 * painterly_svm_background_radiance passed before this move (V1X-LIGHTPATH added the path state to
 * them; svm_eval.cpp computes the visibility and flag from it).
 */

#include "painterly/kernel/integrator/path_state.h"
#include "painterly/kernel/svm/shader_data.h"

CCL_NAMESPACE_BEGIN

/* svm_eval_nodes<painterly_svm_surface_feature_mask, SHADER_TYPE_SURFACE>(kg, path, sd, nullptr,
 * visibility, flag): a surface hit (painterly_svm_collect reads the result, collect.h). `path` is
 * the path state of the ray that made the hit (R2; nullptr for none), and visibility and flag are
 * its path_visibility and path_flag (0 for none). */
void painterly_svm_eval_surface(KernelGlobals kg,
                                const PainterlyPathState *path,
                                ccl_private ShaderData *sd);

/* svm_eval_nodes<painterly_svm_background_feature_mask, SHADER_TYPE_SURFACE>(...): a miss,
 * evaluated with the background mask (background_shader.h). The caller sets num_closure_left
 * first. `path` as for painterly_svm_eval_surface; the flag gets PATH_RAY_EMISSION, as Cycles'
 * background shader gets it (kernel/integrator/shade_background.h:86-87). */
void painterly_svm_eval_background(KernelGlobals kg,
                                   const PainterlyPathState *path,
                                   ccl_private ShaderData *sd);

CCL_NAMESPACE_END
