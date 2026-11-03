/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* PainterlyScene::add_image (M6b B10, BRIEF.md:261-262): the host scene's image manager, the
 * indices it returns, and the device update that binds the manager's two kernel arrays
 * image_textures and image_info (T6.8:836-838).
 *
 * Every expected value is read from the writes of the upstream image manager that the code under
 * test calls (scene/image.cpp:229-245 for the two kernel structs, :164-172 for an invalid image,
 * :180-183 and :210-220 for the storage type of a converted byte source), not measured. The
 * storage types are the four enumerators that ImageMetaData::finalize() selects
 * (util/image_metadata.cpp:124-170). */

#include "painterly/scene/device_scene.h"
#include "painterly/scene/scene.h"
#include "scene/image.h"
#include "scene/scene.h"

#include <cstdint>
#include <stdexcept>
#include <vector>

#include <doctest/doctest.h>

CCL_NAMESPACE_BEGIN

namespace {

/* A width x height byte image of the given colour space, with every pixel (value, value, value,
 * 255). */
PainterlyImagePixels byte_image(const int width,
                                const int height,
                                const PainterlyImageColorSpace colorspace,
                                const uint8_t value)
{
  PainterlyImagePixels image;
  image.width = width;
  image.height = height;
  image.source_type = IMAGE_DATA_TYPE_BYTE4;
  image.colorspace = colorspace;
  image.is_unassociated_alpha = true;
  image.bytes.assign(size_t(width) * size_t(height), make_uchar4(value, value, value, 255));
  return image;
}

/* A width x height float image, with every pixel (value, value, value, 1). */
PainterlyImagePixels float_image(const int width, const int height, const float value)
{
  PainterlyImagePixels image;
  image.width = width;
  image.height = height;
  image.source_type = IMAGE_DATA_TYPE_FLOAT4;
  image.colorspace = PAINTERLY_IMAGE_COLORSPACE_SCENE_LINEAR;
  image.is_unassociated_alpha = false;
  image.floats.assign(size_t(width) * size_t(height), make_float4(value, value, value, 1.0f));
  return image;
}

/* The globals a device update of `ds` binds, which the image arrays are read through
 * (device_scene.cpp, PainterlyGlobalsCPU::cycles). */
const KernelGlobalsCPU &cycles_globals(const PainterlyDeviceScene &ds)
{
  return *ds.globals().cycles;
}

}  // namespace

TEST_CASE(
    "painterly image: add_image returns dense indices and the device update binds the two arrays")
{
  PainterlyScene scene;
  const ImageParams params;
  const PainterlyImagePixels bytes = byte_image(
      2, 2, PAINTERLY_IMAGE_COLORSPACE_SCENE_LINEAR, 128);
  const PainterlyImagePixels floats = float_image(1, 1, 0.5f);

  CHECK(scene.add_image(bytes, params) == 0);
  CHECK(scene.add_image(floats, params) == 1);

  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const KernelGlobalsCPU &cycles = cycles_globals(ds);
  CHECK(cycles.image_textures.width == 2);
  CHECK(cycles.image_info.width == 2);
  CHECK(cycles.image_textures.fetch(1).image_info_id == 1);
  CHECK(cycles.image_info.fetch(1).data_type == IMAGE_DATA_TYPE_FLOAT4);
  CHECK(cycles.image_info.fetch(1).width == 1);

  /* clear() empties the host scene's images too: a new scene's indices start at 0 (pyi:7). */
  scene.clear();
  CHECK(scene.add_image(floats, params) == 0);
  PainterlyDeviceScene cleared;
  scene.device_update(cleared);
  CHECK(cycles_globals(cleared).image_textures.width == 1);
  CHECK(cycles_globals(cleared).image_info.width == 1);
}

