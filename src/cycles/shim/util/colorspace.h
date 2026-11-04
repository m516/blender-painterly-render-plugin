/* Shim: replaces Cycles util/colorspace.h (which classifies colour spaces with OpenColorIO) */

/* SPDX-FileCopyrightText: 2011-2022 Blender Foundation
 *
 * SPDX-License-Identifier: Apache-2.0 */

/* Modified by the Painterly project: the five colour-space names of upstream
 * (util/colorspace.h:13-21), with the names of Painterly's classes where a class exists, and
 * ColorSpaceManager with only colorspace_is_data(). Upstream's detect_known_colorspace() and the
 * OCIO processors are not here: Painterly classifies a Blender image's colour space in Python
 * (sync/image.py, classify_colorspace, experiment 013), and the class comes with the pixels
 * (PainterlyImagePixels::colorspace), so a node's colorspace member holds that class name. */

#pragma once

#define PAINTERLY_SHIM_UTIL_COLORSPACE_H 1

#include "util/param.h"

CCL_NAMESPACE_BEGIN

/* Automatically determine colorspace: upstream's spelling, which nothing in Painterly reads. */
extern ustring u_colorspace_auto;
/* Non-colour data: the class name `data` (PainterlyImageColorSpace
 * PAINTERLY_IMAGE_COLORSPACE_DATA). */
extern ustring u_colorspace_data;
/* Scene linear: the class name `scene_linear` (PAINTERLY_IMAGE_COLORSPACE_SCENE_LINEAR). */
extern ustring u_colorspace_scene_linear;
/* Scene linear with the sRGB transfer function: the class name `scene_linear_srgb`. */
extern ustring u_colorspace_scene_linear_srgb;
/* sRGB: upstream's spelling, which nothing in Painterly reads. */
extern ustring u_colorspace_srgb;

class ColorSpaceManager {
 public:
  /* Test if colorspace is for non-color data. Upstream's test is an OCIO lookup
   * (util/colorspace.cpp:171-206); Painterly's is the class name, which Python decided. */
  static bool colorspace_is_data(ustring colorspace);
};

CCL_NAMESPACE_END
