/* Shim: replaces Cycles scene/image.cpp without OIIO, OCIO, devices or the texture cache */

/* SPDX-FileCopyrightText: 2011-2022 Blender Foundation
 * SPDX-FileCopyrightText: 2011-2025 Blender Foundation
 * SPDX-FileCopyrightText: 2011-2026 Blender Authors
 *
 * SPDX-License-Identifier: Apache-2.0 */

/* Modified by the Painterly project: ImageManager::add_image() of pixels given in memory, with
 * the pixel conforming of util/image_metadata.cpp and util/image.h and the kernel array fill of
 * scene/image.cpp, scene/image_cache.cpp and device/memory.cpp, without OIIO, OCIO, devices or
 * the texture cache; V1X-NODES batch 28 adds add_image() of an ImageLoader and
 * PainterlyImageMetaData::conform_pixels() (util/image_metadata.cpp:484-611, 657-660). */

#include "scene/image.h"
#include "scene/image_loader.h"

#include <cmath>
#include <stdexcept>

#include "util/log.h"
#include "util/progress.h"

CCL_NAMESPACE_BEGIN

namespace {

/* util_image_cast_from_float(1.0f) for each storage type (util/image.h:53-80): the alpha that
 * IMAGE_ALPHA_IGNORE writes (util/image_metadata.cpp:512, 554-562). */
uchar4 with_opaque_alpha(uchar4 pixel)
{
  pixel.w = 255;
  return pixel;
}

half4 with_opaque_alpha(half4 pixel)
{
  pixel.w = float_to_half_image(1.0f);
  return pixel;
}

float4 with_opaque_alpha(float4 pixel)
{
  pixel.w = 1.0f;
  return pixel;
}

/* util_image_multiply_native() (util/image.h:83-100), applied to the colour channels as
 * conform_pixels_to_metadata_type() associates alpha (util/image_metadata.cpp:498-509). */
uchar4 associate_alpha(uchar4 pixel)
{
  const uchar alpha = pixel.w;
  pixel.x = uchar(((uint32_t)pixel.x * (uint32_t)alpha) / 255);
  pixel.y = uchar(((uint32_t)pixel.y * (uint32_t)alpha) / 255);
  pixel.z = uchar(((uint32_t)pixel.z * (uint32_t)alpha) / 255);
  return pixel;
}

half4 associate_alpha(half4 pixel)
{
  const half alpha = pixel.w;
  pixel.x = float_to_half_image(half_to_float_image(pixel.x) * half_to_float_image(alpha));
  pixel.y = float_to_half_image(half_to_float_image(pixel.y) * half_to_float_image(alpha));
  pixel.z = float_to_half_image(half_to_float_image(pixel.z) * half_to_float_image(alpha));
  return pixel;
}

float4 associate_alpha(float4 pixel)
{
  const float alpha = pixel.w;
  pixel.x = pixel.x * alpha;
  pixel.y = pixel.y * alpha;
  pixel.z = pixel.z * alpha;
  return pixel;
}

/* util_image_is_finite() (util/image.h:103-120) of all four channels: an RGBA pixel with any
 * non-finite channel becomes zero (util/image_metadata.cpp:580-599). Bytes are always finite. */
uchar4 zero_if_not_finite(const uchar4 pixel)
{
  return pixel;
}

half4 zero_if_not_finite(half4 pixel)
{
  if (!half_is_finite(pixel.x) || !half_is_finite(pixel.y) || !half_is_finite(pixel.z) ||
      !half_is_finite(pixel.w))
  {
    const half zero = float_to_half_image(0.0f);
    pixel = {zero, zero, zero, zero};
  }
  return pixel;
}

float4 zero_if_not_finite(float4 pixel)
{
  if (!std::isfinite(pixel.x) || !std::isfinite(pixel.y) || !std::isfinite(pixel.z) ||
      !std::isfinite(pixel.w))
  {
    pixel = zero_float4();
  }
  return pixel;
}

/* conform_pixels_to_metadata_type() (util/image_metadata.cpp:484-611) for RGBA pixels whose
 * colour space needs no conversion here: associate alpha, then ignore alpha, then zero the
 * non-finite pixels, in upstream's order. */
template<typename StorageType>
void conform_pixels(const PainterlyImageMetaData &metadata, vector<StorageType> &pixels)
{
  for (StorageType &pixel : pixels) {
    if (metadata.is_unassociated_alpha) {
      pixel = associate_alpha(pixel);
    }
    if (metadata.ignore_alpha) {
      pixel = with_opaque_alpha(pixel);
    }
    pixel = zero_if_not_finite(pixel);
  }
}

/* The reason why `pixels` cannot be loaded, or nullptr if they can. */
const char *invalid_pixels_reason(const PainterlyImagePixels &pixels)
{
  if (pixels.width < 0 || pixels.height < 0) {
    return "negative size";
  }
  if (pixels.width == 0 || pixels.height == 0) {
    return "empty image";
  }
  const size_t num_pixels = size_t(pixels.width) * size_t(pixels.height);
  const bool use_bytes = pixels.source_type == IMAGE_DATA_TYPE_BYTE4 &&
                         pixels.colorspace != PAINTERLY_IMAGE_COLORSPACE_CONVERTED;
  if (pixels.source_type != IMAGE_DATA_TYPE_BYTE4 && pixels.source_type != IMAGE_DATA_TYPE_FLOAT4)
  {
    return "source_type is neither IMAGE_DATA_TYPE_BYTE4 nor IMAGE_DATA_TYPE_FLOAT4";
  }
  if (use_bytes && (pixels.bytes.size() != num_pixels || !pixels.floats.empty())) {
    return "a byte image needs width * height bytes and no floats";
  }
  if (!use_bytes && (pixels.floats.size() != num_pixels || !pixels.bytes.empty())) {
    return "a float or converted image needs width * height floats and no bytes";
  }
  return nullptr;
}

}  // namespace