TEST_CASE("painterly image: the colour space and the source type decide the stored type")
{
  PainterlyScene scene;
  ImageParams params;
  params.interpolation = INTERPOLATION_CLOSEST;
  params.extension = EXTENSION_REPEAT;

  /* 0: a byte image of class scene linear, stored as bytes. */
  CHECK(scene.add_image(byte_image(2, 2, PAINTERLY_IMAGE_COLORSPACE_SCENE_LINEAR, 7),
                        ImageParams()) == 0);
  /* 1: a float image of class scene linear, stored as floats. */
  CHECK(scene.add_image(float_image(1, 1, 0.25f), ImageParams()) == 1);
  /* 2: a byte image of class scene linear sRGB, stored as bytes, with the params' sampling. */
  CHECK(scene.add_image(byte_image(1, 1, PAINTERLY_IMAGE_COLORSPACE_SCENE_LINEAR_SRGB, 9),
                        params) == 2);
  /* 3: a byte source of class converted, given as floats: stored as half floats
   * (image.cpp:180-183, :210-220). */
  PainterlyImagePixels converted = byte_image(1, 1, PAINTERLY_IMAGE_COLORSPACE_CONVERTED, 3);
  converted.bytes.clear();
  converted.floats.assign(1, make_float4(0.5f, 0.5f, 0.5f, 1.0f));
  CHECK(scene.add_image(converted, ImageParams()) == 3);

  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const KernelGlobalsCPU &cycles = cycles_globals(ds);
  REQUIRE(cycles.image_info.width == 4);
  CHECK(cycles.image_info.fetch(0).data_type == IMAGE_DATA_TYPE_BYTE4);
  CHECK(cycles.image_info.fetch(1).data_type == IMAGE_DATA_TYPE_FLOAT4);
  CHECK(cycles.image_info.fetch(2).data_type == IMAGE_DATA_TYPE_BYTE4);
  CHECK(cycles.image_textures.fetch(2).interpolation == INTERPOLATION_CLOSEST);
  CHECK(cycles.image_textures.fetch(2).extension == EXTENSION_REPEAT);
  CHECK(cycles.image_info.fetch(3).data_type == IMAGE_DATA_TYPE_HALF4);

  {
    /* Scene.add_image stores its pixels through set_image_bytes and set_image_floats (python.cpp
     * picks one by the array's dtype), so these are the rules a binding call goes through. */
    const std::vector<float> converted_rgba = {0.25f, 0.5f, 0.75f, 1.0f, 0.125f, 0.0f, 0.5f, 0.5f};
    const std::vector<uint8_t> source_bytes = {1, 2, 3, 255, 4, 5, 6, 128};
    const std::vector<float> source_floats = {0.1f, 0.2f, 0.3f, 1.0f, 0.4f, 0.5f, 0.6f, 0.5f};

    /* A uint8 array of class converted: BYTE4 kept, bytes cleared, floats = the converted pixels.
     */
    PainterlyImagePixels bytes;
    bytes.colorspace = PAINTERLY_IMAGE_COLORSPACE_CONVERTED;
    set_image_bytes(bytes, 2, 1, source_bytes.data(), converted_rgba.data());
    CHECK(bytes.source_type == IMAGE_DATA_TYPE_BYTE4);
    CHECK(bytes.is_unassociated_alpha);
    CHECK(bytes.bytes.empty());
    REQUIRE(bytes.floats.size() == 2);
    CHECK(bytes.floats[0].x == 0.25f);
    CHECK(bytes.floats[0].w == 1.0f);
    CHECK(bytes.floats[1].x == 0.125f);
    CHECK(bytes.floats[1].z == 0.5f);

    /* A float32 array of class converted: FLOAT4 kept, floats = the converted pixels. */
    PainterlyImagePixels floats;
    floats.colorspace = PAINTERLY_IMAGE_COLORSPACE_CONVERTED;
    set_image_floats(floats, 2, 1, source_floats.data(), converted_rgba.data());
    CHECK(floats.source_type == IMAGE_DATA_TYPE_FLOAT4);
    CHECK(!floats.is_unassociated_alpha);
    CHECK(floats.bytes.empty());
    REQUIRE(floats.floats.size() == 2);
    CHECK(floats.floats[1].y == 0.0f);

    /* The other classes keep their own pixels: a byte buffer as bytes, a float buffer as floats.
     */
    PainterlyImagePixels scene_bytes;
    set_image_bytes(scene_bytes, 2, 1, source_bytes.data(), nullptr);
    CHECK(scene_bytes.source_type == IMAGE_DATA_TYPE_BYTE4);
    REQUIRE(scene_bytes.bytes.size() == 2);
    CHECK(scene_bytes.bytes[0].x == 1);
    CHECK(scene_bytes.bytes[1].w == 128);
    CHECK(scene_bytes.floats.empty());
    PainterlyImagePixels scene_floats;
    set_image_floats(scene_floats, 2, 1, source_floats.data(), nullptr);
    CHECK(scene_floats.source_type == IMAGE_DATA_TYPE_FLOAT4);
    REQUIRE(scene_floats.floats.size() == 2);
    CHECK(scene_floats.floats[1].w == 0.5f);
    CHECK(scene_floats.bytes.empty());

    /* The converted pixels are required for the class and refused for the others. */
    PainterlyImagePixels missing;
    missing.colorspace = PAINTERLY_IMAGE_COLORSPACE_CONVERTED;
    CHECK_THROWS_AS(set_image_bytes(missing, 2, 1, source_bytes.data(), nullptr),
                    std::invalid_argument);
    CHECK_THROWS_AS(set_image_floats(missing, 2, 1, source_floats.data(), nullptr),
                    std::invalid_argument);
    PainterlyImagePixels unexpected;
    CHECK_THROWS_AS(set_image_bytes(unexpected, 2, 1, source_bytes.data(), converted_rgba.data()),
                    std::invalid_argument);

    /* Through the manager: the converted byte source is stored as half floats, the float source
     * as floats. */
    PainterlyScene scene;
    CHECK(scene.add_image(bytes, ImageParams()) == 0);
    CHECK(scene.add_image(floats, ImageParams()) == 1);
    PainterlyDeviceScene ds;
    scene.device_update(ds);
    const KernelGlobalsCPU &cycles = cycles_globals(ds);
    REQUIRE(cycles.image_info.width == 2);
    CHECK(cycles.image_info.fetch(0).data_type == IMAGE_DATA_TYPE_HALF4);
    CHECK(cycles.image_info.fetch(1).data_type == IMAGE_DATA_TYPE_FLOAT4);
  }
}

TEST_CASE("painterly image: invalid pixels give a missing image and keep the indices dense")
{
  PainterlyScene scene;
  const ImageParams params;

  CHECK(scene.add_image(byte_image(2, 2, PAINTERLY_IMAGE_COLORSPACE_SCENE_LINEAR, 1), params) ==
        0);
  /* A zero-width image is missing: it takes an index, and it pushes no image_info
   * (image.cpp:164-172). */
  CHECK(scene.add_image(byte_image(0, 2, PAINTERLY_IMAGE_COLORSPACE_SCENE_LINEAR, 0), params) ==
        1);
  CHECK(scene.add_image(float_image(1, 1, 0.5f), params) == 2);

  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const KernelGlobalsCPU &cycles = cycles_globals(ds);
  CHECK(cycles.image_textures.width == 3);
  CHECK(cycles.image_info.width == 2);
  CHECK(int(cycles.image_textures.fetch(1).image_info_id) == KERNEL_IMAGE_NONE);
}

CCL_NAMESPACE_END
