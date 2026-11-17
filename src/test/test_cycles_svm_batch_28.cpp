/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* V1X-NODES batch 28 (card 28): the Sky Texture's Nishita types through cycles_svm and the shim
 * ImageManager. Four cases:
 * - the SkyLoader's texels are the vendored SKY_*_precompute_texture() output, RGB with alpha 1
 *   (scene/image_sky.cpp:31-70, through the in-memory ImageManager of scene/image.h);
 * - NODE_TEX_SKY (kernel/svm/sky.h:199-261) for both Nishita types, with the sun disc on and off,
 *   against sky_radiance_nishita() on the same data, and the disc term really evaluated;
 * - a loader that fails gives a missing image; ImageHandle::clear() empties a handle;
 * - the OSL compile of SkyTextureNode throws (shim sky_texture_node.cpp).
 *
 * Every expected value is either the vendored function the case calls, evaluated on the same
 * float inputs, or a literal; every comparison is exact (==, or bit patterns for the texels). */

#include "cycles_svm_test_support.h"

#include <doctest/doctest.h>

#include <stdexcept>
#include <string>
#include <vector>

#include "cycles/shader_node_registry.h"
#include "graph/node_type.h"
#include "scene/image.h"
#include "scene/image_loader.h"
#include "scene/image_sky.h"
#include "scene/osl.h"
#include "scene/shader_graph.h"
#include "scene/shader_nodes.h"
#include "sky_nishita.h"

CCL_NAMESPACE_BEGIN

namespace {

/* Non-default settings: SkyTextureNode.inc defaults are 15 degrees, 100 m and densities 1, so a
 * misplaced member changes the data. Elevation and rotation are post-simplify_settings radians.
 * The disc is wide, so the sun's own direction is inside it. */
constexpr float SUN_ELEVATION = 0.25f;
constexpr float SUN_ROTATION = 2.0f;
constexpr float SUN_SIZE = 0.03125f;
constexpr float SUN_INTENSITY = 0.5f;
constexpr float ALTITUDE = 1000.0f;
constexpr float AIR_DENSITY = 1.5f;
constexpr float AEROSOL_DENSITY = 0.5f;
constexpr float OZONE_DENSITY = 2.0f;

/* The sky image's size and channels (scene/image_sky.cpp:34-37). */
constexpr int SKY_WIDTH = 512;
constexpr int SKY_HEIGHT = 256;
constexpr int SKY_CHANNELS = 3;

/* The stack slots of one sample: the direction at 0-2, the output at 3-5. */
constexpr SVMStackOffset DIR_SLOT = 0;
constexpr SVMStackOffset OUT_SLOT = 3;

/* NODE_TEX_SKY reads the texture through image_textures and image_info (kernel/device/cpu/image.h
 * :336, 364); see test_cycles_svm_images.cpp. */
constexpr int IMAGE_FETCHES_PER_SAMPLE = 2;

constexpr int NUM_DIRS = 5;

PainterlySvmTestProgram new_program()
{
  PainterlySvmTestProgram program;
  const int start = program.size();
  program.set_jump(0, start, start, start);
  return program;
}

/* SkyTextureNode::simplify_settings() of the image path: the sky image is interpolated linearly
 * and extended (scene/shader_nodes.cpp:999-1001). */
ImageParams sky_params()
{
  ImageParams result;
  result.interpolation = INTERPOLATION_LINEAR;
  result.extension = EXTENSION_EXTEND;
  return result;
}

std::unique_ptr<SkyLoader> sky_loader(const bool multiple)
{
  return std::make_unique<SkyLoader>(
      multiple, SUN_ELEVATION, ALTITUDE, AIR_DENSITY, AEROSOL_DENSITY, OZONE_DENSITY);
}

/* Points the kernel arrays image_textures and image_info of `globals` at `manager`'s. */
void bind_images(KernelGlobalsCPU &globals, const ImageManager &manager)
{
  globals.image_textures.data = manager.get_image_textures().data();
  globals.image_textures.width = int(manager.get_image_textures().size());
  globals.image_info.data = manager.get_image_info().data();
  globals.image_info.width = int(manager.get_image_info().size());
}

/* The Nishita data words of SkyTextureNode::compile, as sky_texture_precompute_nishita() computes
 * them
 * (third_party/cycles/fragments/scene/shader_nodes_cpp/function/sky_texture_precompute_nishita.inc):
 * the two sun pixels, the elevation, the rotation, the angular diameter (-1 without the disc), the
 * intensity and the negated earth intersection angle. */
struct NishitaData {
  float3 pixel_bottom;
  float3 pixel_top;
  float sky_data[5];
};

NishitaData nishita_data(const bool multiple, const bool sun_disc)
{
  float bottom[3];
  float top[3];
  if (multiple) {
    SKY_multiple_scattering_precompute_sun(SUN_ELEVATION,
                                           SUN_SIZE,
                                           ALTITUDE,
                                           AIR_DENSITY,
                                           AEROSOL_DENSITY,
                                           OZONE_DENSITY,
                                           bottom,
                                           top);
  }
  else {
    SKY_single_scattering_precompute_sun(
        SUN_ELEVATION, SUN_SIZE, ALTITUDE, AIR_DENSITY, AEROSOL_DENSITY, bottom, top);
  }
  NishitaData data;
  data.pixel_bottom = make_float3(bottom[0], bottom[1], bottom[2]);
  data.pixel_top = make_float3(top[0], top[1], top[2]);
  data.sky_data[0] = SUN_ELEVATION;
  data.sky_data[1] = SUN_ROTATION;
  data.sky_data[2] = sun_disc ? SUN_SIZE : -1.0f;
  data.sky_data[3] = SUN_INTENSITY;
  data.sky_data[4] = -SKY_earth_intersection_angle(ALTITUDE);
  return data;
}

/* A loader that gives no pixels: add_image() makes a missing image (card 28, step 2). */
class FailingLoader final : public ImageLoader {
 public:
  bool load_metadata(ImageMetaData &, const ImageLoaderParams &, Progress &) override
  {
    return false;
  }
  bool load_pixels(const ImageMetaData &, void *) override
  {
    return false;
  }
  string name() const override
  {
    return "failing";
  }
  bool equals(const ImageLoader &) const override
  {
    return false;
  }
};

}  // namespace

