/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#pragma once

/* The path state that Cycles' Raycast node hands on (V1X-NODES batch 31). svm_node_raycast
 * (kernel/svm/raycast.h:105-191) passes svm_eval_nodes()' state to svm_raycast(), whose state
 * parameter is Cycles' ConstIntegratorState and is not read (raycast.h:25). Painterly's state is a
 * `const PainterlyPathState *` (painterly/kernel/svm/svm_eval.cpp, V1X-LIGHTPATH), which does not
 * convert to it, or nullptr (the SVM doctests), which does.
 *
 * The overload below takes painterly's state and calls Cycles' svm_raycast() with a null
 * ConstIntegratorState. It is a template that takes part only for exactly
 * `const PainterlyPathState *`, so for a nullptr state Cycles' function stays the one candidate.
 * The call in svm_node_raycast depends on the state's type, so argument-dependent lookup in
 * namespace painterly finds this overload when svm_eval_nodes() is instantiated, after every
 * include of the generated switch. src/cycles/svm_nodes.toml lists this header after
 * kernel/svm/raycast.h, whose function it calls. */

#include <type_traits>

#include "kernel/globals.h"
#include "kernel/integrator/state.h"

#include "painterly/kernel/bvh/raytrace_shim.h"
#include "painterly/kernel/integrator/path_state.h"

#include "kernel/svm/raycast.h"

CCL_NAMESPACE_BEGIN

template<
    typename PathStatePointer,
    std::enable_if_t<std::is_same_v<PathStatePointer, const PainterlyPathState *>, bool> = true>
ccl_device_inline bool svm_raycast(KernelGlobals kg,
                                   PathStatePointer /*path*/,
                                   ccl_private ShaderData *sd,
                                   const float3 position,
                                   const float3 direction,
                                   const float distance,
                                   const bool only_local,
                                   const float bump_filter_width,
                                   ccl_private ShaderData &hit_sd)
{
  return svm_raycast(kg,
                     ConstIntegratorState(nullptr),
                     sd,
                     position,
                     direction,
                     distance,
                     only_local,
                     bump_filter_width,
                     hit_sd);
}

CCL_NAMESPACE_END
