/* Shim: replaces Cycles util/colorspace.cpp (the colour-space names of the shim header) */

/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* The colour-space names and the data test of the shim util/colorspace.h (see that header). */

#include "util/colorspace.h"

CCL_NAMESPACE_BEGIN

ustring u_colorspace_auto("auto");
ustring u_colorspace_data("data");
ustring u_colorspace_scene_linear("scene_linear");
ustring u_colorspace_scene_linear_srgb("scene_linear_srgb");
ustring u_colorspace_srgb("srgb");

bool ColorSpaceManager::colorspace_is_data(const ustring colorspace)
{
  return colorspace == u_colorspace_data;
}

CCL_NAMESPACE_END