TEST_CASE("cycles svm batch 28: the sky texture is SkyLoader's texels, RGB with alpha 1")
{
  for (const bool multiple : {false, true}) {
    ImageManager manager;
    const ImageHandle handle = manager.add_image(sky_loader(multiple), sky_params());
    REQUIRE(handle.kernel_id() == 0);

    /* load_metadata(): 512 x 256 float4 (scene/image_sky.cpp:31-41). */
    const ImageMetaData metadata = manager.metadata(handle);
    CHECK(metadata.type == IMAGE_DATA_TYPE_FLOAT4);
    CHECK(metadata.width == SKY_WIDTH);
    CHECK(metadata.height == SKY_HEIGHT);
    CHECK(manager.get_image_textures()[0].interpolation == INTERPOLATION_LINEAR);
    CHECK(manager.get_image_textures()[0].extension == EXTENSION_EXTEND);

    /* load_pixels() writes the RGB texels of the vendored precompute, stride SKY_CHANNELS. */
    std::vector<float> rgb(size_t(SKY_WIDTH) * SKY_HEIGHT * SKY_CHANNELS);
    if (multiple) {
      SKY_multiple_scattering_precompute_texture(rgb.data(),
                                                 SKY_CHANNELS,
                                                 SKY_WIDTH,
                                                 SKY_HEIGHT,
                                                 SUN_ELEVATION,
                                                 ALTITUDE,
                                                 AIR_DENSITY,
                                                 AEROSOL_DENSITY,
                                                 OZONE_DENSITY);
    }
    else {
      SKY_single_scattering_precompute_texture(rgb.data(),
                                               SKY_CHANNELS,
                                               SKY_WIDTH,
                                               SKY_HEIGHT,
                                               SUN_ELEVATION,
                                               ALTITUDE,
                                               AIR_DENSITY,
                                               AEROSOL_DENSITY,
                                               OZONE_DENSITY);
    }

    /* conform_pixels() expands RGB to RGBA with alpha 1 (util/image_metadata.cpp:484-611). */
    const vector<float4> &texels = manager.get_image_storage()[0]->floats;
    REQUIRE(texels.size() == size_t(SKY_WIDTH) * SKY_HEIGHT);
    int mismatches = 0;
    for (size_t i = 0; i < texels.size(); i++) {
      const float4 t = texels[i];
      if (__float_as_uint(t.x) != __float_as_uint(rgb[3 * i + 0]) ||
          __float_as_uint(t.y) != __float_as_uint(rgb[3 * i + 1]) ||
          __float_as_uint(t.z) != __float_as_uint(rgb[3 * i + 2]) || t.w != 1.0f)
      {
        mismatches++;
      }
    }
    CHECK(mismatches == 0);
  }
}