ImageManager::ImageManager() = default;

ImageManager::~ImageManager() = default;

ImageHandle ImageManager::add_image(const PainterlyImagePixels &pixels, const ImageParams &params)
{
  std::shared_ptr<Storage> storage = std::make_shared<Storage>();
  PainterlyImageMetaData &metadata = storage->metadata;

  /* scene/image.cpp:482-489: the texture's size, interpolation and extension. The metadata's
   * defaults give use_transform_3d = false, transform_3d = identity and a zero average colour
   * (util/image_metadata.h:38, 47-48). */
  KernelImageTexture tex;
  tex.interpolation = params.interpolation;
  tex.extension = params.extension;
  tex.use_transform_3d = false;
  tex.transform_3d = transform_identity();
  tex.average_color = zero_float4();

  const char *invalid = invalid_pixels_reason(pixels);
  if (invalid) {
    if (pixels.width != 0 && pixels.height != 0) {
      LOG_ERROR << "Image texture " << images.size() << " not loaded: " << invalid << "\n";
    }
    /* A missing image: image_info_id stays KERNEL_IMAGE_NONE (scene/image_cache.cpp:200-216,
     * 237-244), and the kernel returns IMAGE_MISSING_RGBA (kernel/device/cpu/image.h:359-361). */
  }
  else {
    /* ImageMetaData::finalize() (util/image_metadata.cpp:124-170). */
    metadata.width = pixels.width;
    metadata.height = pixels.height;
    metadata.type = pixels.source_type;
    if (pixels.colorspace == PAINTERLY_IMAGE_COLORSPACE_SCENE_LINEAR_SRGB) {
      metadata.is_compressible_as_srgb = true;
    }
    else if (pixels.colorspace == PAINTERLY_IMAGE_COLORSPACE_CONVERTED &&
             pixels.source_type == IMAGE_DATA_TYPE_BYTE4)
    {
      metadata.type = IMAGE_DATA_TYPE_HALF4;
    }
    metadata.ignore_alpha = params.alpha_type == IMAGE_ALPHA_IGNORE;
    metadata.is_channel_packed = params.alpha_type == IMAGE_ALPHA_CHANNEL_PACKED;
    if (pixels.colorspace == PAINTERLY_IMAGE_COLORSPACE_DATA ||
        params.alpha_type == IMAGE_ALPHA_ASSOCIATED || params.alpha_type == IMAGE_ALPHA_IGNORE ||
        params.alpha_type == IMAGE_ALPHA_CHANNEL_PACKED)
    {
      metadata.is_unassociated_alpha = false;
    }
    else if (params.alpha_type == IMAGE_ALPHA_UNASSOCIATED) {
      metadata.is_unassociated_alpha = true;
    }
    else {
      metadata.is_unassociated_alpha = pixels.is_unassociated_alpha;
    }

    /* The pixels in their storage type, conformed. A converted byte source becomes half floats
     * with float_to_half_image(), as BlenderImageLoader's load_half_pixels() stores them
     * (blender/image.cpp:146-154). */
    const void *data = nullptr;
    switch (metadata.type) {
      case IMAGE_DATA_TYPE_BYTE4:
        storage->bytes = pixels.bytes;
        conform_pixels(metadata, storage->bytes);
        data = storage->bytes.data();
        break;
      case IMAGE_DATA_TYPE_HALF4:
        storage->halfs.reserve(pixels.floats.size());
        for (const float4 &pixel : pixels.floats) {
          storage->halfs.push_back({float_to_half_image(pixel.x),
                                    float_to_half_image(pixel.y),
                                    float_to_half_image(pixel.z),
                                    float_to_half_image(pixel.w)});
        }
        conform_pixels(metadata, storage->halfs);
        data = storage->halfs.data();
        break;
      default:
        storage->floats = pixels.floats;
        conform_pixels(metadata, storage->floats);
        data = storage->floats.data();
        break;
    }

    /* scene/image.cpp:483-484: the texture's size. */
    tex.width = metadata.width;
    tex.height = metadata.height;

    /* ImageCache::alloc_full() (scene/image_cache.cpp:125-149), with what the device_image
     * constructor and alloc() write into KernelImageInfo (device/memory.cpp:214-268, 290-306),
     * and the host pointer that the CPU device stores in it (device/cpu/device_impl.cpp:258-259).
     */
    KernelImageInfo info;
    info.data = (uint64_t)data;
    info.data_type = metadata.type;
    info.interpolation = params.interpolation;
    info.extension = params.extension;
    info.width = metadata.width;
    info.height = metadata.height;
    info.inv_width = 1.0f / (float)metadata.width;
    info.inv_height = 1.0f / (float)metadata.height;
    tex.image_info_id = uint(image_info.size());
    image_info.push_back(info);
  }

  ImageHandle handle;
  handle.manager = this;
  handle.image_texture_id = int(image_textures.size());
  image_textures.push_back(tex);
  images.push_back(std::move(storage));
  return handle;
}

