/* Shim: replaces Cycles util/image_metadata.h without OpenImageIO */

/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* Upstream's ImageMetaData (util/image_metadata.h:24-95) needs OpenImageIO. The vendored
 * scene/image_sky.cpp includes this header for it (scene/image_sky.cpp:7); in Painterly it is the
 * shim scene/image.h's PainterlyImageMetaData, under upstream's name ImageMetaData. */

#pragma once

#define PAINTERLY_SHIM_UTIL_IMAGE_METADATA_H 1

#include "scene/image.h"
