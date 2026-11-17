/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

// Tests of the world shader on a miss (M6b B5): painterly/kernel/svm/background_shader.h, the miss
// branch of painterly_background_radiance, and PainterlyScene::set_background_shader with its
// device update. A ray that escapes the scene is shaded by Cycles' own SVM when the world carries
// a node graph (Background, Gradient), and by the constant radiance when it does not.
//
// Every comparison is exact (==, or the bit patterns of memcmp, which tells -0.0 and +0.0 apart),
// and no tolerance appears. Each expected value is derived in the comment beside its CHECK.

#include <doctest/doctest.h>

#include <atomic>
#include <cfloat>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <memory>
#include <stdexcept>
#include <utility>
#include <vector>

#include "bitwise.h"

#include "cycles/shader_node_registry.h"
#include "painterly/integrator/buffers.h"
#include "painterly/integrator/path_trace.h"
#include "painterly/kernel/camera/camera.h"
#include "painterly/kernel/integrator/path.h"
#include "painterly/kernel/light/background.h"
#include "painterly/kernel/svm/background_shader.h"
#include "painterly/scene/device_scene.h"
#include "painterly/scene/scene.h"
#include "painterly/util/thread_pool.h"
#include "svm_eval_nodes.h" /* the test calls svm_eval_nodes() directly (V1X-SVMTU: no longer via background_shader.h) */

#include "graph/node_type.h"
#include "scene/scene.h"
#include "scene/shader.h"
#include "scene/shader_graph.h"
#include "scene/shader_nodes.h"

CCL_NAMESPACE_BEGIN

namespace {

// The image is 8 x 8 (case 2 casts one primary ray per pixel of it) and renders 4 passes (case 1).
constexpr int SIZE = 8;
constexpr int PASSES = 4;
// The emission gain of case 1, set explicitly: the default of integrator.cpp:67.
constexpr float EMISSION_GAIN = 2.0f;

// A node of the graph by its Cycles type name (test_cycles_svm_closures.cpp:61-66).
ShaderNode *create_node_by_name(ShaderGraph &graph, const char *type_name)
{
  painterly_cycles_shader_node_types();
  const NodeType *type = NodeType::find(ustring(type_name));
  REQUIRE(type != nullptr);
  return graph.create_node(type);
}

// A Background world of colour `color` and the default Strength 1.0: Color * Strength on a miss.
std::unique_ptr<ShaderGraph> background_graph(const float3 color)
{
  std::unique_ptr<ShaderGraph> graph = std::make_unique<ShaderGraph>();
  ShaderNode *background = create_node_by_name(*graph, "background_shader");
  background->input("Color")->set(color);
  graph->connect(background->output("Background"), graph->output()->input("Surface"));
  return graph;
}

// True when the film sums and the K counts of the two renders hold the same bits. Copied from
// test_path_trace.cpp:88-99, which lives in that file's unnamed namespace.
bool bit_identical(const PainterlyRenderBuffers &a, const PainterlyRenderBuffers &b)
{
  return a.combined.size() == b.combined.size() && a.k_consumed.size() == b.k_consumed.size() &&
         std::memcmp(a.combined.data(), b.combined.data(), a.combined.size() * sizeof(double)) ==
             0 &&
         std::memcmp(a.k_consumed.data(),
                     b.k_consumed.data(),
                     a.k_consumed.size() * sizeof(uint64_t)) == 0;
}

// Renders `passes` passes of `globals` on one thread (test_path_trace.cpp:79-92, with the scene's
// globals in place of the fixture).
PainterlyRenderBuffers render(const PainterlyGlobalsCPU &globals, const int passes)
{
  PainterlyThreadPool pool(1);
  PainterlyRenderBuffers buffers;
  buffers.reset(SIZE, SIZE);
  PainterlyPathTrace trace(globals, buffers, pool);
  const std::atomic<bool> never_cancelled{false};
  CHECK(trace.render_passes(0, passes, never_cancelled));
  return buffers;
}

}  // namespace

