/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

// The Sky Texture world of card 28 (V1X-NODES batch 28): PainterlyScene's device update of a
// world whose Sky Texture is a Nishita type, and the miss radiance it gives.
//
// * SkyTextureNode::compile adds its texture while the shader manager compiles, so the device
//   update must copy the image arrays after the compile.
// * The radiance of a miss is compared with the vendored sky_radiance_nishita() on data this test
//   derives itself.
// * The directions avoid the sun disc: its two divisions may round differently in the SVM
//   translation unit, which is compiled with Cycles' -freciprocal-math
//   (src/painterly/kernel/CMakeLists.txt:13-27). test_cycles_svm_batch_28.cpp covers the disc.
//
// Every comparison is exact (same_vec, or the bit patterns of memcmp), and no tolerance appears.

#include <doctest/doctest.h>

#include <memory>
#include <vector>

#include "bitwise.h"

#include "cycles/shader_node_registry.h"
#include "painterly/kernel/svm/background_shader.h"
#include "painterly/scene/device_scene.h"
#include "painterly/scene/scene.h"
#include "svm_eval_nodes.h"

#include "graph/node_type.h"
#include "scene/image.h"
#include "scene/image_sky.h"
#include "scene/scene.h"
#include "scene/shader.h"
#include "scene/shader_graph.h"
#include "scene/shader_nodes.h"
#include "sky_nishita.h"

CCL_NAMESPACE_BEGIN

namespace {

constexpr int SIZE = 8;

constexpr float SUN_ELEVATION = 0.25f;
constexpr float SUN_ROTATION = 0.5f; /* before simplify_settings */
constexpr float SUN_SIZE = 0.03125f;
constexpr float SUN_INTENSITY = 0.5f;
constexpr float ALTITUDE = 1000.0f;
constexpr float AIR_DENSITY = 1.5f;
constexpr float AEROSOL_DENSITY = 0.5f;
constexpr float OZONE_DENSITY = 2.0f;

constexpr int SKY_WIDTH = 512;
constexpr int SKY_HEIGHT = 256;

// A node of the graph by its Cycles type name (test_svm_world.cpp).
ShaderNode *create_node_by_name(ShaderGraph &graph, const char *type_name)
{
  painterly_cycles_shader_node_types();
  const NodeType *type = NodeType::find(ustring(type_name));
  REQUIRE(type != nullptr);
  return graph.create_node(type);
}

// The Sky Texture's settings of the card: non-default values, so a misplaced member changes the
// data. The sun disc is on.
void set_sky(SkyTextureNode &sky, const NodeSkyType type)
{
  sky.set_sky_type(type);
  sky.set_sun_disc(true);
  sky.set_sun_size(SUN_SIZE);
  sky.set_sun_intensity(SUN_INTENSITY);
  sky.set_sun_elevation(SUN_ELEVATION);
  sky.set_sun_rotation(SUN_ROTATION);
  sky.set_altitude(ALTITUDE);
  sky.set_air_density(AIR_DENSITY);
  sky.set_aerosol_density(AEROSOL_DENSITY);
  sky.set_ozone_density(OZONE_DENSITY);
}

// A world of a Sky Texture whose Color is the Background's Color. The Sky's Vector is unlinked, so
// it reads Generated, which on a miss is the geometry P (the direction).
std::unique_ptr<ShaderGraph> sky_world(const NodeSkyType type)
{
  std::unique_ptr<ShaderGraph> graph = std::make_unique<ShaderGraph>();
  ShaderNode *sky = create_node_by_name(*graph, "sky_texture");
  set_sky(*static_cast<SkyTextureNode *>(sky), type);
  ShaderNode *background = create_node_by_name(*graph, "background_shader");
  graph->connect(sky->output("Color"), background->input("Color"));
  graph->connect(background->output("Background"), graph->output()->input("Surface"));
  return graph;
}

}  // namespace

TEST_CASE("painterly svm world sky: the device update holds the texture that compile adds")
{
  PainterlyScene scene;
  scene.set_camera_smallpaint(SIZE, SIZE);
  scene.set_background_shader(scene.add_shader(sky_world(NODE_SKY_MULTIPLE_SCATTERING)));

  PainterlyDeviceScene ds;
  scene.device_update(ds);
  REQUIRE(ds.cycles_image_textures.size() == 1);
  REQUIRE(ds.cycles_image_info.size() == 1);
  CHECK(ds.cycles_image_info[0].width == SKY_WIDTH);
  CHECK(ds.cycles_image_info[0].height == SKY_HEIGHT);
  CHECK(ds.globals().cycles->image_textures.width == 1);
}

