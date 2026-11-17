/* Shim: replaces Cycles kernel/bvh/bvh.h without a BVH (Painterly's own, raytrace_shim.h) */

/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* The vendored kernel/svm/raycast.h (:11) includes kernel/bvh/bvh.h for scene_intersect() and
 * scene_intersect_local() (raycast.h:72, :82). Painterly traces its own BVH (Embree,
 * painterly/bvh/embree.h): painterly/kernel/bvh/raytrace_shim.h defines both functions over it,
 * and src/cycles/svm_nodes.toml includes that header before kernel/svm/raycast.h. This shim
 * defines nothing else, so a translation unit that includes it reaches no painterly header
 * (V1X-NODES batch 31). */

#pragma once

#define PAINTERLY_SHIM_KERNEL_BVH_BVH_H 1