TEST_CASE("painterly svm world: a Background node of a dyadic colour renders like set_background")
{
  // Scene A: the constant world (0.5, 0.25, 0.125). Scene B: the same colour as a Background node.
  // Every colour is dyadic, so its float32 value is exact, and Background's Color * Strength with
  // Strength 1.0 folds to the same double3 on the host (BackgroundNode.compile-SVMCompiler.inc).
  PainterlyScene scene_a;
  scene_a.set_camera_smallpaint(SIZE, SIZE);
  scene_a.integrator.set_emission_gain(EMISSION_GAIN);
  scene_a.set_background(make_double3(0.5, 0.25, 0.125));

  PainterlyScene scene_b;
  scene_b.set_camera_smallpaint(SIZE, SIZE);
  scene_b.integrator.set_emission_gain(EMISSION_GAIN);
  const int world = scene_b.add_shader(background_graph(make_float3(0.5f, 0.25f, 0.125f)));
  scene_b.set_background_shader(world);
  CHECK(world == 0);

  PainterlyDeviceScene ds_a;
  PainterlyDeviceScene ds_b;
  scene_a.device_update(ds_a);
  scene_b.device_update(ds_b);
  CHECK(ds_b.data.background.cycles_shader == 0);

  const PainterlyGlobalsCPU globals_a = ds_a.globals();
  const PainterlyGlobalsCPU globals_b = ds_b.globals();
  const PainterlyRenderBuffers buffers_a = render(globals_a, PASSES);
  const PainterlyRenderBuffers buffers_b = render(globals_b, PASSES);
  // Nothing renders to zero, so the equality below is not trivial.
  CHECK(buffers_a.combined[0] != 0.0);
  CHECK(bit_identical(buffers_a, buffers_b));

  // One pass of a miss is 0.0 + (E * 2.0) per channel: (0.5, 0.25, 0.125) * 2 = (1.0, 0.5, 0.25).
  // The four passes sum to (4.0, 2.0, 1.0) per pixel (film accumulation of write.h is one double
  // addition per channel, and each addition here is exact), on both sides.
  for (int p = 0; p < SIZE * SIZE; p++) {
    CHECK(buffers_b.combined[3 * p + 0] == 4.0);
    CHECK(buffers_b.combined[3 * p + 1] == 2.0);
    CHECK(buffers_b.combined[3 * p + 2] == 1.0);
  }
}