TEST_CASE("cycles svm batch 28: NODE_TEX_SKY is sky_radiance_nishita, both types, disc on and off")
{
  /* The sun's direction from its elevation and rotation, as the sky model places it. */
  const float3 sun_dir = spherical_to_direction(SUN_ELEVATION - M_PI_2_F, SUN_ROTATION - M_PI_2_F);
  const float3 dirs[NUM_DIRS] = {sun_dir,
                                 make_float3(0.0f, 0.0f, 1.0f),
                                 make_float3(1.0f, 0.0f, 0.0f),
                                 make_float3(0.0f, -1.0f, 0.0f),
                                 make_float3(0.6f, 0.0f, -0.8f)};

  for (const bool multiple : {false, true}) {
    ImageManager manager;
    const ImageHandle handle = manager.add_image(sky_loader(multiple), sky_params());
    const uint texture_id = uint(handle.kernel_id());
    float3 sun_radiance[2];

    for (const bool sun_disc : {true, false}) {
      KernelGlobalsCPU globals = painterly_svm_test_globals();
      /* Identity rows, as test_cycles_svm_batch_17.cpp:71-73, so the film conversion is exact. */
      globals.data.film.xyz_to_r = make_float4(1.0f, 0.0f, 0.0f, 0.0f);
      globals.data.film.xyz_to_g = make_float4(0.0f, 1.0f, 0.0f, 0.0f);
      globals.data.film.xyz_to_b = make_float4(0.0f, 0.0f, 1.0f, 0.0f);
      bind_images(globals, manager);
      const NishitaData data = nishita_data(multiple, sun_disc);
      PainterlySvmTestProgram program = new_program();

      for (int i = 0; i < NUM_DIRS; i++) {
        ShaderData sd = painterly_svm_test_shader_data(globals, 0);
        const float3 expected = sky_radiance_nishita(&globals,
                                                     &sd,
                                                     dirs[i],
                                                     0u,
                                                     data.pixel_bottom,
                                                     data.pixel_top,
                                                     data.sky_data,
                                                     texture_id);
        if (i == 0) {
          sun_radiance[sun_disc ? 0 : 1] = expected;
        }

        program.add_node(NODE_VALUE_V, SVMNodeValueV{.out_offset = DIR_SLOT, .value = dirs[i]});
        program.add_node(NODE_TEX_SKY,
                         SVMNodeTexSky{.sky_type = multiple ? NODE_SKY_MULTIPLE_SCATTERING :
                                                              NODE_SKY_SINGLE_SCATTERING,
                                       .dir_offset = DIR_SLOT,
                                       .out_offset = OUT_SLOT});
        /* svm_node_tex_sky reads SVMNodeTexSkyNishitaData with one fetch of its first word
         * (kernel/svm/sky.h:241-244), after the header's words. */
        program.expect_fetches(program.size(), 1);
        /* The twelve data words in SVMNodeTexSkyNishitaData order
         * (kernel/svm/node_types.h:790-803).
         */
        program.add_data_float(data.pixel_bottom.x);
        program.add_data_float(data.pixel_bottom.y);
        program.add_data_float(data.pixel_bottom.z);
        program.add_data_float(data.pixel_top.x);
        program.add_data_float(data.pixel_top.y);
        program.add_data_float(data.pixel_top.z);
        program.add_data_float(data.sky_data[0]);
        program.add_data_float(data.sky_data[1]);
        program.add_data_float(data.sky_data[2]);
        program.add_data_float(data.sky_data[3]);
        program.add_data_float(data.sky_data[4]);
        program.add_data_float(__uint_as_float(texture_id));
        program.check_equal3(OUT_SLOT, expected, "dir " + std::to_string(i));
      }

      program.add_node(NODE_END);
      const PainterlySvmTrace trace = painterly_svm_test_run(globals, program);
      CHECK(program.fetched_trace(trace.svm_nodes) == program.expected_trace(0));
      CHECK(trace.other_arrays == NUM_DIRS * IMAGE_FETCHES_PER_SAMPLE);
      CHECK(program.failed_checks(trace.svm_nodes) == "");
    }

    /* The sun disc adds radiance at the sun's direction, so the disc term was evaluated: with it
     * on, every channel of the sun direction is brighter than with it off. */
    CHECK(sun_radiance[0].x > sun_radiance[1].x);
    CHECK(sun_radiance[0].y > sun_radiance[1].y);
    CHECK(sun_radiance[0].z > sun_radiance[1].z);
  }
}

TEST_CASE("cycles svm batch 28: a loader that fails gives a missing image")
{
  ImageManager manager;
  const ImageHandle handle = manager.add_image(std::make_unique<FailingLoader>(), sky_params());
  CHECK(handle.kernel_id() == 0);
  REQUIRE(manager.get_image_textures().size() == 1);
  CHECK(manager.get_image_textures()[0].image_info_id == KERNEL_IMAGE_NONE);
  CHECK(manager.metadata(handle).type == IMAGE_DATA_NUM_TYPES);
}

TEST_CASE("cycles svm batch 28: ImageHandle::clear empties a handle")
{
  ImageManager manager;
  PainterlyImagePixels pixels;
  pixels.width = 1;
  pixels.height = 1;
  pixels.source_type = IMAGE_DATA_TYPE_FLOAT4;
  pixels.floats = {make_float4(0.5f, 0.5f, 0.5f, 1.0f)};
  ImageHandle handle = manager.add_image(pixels, ImageParams());
  REQUIRE(!handle.empty());
  handle.clear();
  CHECK(handle.empty());
  CHECK(handle.kernel_id() == KERNEL_IMAGE_NONE);
}

TEST_CASE("cycles svm batch 28: SkyTextureNode's OSL compile throws")
{
  painterly_cycles_shader_node_types();
  const NodeType *type = NodeType::find(ustring("sky_texture"));
  REQUIRE(type != nullptr);
  ShaderGraph graph;
  ShaderNode *sky = graph.create_node(type);
  OSLCompiler compiler{};
  CHECK_THROWS_AS(sky->compile(compiler), std::logic_error);
}

CCL_NAMESPACE_END
