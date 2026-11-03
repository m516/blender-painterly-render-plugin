/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#pragma once

/* The kernel layout that this library's translation units compile (T6.1, "Definition set"): the
 * second record that test_cycles_kernel_layout.cpp compares with painterly_tests' own. */

CCL_NAMESPACE_BEGIN
struct PainterlyKernelLayout;
PainterlyKernelLayout painterly_scene_kernel_layout();
CCL_NAMESPACE_END