TEST_CASE(
    "painterly svm world: a Gradient world equals the vendored evaluator on the same ShaderData")
{
  PainterlyScene scene;
  scene.set_camera_smallpaint(SIZE, SIZE);
  // Shader 0: a Diffuse BSDF material, so that a setup which forgets sd->shader would run it.
  {
    std::unique_ptr<ShaderGraph> graph = std::make_unique<ShaderGraph>();
    ShaderNode *diffuse = create_node_by_name(*graph, "diffuse_bsdf");
    graph->connect(diffuse->output("BSDF"), graph->output()->input("Surface"));
    scene.add_node_material(scene.add_shader(std::move(graph)));
  }
  // Shader 1: a Gradient Texture's Color feeds a Background's Color. The Gradient's Vector input
  // is left unlinked, so it reads the Generated coordinate, which is sd->P on a miss.
  std::unique_ptr<ShaderGraph> graph = std::make_unique<ShaderGraph>();
  ShaderNode *gradient = create_node_by_name(*graph, "gradient_texture");
  ShaderNode *background = create_node_by_name(*graph, "background_shader");
  graph->connect(gradient->output("Color"), background->input("Color"));
  graph->connect(background->output("Background"), graph->output()->input("Surface"));
  const int world = scene.add_shader(std::move(graph));
  scene.set_background_shader(world);
  // The world is shader 1, not 0, so a setup that forgets sd->shader cannot pass.
  CHECK(world == 1);

  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const PainterlyGlobalsCPU globals = ds.globals();
  const PainterlyGlobals kg = &globals;
  CHECK(ds.data.background.cycles_shader == 1);

  // The 64 directions are the unjittered primary rays of the 8 x 8 camera (SPEC §7).
  std::vector<double3> seen;
  for (int row = 0; row < SIZE; row++) {
    for (int col = 0; col < SIZE; col++) {
      const PainterlyRay ray = painterly_camera_generate_ray(kg, row, col, 0, false);
      const double3 dir = normalize(ray.d);

      // (a) painterly's value, from a scratch that is deliberately dirtied first, so that a setup
      // which does not zero its output fails.
      ShaderData sd{};
      sd.num_closure = MAX_CLOSURE;
      sd.flag = SD_EMISSION;
      sd.closure_emission_background = make_float3(7.0f);
      sd.shader = 0;
      const double3 a = painterly_svm_background_radiance(kg, dir, 1, &sd);

      // (b) the reference: upstream shader_setup_from_background() (geom/shader_data.h:387-428)
      // on a fresh ShaderData, then the same evaluation.
      const float3 d = make_float3(float(dir.x), float(dir.y), float(dir.z));
      ShaderData sd2{};
      sd2.P = d;
      sd2.N = -d;
      sd2.Ng = -d;
      sd2.wi = -d;
      sd2.shader = 1;
      sd2.flag = globals.cycles->shaders.fetch(1 & SHADER_MASK).flags;
      sd2.ray_length = FLT_MAX;
      sd2.object = OBJECT_NONE;
      sd2.prim = PRIM_NONE;
      sd2.type = PRIMITIVE_NONE;
      sd2.u = 0.0f;
      sd2.v = 0.0f;
      sd2.num_closure_left = int(globals.cycles->data.max_closures);
      svm_eval_nodes<painterly_svm_background_feature_mask, SHADER_TYPE_SURFACE>(
          globals.cycles, nullptr, &sd2, nullptr, PathRayVisibility(0), uint32_t(0));
      double3 b = make_double3(0.0);
      if ((sd2.flag & SD_EMISSION) != 0) {
        b = make_double3(double(sd2.closure_emission_background.x),
                         double(sd2.closure_emission_background.y),
                         double(sd2.closure_emission_background.z));
      }

      CHECK(same_vec(a, b));
      // CORE-5: the setup zeroes only the fields before the closure array, so a ShaderData whose
      // every byte is poisoned (0xff: NaN floats, -1 ints) gives the same radiance too.
      {
        std::unique_ptr<ShaderData> poisoned = std::make_unique<ShaderData>();
        std::memset(static_cast<void *>(poisoned.get()), 0xff, sizeof(ShaderData));
        CHECK(same_vec(painterly_svm_background_radiance(kg, dir, 1, poisoned.get()), b));
      }
      // The setup fields of "the same ShaderData" (BRIEF.md:193).
      CHECK(same_bits(sd.P.x, sd2.P.x));
      CHECK(same_bits(sd.P.y, sd2.P.y));
      CHECK(same_bits(sd.P.z, sd2.P.z));
      CHECK(same_bits(sd.N.x, sd2.N.x));
      CHECK(same_bits(sd.N.y, sd2.N.y));
      CHECK(same_bits(sd.N.z, sd2.N.z));
      CHECK(same_bits(sd.Ng.x, sd2.Ng.x));
      CHECK(same_bits(sd.Ng.y, sd2.Ng.y));
      CHECK(same_bits(sd.Ng.z, sd2.Ng.z));
      CHECK(same_bits(sd.wi.x, sd2.wi.x));
      CHECK(same_bits(sd.wi.y, sd2.wi.y));
      CHECK(same_bits(sd.wi.z, sd2.wi.z));
      CHECK(same_bits(sd.ray_length, sd2.ray_length));
      CHECK(same_bits(sd.u, sd2.u));
      CHECK(same_bits(sd.v, sd2.v));
      CHECK(sd.object == sd2.object);
      CHECK(sd.prim == sd2.prim);
      CHECK(sd.type == sd2.type);
      CHECK(sd.shader == sd2.shader);
      CHECK(sd.flag == sd2.flag);

      // (c) the setup alone zeroes the closure state of a dirtied scratch: num_closure, the
      // emission and the transparency that surface_shader_eval() expects clear (collect.h:11-23).
      ShaderData sd3{};
      sd3.num_closure = MAX_CLOSURE;
      sd3.flag = SD_EMISSION;
      sd3.closure_emission_background = make_float3(7.0f);
      painterly_svm_background_setup(kg, dir, 1, &sd3);
      CHECK(sd3.num_closure == 0);
      CHECK(sd3.num_closure_left == 0);
      CHECK(same_bits(sd3.closure_emission_background.x, 0.0));
      CHECK(same_bits(sd3.closure_emission_background.y, 0.0));
      CHECK(same_bits(sd3.closure_emission_background.z, 0.0));

      // (d) the miss function normalizes its direction: 2 dir normalizes to dir bit for bit (the
      // scaling by 2 is exact), so the miss with 2 dir must give the same radiance as dir.
      const double3 scaled = make_double3(2.0 * dir.x, 2.0 * dir.y, 2.0 * dir.z);
      ShaderData sd4{};
      CHECK(same_vec(painterly_background_radiance(kg, scaled, &sd4), a));

      seen.push_back(a);
    }
  }

  // The world is not constant. Derivation: the Gradient's Fac is saturatef(P.x) (gradient.h:14-26,
  // :65). For this camera cam_point.x = ((2 row - 8) / 8) tan(fovx) (camera.h:69-77) is strictly
  // increasing in row, negative for rows 0-3 and 0 at row 4, so Fac is 0 on rows 0-4. The
  // direction is that point normalized (:87), so for rows 5-7 P.x is three distinct positive
  // values below 1. The radiance is (Fac, Fac, Fac), so there are at least four distinct double3
  // values.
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

TEST_CASE("painterly svm world: a scene without a world shader keeps the constant radiance")
{
  PainterlyScene scene;
  scene.set_camera_smallpaint(SIZE, SIZE);
  KernelPainterlyLobe lobe{};
  lobe.kind = LOBE_DIFFUSE;
  lobe.weight = make_double3(1.0, 1.0, 1.0);
  const int material = scene.add_material({lobe}, make_double3(0.0));
  scene.add_plane(make_double3(0.0, 1.0, 0.0), 0.0, material, -1);
  scene.set_background(make_double3(1.0, 2.0, 3.0));

  PainterlyDeviceScene ds;
  scene.device_update(ds);
  // The value comes from PainterlyBackground::cycles_shader's default through device_update, not
  // from the zeroed KernelPainterlyData.
  CHECK(ds.data.background.cycles_shader == -1);

  // Bind a world, then unbind it: the field returns to -1 (Opus ruling 7).
  scene.set_background_shader(scene.add_shader(background_graph(make_float3(1.0f, 1.0f, 1.0f))));
  scene.device_update(ds);
  CHECK(ds.data.background.cycles_shader == 0);
  scene.set_background_shader(-1);
  scene.device_update(ds);
  CHECK(ds.data.background.cycles_shader == -1);

  // The constant branch neither reads nor writes the scratch.
  const PainterlyGlobalsCPU globals = ds.globals();
  const PainterlyGlobals kg = &globals;
  ShaderData sd{};
  sd.num_closure = MAX_CLOSURE;
  sd.flag = SD_EMISSION;
  sd.closure_emission_background = make_float3(7.0f);
  const ShaderData before = sd;
  const double3 L = painterly_background_radiance(kg, make_double3(0.0, 0.0, -1.0), &sd);
  // The value test_path.cpp derives for the same direction, with no sun: the constant (1, 2, 3).
  CHECK(same_vec(L, make_double3(1.0, 2.0, 3.0)));
  CHECK(std::memcmp(&sd, &before, sizeof(sd)) == 0);
}

TEST_CASE("painterly svm world: an out-of-range world shader is rejected before the commit")
{
  PainterlyScene scene;
  scene.set_camera_smallpaint(SIZE, SIZE);
  scene.set_background(make_double3(1.0, 2.0, 3.0));
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const KernelPainterlyData before_data = ds.data;
  const size_t before_suns = ds.suns.size();
  const size_t before_objects = ds.objects.size();

  // The field is public, so a value outside the shader list is written directly (step 5 checks
  // it).
  scene.background.cycles_shader = 99;
  CHECK_THROWS_AS(scene.device_update(ds), std::invalid_argument);
  // The strong guarantee (device_scene.cpp:94-97): the device scene is exactly as it was.
  CHECK(std::memcmp(&ds.data, &before_data, sizeof(before_data)) == 0);
  CHECK(ds.suns.size() == before_suns);
  CHECK(ds.objects.size() == before_objects);

  // Below -1 is rejected too, and the public setter refuses the same values.
  scene.background.cycles_shader = -2;
  CHECK_THROWS_AS(scene.device_update(ds), std::invalid_argument);
  CHECK_THROWS_AS(scene.set_background_shader(0), std::invalid_argument);
  CHECK_THROWS_AS(scene.set_background_shader(-2), std::invalid_argument);
}

TEST_CASE("painterly svm world: a world's Generated input compiles as the background geometry")
{
  // The Generated coordinate of a world is NODE_GEOMETRY / NODE_GEOM_P (texture_coordinate's
  // background branch, TextureCoordinateNode.compile-SVMCompiler.inc:13-24), not the surface's
  // NODE_ATTR of ATTR_STD_GENERATED. Only the manager's background_shader makes the compiler take
  // the background branch, so the world's program must use NODE_GEOMETRY and no NODE_ATTR.
  PainterlyScene scene;
  scene.set_camera_smallpaint(SIZE, SIZE);
  std::unique_ptr<ShaderGraph> graph = std::make_unique<ShaderGraph>();
  ShaderNode *tex_coord = create_node_by_name(*graph, "texture_coordinate");
  ShaderNode *gradient = create_node_by_name(*graph, "gradient_texture");
  ShaderNode *background = create_node_by_name(*graph, "background_shader");
  graph->connect(tex_coord->output("Generated"), gradient->input("Vector"));
  graph->connect(gradient->output("Color"), background->input("Color"));
  graph->connect(background->output("Background"), graph->output()->input("Surface"));
  scene.set_background_shader(scene.add_shader(std::move(graph)));

  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const int *usage = reinterpret_cast<const int *>(&ds.cycles_device_scene().data.svm_usage);
  CHECK(usage[NODE_GEOMETRY] > 0);
  CHECK(usage[NODE_ATTR] == 0);
}

TEST_CASE("painterly svm world: one sun over a Background world adds to it, then the gain")
{
  // The world is (0.5, 0.25, 0.125) and the sun's radiance is (1, 2, 4), both dyadic. The sun's
  // disk is the hemisphere of half-angle pi/2 around the centre ray (cos(pi/2) is about 6e-17, so
  // the test is whether the centre ray is in the disk, and every pixel of this camera is). Every
  // miss radiates (world + sun) * EMISSION_GAIN per pass: (0.5 + 1, 0.25 + 2, 0.125 + 4) * 2 =
  // (3, 4.5, 8.25), and four passes sum to (12, 18, 33), with no rounding in any step.
  PainterlyScene scene;
  scene.set_camera_smallpaint(SIZE, SIZE);
  scene.integrator.set_emission_gain(EMISSION_GAIN);
  scene.set_background_shader(
      scene.add_shader(background_graph(make_float3(0.5f, 0.25f, 0.125f))));

  // The centre ray, from a first update with no sun.
  PainterlyDeviceScene first;
  scene.device_update(first);
  const PainterlyGlobalsCPU first_globals = first.globals();
  const PainterlyRay centre = painterly_camera_generate_ray(
      &first_globals, SIZE / 2, SIZE / 2, 0, false);
  const double half_turn = std::acos(-1.0);
  scene.add_sun(centre.d, half_turn, make_double3(1.0, 2.0, 4.0));

  PainterlyDeviceScene ds;
  scene.device_update(ds);
  CHECK(ds.data.background.num_suns == 1);
  const PainterlyGlobalsCPU globals = ds.globals();
  const PainterlyRenderBuffers buffers = render(globals, PASSES);
  CHECK(buffers.combined[0] != 0.0);
  for (int p = 0; p < SIZE * SIZE; p++) {
    CHECK(buffers.combined[3 * p + 0] == 12.0);
    CHECK(buffers.combined[3 * p + 1] == 18.0);
    CHECK(buffers.combined[3 * p + 2] == 33.0);
  }
}

TEST_CASE("light path: a world's Ray Depth is the missed ray's bounce plus one")
{
  // R2 and Cycles: the background shader runs with the path's flag | PATH_RAY_EMISSION
  // (kernel/integrator/shade_background.h:86-87), and Light Path's Ray Depth adds 1 when
  // PATH_RAY_EMISSION is set (kernel/svm/light_path.h:65-69). The world is a Background of Color
  // (0.5, 0.25, 0.125) whose Strength is Ray Depth, so a miss gives Color * (bounce + 1); with no
  // path (nullptr, flag 0) Ray Depth is 0. Every value is dyadic, so the comparison is exact.
  PainterlyScene scene;
  scene.set_camera_smallpaint(SIZE, SIZE);
  KernelPainterlyLobe lobe{};
  lobe.kind = LOBE_DIFFUSE;
  lobe.weight = make_double3(1.0, 1.0, 1.0);
  const int material = scene.add_material({lobe}, make_double3(0.0));
  scene.add_plane(make_double3(0.0, 1.0, 0.0), 0.0, material, -1);
  std::unique_ptr<ShaderGraph> graph = std::make_unique<ShaderGraph>();
  ShaderNode *light = create_node_by_name(*graph, "light_path");
  ShaderNode *background = create_node_by_name(*graph, "background_shader");
  background->input("Color")->set(make_float3(0.5f, 0.25f, 0.125f));
  graph->connect(light->output("Ray Depth"), background->input("Strength"));
  graph->connect(background->output("Background"), graph->output()->input("Surface"));
  scene.set_background_shader(scene.add_shader(std::move(graph)));

  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const PainterlyGlobalsCPU globals = ds.globals();
  const PainterlyGlobals kg = &globals;
  const double3 dir = make_double3(0.0, 0.0, -1.0);
  ShaderData sd;

  PainterlyPathState path = painterly_path_state_camera();
  // A camera ray that misses: bounce 0, so Ray Depth 1.
  CHECK(same_vec(painterly_background_radiance(kg, dir, &sd, &path),
                 make_double3(0.5, 0.25, 0.125)));
  // After one diffuse bounce: bounce 1, so Ray Depth 2.
  painterly_path_state_next(&path, LOBE_DIFFUSE);
  CHECK(
      same_vec(painterly_background_radiance(kg, dir, &sd, &path), make_double3(1.0, 0.5, 0.25)));
  // No path: flag 0, so Ray Depth 0 and no radiance.
  CHECK(same_vec(painterly_background_radiance(kg, dir, &sd), make_double3(0.0, 0.0, 0.0)));
}

CCL_NAMESPACE_END
