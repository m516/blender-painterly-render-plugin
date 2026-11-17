/* Shim: replaces Cycles kernel/geom/shader_data.h with Painterly's (raytrace_shim.h) */

/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* The vendored kernel/svm/raycast.h (:18) includes kernel/geom/shader_data.h for
 * shader_setup_from_ray() (raycast.h:87). Painterly builds a hit's ShaderData itself
 * (painterly/kernel/svm/shader_data.h), and painterly/kernel/bvh/raytrace_shim.h defines
 * shader_setup_from_ray() over it; src/cycles/svm_nodes.toml includes that header before
 * kernel/svm/raycast.h. This shim defines nothing else (V1X-NODES batch 31). */

#pragma once

#define PAINTERLY_SHIM_KERNEL_GEOM_SHADER_DATA_H 1
