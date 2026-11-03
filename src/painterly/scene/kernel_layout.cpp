/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#include "painterly/scene/kernel_layout.h"

/* T6.1:599-600: a library that compiles kernel headers may add one function returning
 * painterly_kernel_layout_record(), so that test_cycles_kernel_layout.cpp compares this library's
 * translation units with painterly_tests' own. The header is under src/test/ and is included by
 * path, as T6.1 wrote it. */
#include "cycles_kernel_layout_probe.h"

CCL_NAMESPACE_BEGIN

PainterlyKernelLayout painterly_scene_kernel_layout()
{
  return painterly_kernel_layout_record();
}

CCL_NAMESPACE_END
