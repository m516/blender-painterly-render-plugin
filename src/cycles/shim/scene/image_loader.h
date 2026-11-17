/* Shim: replaces Cycles scene/image_loader.h without the texture cache, tiles or NanoVDB */

/* SPDX-FileCopyrightText: 2011-2026 Blender Foundation
 *
 * SPDX-License-Identifier: Apache-2.0 */

/* Modified by the Painterly project: ImageLoaderParams without members, and ImageLoader with only
 * the members that a loader of the in-memory ImageManager (scene/image.h) overrides, for the
 * SkyLoader of scene/image_sky.h (V1X-NODES batch 28). ImageMetaData is the shim scene/image.h's
 * PainterlyImageMetaData. */

#pragma once

#define PAINTERLY_SHIM_SCENE_IMAGE_LOADER_H 1

#include "scene/image.h"
#include "util/string.h"

CCL_NAMESPACE_BEGIN

class Progress;

/* Upstream's ImageLoaderParams (scene/image_loader.h:18-28) without members: the in-memory manager
 * has no texture cache, colour space, alpha type or failure counters to pass, and
 * SkyLoader::load_metadata reads none of them (scene/image_sky.cpp:31-33). */
struct ImageLoaderParams {};

/* Upstream's ImageLoader (scene/image_loader.h:30-80) with its pure virtual members and its
 * virtual destructor. The tile, cleanup, tile-number and NanoVDB members are left out: the shim's
 * add_image() (scene/image.h) calls only load_metadata() and load_pixels(). */
class ImageLoader {
 public:
  ImageLoader() = default;
  virtual ~ImageLoader() = default;

  /* Load metadata without actual image yet, should be fast. */
  virtual bool load_metadata(ImageMetaData &metadata,
                             const ImageLoaderParams &params,
                             Progress &progress) = 0;

  /* Load full image pixels.
   * This is expected to call metadata.conform_pixels(). */
  virtual bool load_pixels(const ImageMetaData &metadata, void *pixels) = 0;

  /* Name for logs and stats. */
  virtual string name() const = 0;

  /* Compare avoid loading the same image multiple times. */
  virtual bool equals(const ImageLoader &other) const = 0;
};

CCL_NAMESPACE_END