void PainterlyImageMetaData::conform_pixels(void *pixels) const
{
  if (type != IMAGE_DATA_TYPE_FLOAT4 || (channels != 3 && channels != 4)) {
    throw std::logic_error(
        "PainterlyImageMetaData::conform_pixels: the shim conforms only IMAGE_DATA_TYPE_FLOAT4 "
        "pixels of 3 or 4 channels");
  }
  float *data = static_cast<float *>(pixels);
  const int64_t num_pixels = int64_t(width) * int64_t(height);
  /* util/image_metadata.cpp:498-509: associate an unassociated alpha. */
  if (channels == 4 && is_unassociated_alpha) {
    for (int64_t i = 0; i < num_pixels; i++) {
      float *pixel = data + i * 4;
      const float alpha = pixel[3];
      pixel[0] = pixel[0] * alpha;
      pixel[1] = pixel[1] * alpha;
      pixel[2] = pixel[2] * alpha;
    }
  }
  /* util/image_metadata.cpp:527-539: RGB to RGBA in place, from the last pixel back. The rows are
   * contiguous (in_y_stride = width * 3, out_y_stride = width * 4, :657-660), so one index runs
   * over every row. */
  if (channels == 3) {
    for (int64_t i = num_pixels - 1; i >= 0; i--) {
      data[i * 4 + 3] = 1.0f;
      data[i * 4 + 2] = data[i * 3 + 2];
      data[i * 4 + 1] = data[i * 3 + 1];
      data[i * 4 + 0] = data[i * 3 + 0];
    }
  }
  /* util/image_metadata.cpp:554-562: alpha disabled by the user. */
  if (ignore_alpha) {
    for (int64_t i = 0; i < num_pixels; i++) {
      data[i * 4 + 3] = 1.0f;
    }
  }
  /* util/image_metadata.cpp:580-599: a pixel with a non-finite channel becomes zero. */
  for (int64_t i = 0; i < num_pixels; i++) {
    float *pixel = data + i * 4;
    if (!std::isfinite(pixel[0]) || !std::isfinite(pixel[1]) || !std::isfinite(pixel[2]) ||
        !std::isfinite(pixel[3]))
    {
      pixel[0] = 0.0f;
      pixel[1] = 0.0f;
      pixel[2] = 0.0f;
      pixel[3] = 0.0f;
    }
  }
}

ImageHandle ImageManager::add_image(unique_ptr<ImageLoader> &&loader, const ImageParams &params)
{
  /* scene/image.cpp:332-348 and the load of scene/image_cache.cpp:192-274: the loader's metadata,
   * then its pixels into width * height texels, which the loader conforms
   * (scene/image_loader.h). The shim's loaders read neither the parameters nor the progress. */
  PainterlyImageMetaData metadata;
  const ImageLoaderParams loader_params{};
  Progress progress;
  PainterlyImagePixels pixels;
  if (loader->load_metadata(metadata, loader_params, progress) &&
      metadata.type == IMAGE_DATA_TYPE_FLOAT4 && metadata.width > 0 && metadata.height > 0)
  {
    vector<float4> texels(size_t(metadata.width) * size_t(metadata.height));
    if (loader->load_pixels(metadata, texels.data())) {
      /* Conformed texels: an associated float source of the loader's colour class. */
      pixels.width = metadata.width;
      pixels.height = metadata.height;
      pixels.source_type = IMAGE_DATA_TYPE_FLOAT4;
      pixels.colorspace = metadata.is_compressible_as_srgb ?
                              PAINTERLY_IMAGE_COLORSPACE_SCENE_LINEAR_SRGB :
                              PAINTERLY_IMAGE_COLORSPACE_SCENE_LINEAR;
      pixels.is_unassociated_alpha = false;
      pixels.floats = std::move(texels);
    }
  }
  if (pixels.width == 0) {
    LOG_ERROR << "Image loader " << loader->name() << " not loaded\n";
  }
  return add_image(pixels, params);
}

PainterlyImageMetaData ImageManager::metadata(const ImageHandle &handle) const
{
  if (handle.manager != this || handle.image_texture_id == KERNEL_IMAGE_NONE) {
    return PainterlyImageMetaData();
  }
  return images[handle.image_texture_id]->metadata;
}

CCL_NAMESPACE_END