TEST_CASE("painterly svm world sky: a Sky world is sky_radiance_nishita on data of its own")
{
  // All five are outside the disc: with rotation 0.5 the sun is near (0.46, 0.85, 0.25).
  const double3 dirs[5] = {make_double3(0.0, 0.0, 1.0),
                           make_double3(1.0, 0.0, 0.0),
                           make_double3(0.0, -1.0, 0.0),
                           normalize(make_double3(0.6, 0.0, -0.8)),
                           normalize(make_double3(0.0, 0.8, 0.6))};

  for (const NodeSkyType type : {NODE_SKY_SINGLE_SCATTERING, NODE_SKY_MULTIPLE_SCATTERING}) {
    const bool multiple = type == NODE_SKY_MULTIPLE_SCATTERING;
    PainterlyScene scene;
    scene.set_camera_smallpaint(SIZE, SIZE);
    scene.set_background_shader(scene.add_shader(sky_world(type)));

    PainterlyDeviceScene ds;
    scene.device_update(ds);
    REQUIRE(ds.cycles_image_textures.size() == 1);
    const PainterlyGlobalsCPU globals = ds.globals();
    const PainterlyGlobals kg = &globals;

    // The reference data: the settings as simplify_settings() leaves them, then the vendored
    // precompute on them, as sky_texture_precompute_nishita() does.
    ShaderGraph scratch;
    SkyTextureNode &reference = *static_cast<SkyTextureNode *>(
        create_node_by_name(scratch, "sky_texture"));
    set_sky(reference, type);
    reference.simplify_settings(nullptr);
    const float elevation = reference.get_sun_elevation();
    const float rotation = reference.get_sun_rotation();
    const float sun_size = reference.get_sun_size();

    float bottom[3];
    float top[3];
    if (multiple) {
      SKY_multiple_scattering_precompute_sun(
          elevation, sun_size, ALTITUDE, AIR_DENSITY, AEROSOL_DENSITY, OZONE_DENSITY, bottom, top);
    }
    else {
      SKY_single_scattering_precompute_sun(
          elevation, sun_size, ALTITUDE, AIR_DENSITY, AEROSOL_DENSITY, bottom, top);
    }
    const float3 pixel_bottom = make_float3(bottom[0], bottom[1], bottom[2]);
    const float3 pixel_top = make_float3(top[0], top[1], top[2]);
    const float sky_data[5] = {
        elevation, rotation, sun_size, SUN_INTENSITY, -SKY_earth_intersection_angle(ALTITUDE)};

    ImageManager reference_images;
    ImageParams params;
    params.interpolation = INTERPOLATION_LINEAR;
    params.extension = EXTENSION_EXTEND;
    const ImageHandle texture = reference_images.add_image(
        std::make_unique<SkyLoader>(
            multiple, elevation, ALTITUDE, AIR_DENSITY, AEROSOL_DENSITY, OZONE_DENSITY),
        params);
    KernelGlobalsCPU reference_globals;
    reference_globals.data = globals.cycles->data;
    reference_globals.image_textures.data = reference_images.get_image_textures().data();
    reference_globals.image_textures.width = int(reference_images.get_image_textures().size());
    reference_globals.image_info.data = reference_images.get_image_info().data();
    reference_globals.image_info.width = int(reference_images.get_image_info().size());

    std::vector<double3> seen;
    for (const double3 &dir : dirs) {
      ShaderData sd{};
      const double3 a = painterly_svm_background_radiance(
          kg, dir, ds.data.background.cycles_shader, &sd);
      seen.push_back(a);

      // The setup's float direction, which the Generated coordinate reads.
      const float3 d = sd.P;
      ShaderData sd_reference{};
      const float3 c = sky_radiance_nishita(&reference_globals,
                                            &sd_reference,
                                            d,
                                            0u,
                                            pixel_bottom,
                                            pixel_top,
                                            sky_data,
                                            uint(texture.kernel_id()));
      CHECK(same_vec(a, make_double3(double(c.x), double(c.y), double(c.z))));
    }

    // The sky is not constant over the five directions: at least four distinct radiances.
    std::vector<double3> distinct;
    for (const double3 &v : seen) {
      bool found = false;
      for (const double3 &u : distinct) {
        found = found || same_vec(u, v);
      }
      if (!found) {
        distinct.push_back(v);
      }
    }
    CHECK(distinct.size() >= 4);
  }
}

CCL_NAMESPACE_END
