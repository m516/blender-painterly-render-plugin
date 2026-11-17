/* Shim: replaces Cycles kernel/integrator/path_state.h with only kernel/integrator/state.h */

/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* The vendored kernel/svm/raycast.h (:9) includes kernel/integrator/path_state.h, and its
 * svm_raycast() takes a ConstIntegratorState (raycast.h:25), which kernel/integrator/state.h
 * defines (:228) and upstream's path_state.h includes (:7). raycast.h calls nothing else of it:
 * Painterly keeps no integrator state, and the path state a node graph sees is
 * painterly/kernel/integrator/path_state.h (V1X-LIGHTPATH; V1X-NODES batch 31). */

#pragma once

#define PAINTERLY_SHIM_KERNEL_INTEGRATOR_PATH_STATE_H 1

#include "kernel/globals.h"
#include "kernel/integrator/state.h"
