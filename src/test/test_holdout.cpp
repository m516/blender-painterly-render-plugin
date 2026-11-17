/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* V1X-HOLDOUT (D7, SPEC §6): a Holdout shader has no lobe. A surface made only of holdout ends the
 * path with its emission and draws nothing from K, as Cycles renders it with Film > Transparent
 * off (kernel/svm/closure.h:1453-1473 sets SD_HOLDOUT and allocates no BSDF;
 * kernel/integrator/shade_surface.h:98-118). A holdout beside a lobe keeps the lobe; its share is
 * black.
 *
 * Three cases:
 * - the collector: a holdout alone sets holdout and no_lobe and gives the fallback lobe of weight
 * 0; a holdout mixed with a Diffuse keeps the diffuse lobe at its mix weight (collect.h);
 * - the path: at a primary hit on the tested object of the SPEC §9 reference scene, a holdout
 * alone gives radiance 0 and k_consumed 0, a holdout with an Emission gives that emission times
 *   emission_gain and k_consumed 0, and a Diffuse control draws from K (the fallback lobe of a
 *   holdout would draw too, so the control shows the draw is real).
 *
 * Every value is dyadic or zero, so each comparison is exact; no tolerance appears. */

#include <doctest/doctest.h>

#include <atomic>
#include <cstdint>
#include <memory>
#include <string>
#include <utility>
#include <vector>

#include "bitwise.h"
#include "cycles/shader_node_registry.h"
#include "graph/node_type.h"
#include "painterly/kernel/bvh/bvh.h"
#include "painterly/kernel/camera/camera.h"
#include "painterly/kernel/integrator/path.h"
#include "painterly/kernel/svm/collect.h"
#include "painterly/kernel/svm/hit_material.h"
#include "painterly/kernel/svm/shader_data.h"
#include "painterly/scene/device_scene.h"
#include "painterly/scene/scene.h"
#include "scene/shader_graph.h"
#include "scene/shader_nodes.h"
#include "util/string.h"

CCL_NAMESPACE_BEGIN

namespace {

/* The reference scene's knobs (src/blender/addon/sync/reference.py:72-86, SPEC §8), as in
 * test_svm_path.cpp. */
constexpr int WIDTH = 100;
constexpr int HEIGHT = 100;
constexpr int MAX_DEPTH = 20;                 /* smallpaint_painterly.cpp:190 */
constexpr double DIFFUSE_GAIN = double(0.1f); /* smallpaint_painterly.cpp:209-211 */
constexpr double EMISSION_GAIN = 2.0;         /* smallpaint_painterly.cpp:200 */
constexpr double RAY_EPSILON = double(1e-4f); /* smallpaint_painterly.cpp:39 */
constexpr double LIGHT_EMISSION = 120.0;      /* reference.py LIGHT_EMISSION */
constexpr double GLASS_IOR = 1.5;             /* reference.py:109 */
/* The object whose material the path cases replace: the left diffuse sphere (reference.py:49). */
constexpr int TESTED_OBJECT = 2;

/* The material indices of the ten SPEC §9 objects, in REFERENCE_SCENE order (reference.py:46-57).
 */
enum ReferenceObject : int {
  REF_MIRROR_SPHERE = 0,
  REF_GLASS_SPHERE = 1,
  REF_LEFT_SPHERE = 2,
  REF_BOTTOM = 3,
  REF_BACK = 4,
  REF_LEFT = 5,
  REF_RIGHT = 6,
  REF_CEILING = 7,
  REF_FRONT = 8,
  REF_LIGHT = 9,
  REF_NUM_OBJECTS = 10,
};

KernelPainterlyLobe lobe(const int kind, const double3 weight, const double ior = 0.0)
{
  KernelPainterlyLobe l{};
  l.kind = kind;
  l.weight = weight;
  l.ior = ior;
  return l;
}

double3 d3(const float x, const float y, const float z)
{
  return make_double3(double(x), double(y), double(z));
}

std::unique_ptr<ShaderGraph> new_graph()
{
  painterly_cycles_shader_node_types();
  return std::make_unique<ShaderGraph>();
}

ShaderNode *create_node_by_name(ShaderGraph &graph, const char *type_name)
{
  const NodeType *type = NodeType::find(ustring(type_name));
  REQUIRE(type != nullptr);
  return graph.create_node(type);
}

/* Connects `closure`'s output to the Surface of the graph's output node. */
std::unique_ptr<ShaderGraph> surface_graph(std::unique_ptr<ShaderGraph> graph,
                                           ShaderNode *closure,
                                           const char *output)
{
  graph->connect(closure->output(output), graph->output()->input("Surface"));
  return graph;
}

/* The Holdout alone: Surface <- Holdout. */
std::unique_ptr<ShaderGraph> holdout_graph()
{
  std::unique_ptr<ShaderGraph> graph = new_graph();
  ShaderNode *holdout = create_node_by_name(*graph, "holdout");
  return surface_graph(std::move(graph), holdout, "Holdout");
}

/* Mix Shader, Fac 0.5, of a Holdout (Closure1) and a Diffuse BSDF of (0.5, 0.25, 0.125)
 * (Closure2). */
std::unique_ptr<ShaderGraph> holdout_mix_graph()
{
  std::unique_ptr<ShaderGraph> graph = new_graph();
  ShaderNode *mix = create_node_by_name(*graph, "mix_closure");
  ShaderNode *holdout = create_node_by_name(*graph, "holdout");
  ShaderNode *diffuse = create_node_by_name(*graph, "diffuse_bsdf");
  mix->input("Fac")->set(0.5f);
  diffuse->input("Color")->set(make_float3(0.5f, 0.25f, 0.125f));
  graph->connect(holdout->output("Holdout"), mix->input("Closure1"));
  graph->connect(diffuse->output("BSDF"), mix->input("Closure2"));
  return surface_graph(std::move(graph), mix, "Closure");
}

/* Add Shader of a Holdout and an Emission of Color (0.25, 0.5, 1.0) and Strength 4, so the
 * emission is (1, 2, 4). */
std::unique_ptr<ShaderGraph> holdout_emission_graph()
{
  std::unique_ptr<ShaderGraph> graph = new_graph();
  ShaderNode *add = create_node_by_name(*graph, "add_closure");
  ShaderNode *holdout = create_node_by_name(*graph, "holdout");
  ShaderNode *emission = create_node_by_name(*graph, "emission");
  emission->input("Color")->set(make_float3(0.25f, 0.5f, 1.0f));
  emission->input("Strength")->set(4.0f);
  graph->connect(holdout->output("Holdout"), add->input("Closure1"));
  graph->connect(emission->output("Emission"), add->input("Closure2"));
  return surface_graph(std::move(graph), add, "Closure");
}

/* A Diffuse BSDF of (0.5, 0.25, 0.125): the control, which draws from K. */
std::unique_ptr<ShaderGraph> diffuse_graph()
{
  std::unique_ptr<ShaderGraph> graph = new_graph();
  ShaderNode *diffuse = create_node_by_name(*graph, "diffuse_bsdf");
  diffuse->input("Color")->set(make_float3(0.5f, 0.25f, 0.125f));
  return surface_graph(std::move(graph), diffuse, "BSDF");
}

/* Adds the constant materials of the reference scene, one per REFERENCE_SCENE row (reference.py
 * material_of). Returns their indices, in row order. */
std::vector<int> add_reference_materials(PainterlyScene &scene)
{
  const double3 white = make_double3(1.0);
  const double3 black = make_double3(0.0);
  std::vector<int> m(REF_NUM_OBJECTS);
  m[REF_MIRROR_SPHERE] = scene.add_material({lobe(LOBE_MIRROR, white, 0.0)}, black);
  m[REF_GLASS_SPHERE] = scene.add_material({lobe(LOBE_GLASS, white, GLASS_IOR)}, black);
  m[REF_LEFT_SPHERE] = scene.add_material({lobe(LOBE_DIFFUSE, d3(4.0f, 4.0f, 12.0f), 0.0)}, black);
  m[REF_BOTTOM] = scene.add_material({lobe(LOBE_DIFFUSE, make_double3(6.0), 0.0)}, black);
  m[REF_BACK] = scene.add_material({lobe(LOBE_DIFFUSE, make_double3(6.0), 0.0)}, black);
  m[REF_LEFT] = scene.add_material({lobe(LOBE_DIFFUSE, d3(10.0f, 2.0f, 2.0f), 0.0)}, black);
  m[REF_RIGHT] = scene.add_material({lobe(LOBE_DIFFUSE, d3(2.0f, 10.0f, 2.0f), 0.0)}, black);
  m[REF_CEILING] = scene.add_material({lobe(LOBE_DIFFUSE, make_double3(6.0), 0.0)}, black);
  m[REF_FRONT] = scene.add_material({lobe(LOBE_DIFFUSE, make_double3(6.0), 0.0)}, black);
  m[REF_LIGHT] = scene.add_material({lobe(LOBE_DIFFUSE, black, 0.0)},
                                    make_double3(LIGHT_EMISSION));
  return m;
}

/* The SPEC §9 reference geometry with ghost spheres, the camera and the reference knobs (as
 * test_svm_path.cpp's build_reference_scene). */
void build_reference_scene(PainterlyScene &scene, const std::vector<int> &materials)
{
  scene.add_sphere(make_double3(1.45, -0.75, -4.4),
                   1.05,
                   materials[REF_MIRROR_SPHERE],
                   SPHERE_GHOST,
                   -1,
                   nullptr);
  scene.add_sphere(
      make_double3(2.05, 2.0, -3.7), 0.5, materials[REF_GLASS_SPHERE], SPHERE_GHOST, -1, nullptr);
  scene.add_sphere(
      make_double3(1.95, -1.75, -3.1), 0.6, materials[REF_LEFT_SPHERE], SPHERE_GHOST, -1, nullptr);
  scene.add_plane(make_double3(-1.0, 0.0, 0.0), 2.5, materials[REF_BOTTOM], -1);
  scene.add_plane(make_double3(0.0, 0.0, 1.0), 5.5, materials[REF_BACK], -1);
  scene.add_plane(make_double3(0.0, 1.0, 0.0), 2.75, materials[REF_LEFT], -1);
  scene.add_plane(make_double3(0.0, -1.0, 0.0), 2.75, materials[REF_RIGHT], -1);
  scene.add_plane(make_double3(1.0, 0.0, 0.0), 3.0, materials[REF_CEILING], -1);
  scene.add_plane(make_double3(0.0, 0.0, -1.0), 0.5, materials[REF_FRONT], -1);
  scene.add_sphere(
      make_double3(-1.9, 0.0, -3.0), 0.5, materials[REF_LIGHT], SPHERE_GHOST, -1, nullptr);

  scene.set_camera_smallpaint(WIDTH, HEIGHT);
  scene.integrator.set_spiral_frame(SPIRAL_FRAME_SMALLPAINT);
  scene.integrator.set_max_depth(MAX_DEPTH);
  scene.integrator.set_diffuse_gain(float(DIFFUSE_GAIN));
  scene.integrator.set_emission_gain(float(EMISSION_GAIN));
  scene.integrator.set_ray_epsilon(float(RAY_EPSILON));
  scene.integrator.set_continue_after_emitter(true);
}

/* The primary pixels whose hit is material `material`, in row-major order. */
std::vector<std::pair<int, int>> primary_hits_on(const PainterlyGlobalsCPU &kg, const int material)
{
  std::vector<std::pair<int, int>> pixels;
  for (int row = 0; row < HEIGHT; row++) {
    for (int col = 0; col < WIDTH; col++) {
      const PainterlyRay ray = painterly_camera_generate_ray(&kg, row, col, 0, true);
      PainterlyIntersection isect;
      if (!painterly_scene_intersect(&kg, ray, &isect)) {
        continue;
      }
      const int hit_material = (isect.kind == HIT_TRIANGLE) ?
                                   painterly_triangle_material(&kg, isect) :
                                   kg.analytic[isect.index].material;
      if (hit_material == material) {
        pixels.push_back({row, col});
      }
    }
  }
  return pixels;
}

/* painterly_trace_pixel of pixel (row, col), pass 0, with K at the chain start of that row (the
 * film's own start, as test_svm_path.cpp's trace_one_pixel). */
PainterlyPathResult trace_one_pixel(PainterlyScene &scene, const int row, const int col)
{
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const PainterlyGlobalsCPU kg = ds.globals();
  std::vector<PainterlyPathVertex> scratch(MAX_DEPTH);
  uint64_t K = painterly_chain_start(kg.data->integrator, row, 0, 0);
  return painterly_trace_pixel(&kg, row, col, 0, &K, scratch.data());
}

/* The first primary pixel on the tested object of a reference scene whose tested material is
 * `shader` (a node material), or a constant diffuse when `shader` is -1. Returns the pixel. */
std::pair<int, int> first_pixel_on_tested_object(PainterlyScene &scene, const int material_index)
{
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const PainterlyGlobalsCPU kg = ds.globals();
  const std::vector<std::pair<int, int>> pixels = primary_hits_on(kg, material_index);
  REQUIRE(!pixels.empty());
  return pixels[0];
}

}  // namespace

TEST_CASE("holdout: a surface of holdout alone has no lobe and ends its path")
{
  /* The collector: the Holdout closure is dropped (no lobe; painterly_svm_lobe_kind is false),
   * SD_HOLDOUT is set, and the fallback lobe of weight 0 is the only lobe. The emission is zero.
   */
  PainterlyScene scene;
  painterly_cycles_shader_node_types();
  const int shader = scene.add_shader(holdout_graph());
  (void)shader;
  PainterlySvmMaterial material{};
  /* Evaluate through the same path the path tracer takes, with one ShaderData, on the reference
   * geometry: a material index whose hit is the tested object. */
  std::vector<int> materials = add_reference_materials(scene);
  materials[TESTED_OBJECT] = scene.add_node_material(shader);
  build_reference_scene(scene, materials);
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const PainterlyGlobalsCPU kg = ds.globals();
  const std::vector<std::pair<int, int>> pixels = primary_hits_on(kg, materials[TESTED_OBJECT]);
  REQUIRE(!pixels.empty());
  const PainterlyRay ray = painterly_camera_generate_ray(
      &kg, pixels[0].first, pixels[0].second, 0, true);
  PainterlyIntersection isect;
  REQUIRE(painterly_scene_intersect(&kg, ray, &isect));
  ShaderData sd;
  const PainterlyHitMaterial hit = painterly_hit_material(
      &kg, ray, isect, kg.materials[materials[TESTED_OBJECT]], &sd, &material);
  CHECK(hit.holdout);
  CHECK(material.holdout);
  CHECK(material.no_lobe);
  CHECK(material.num_dropped == 1);
  CHECK(material.num_lobes == 1);
  CHECK(material.lobes[0].kind == LOBE_DIFFUSE);
  CHECK(same_bits(material.lobes[0].weight.x, 0.0));
  CHECK(same_bits(material.emission.x, 0.0));
  CHECK(same_bits(hit.emission.x, 0.0));
}

TEST_CASE("holdout: a holdout beside a Diffuse keeps the diffuse lobe at its mix weight")
{
  /* Mix Fac 0.5: the Holdout closure gets weight 0.5 and sets SD_HOLDOUT, the Diffuse gets 0.5, so
   * the diffuse lobe is (0.5, 0.25, 0.125) * 0.5 = (0.25, 0.125, 0.0625) and the holdout is
   * dropped. The lobe exists, so no_lobe is false and the path does not end (the holdout's share
   * is black). */
  PainterlyScene scene;
  painterly_cycles_shader_node_types();
  const int shader = scene.add_shader(holdout_mix_graph());
  std::vector<int> materials = add_reference_materials(scene);
  materials[TESTED_OBJECT] = scene.add_node_material(shader);
  build_reference_scene(scene, materials);
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const PainterlyGlobalsCPU kg = ds.globals();
  const std::vector<std::pair<int, int>> pixels = primary_hits_on(kg, materials[TESTED_OBJECT]);
  REQUIRE(!pixels.empty());
  const PainterlyRay ray = painterly_camera_generate_ray(
      &kg, pixels[0].first, pixels[0].second, 0, true);
  PainterlyIntersection isect;
  REQUIRE(painterly_scene_intersect(&kg, ray, &isect));
  ShaderData sd;
  PainterlySvmMaterial material{};
  const PainterlyHitMaterial hit = painterly_hit_material(
      &kg, ray, isect, kg.materials[materials[TESTED_OBJECT]], &sd, &material);
  CHECK(material.holdout);
  CHECK(!material.no_lobe);
  CHECK(!hit.holdout);
  CHECK(material.num_dropped == 1);
  CHECK(material.num_lobes == 1);
  CHECK(material.lobes[0].kind == LOBE_DIFFUSE);
  CHECK(same_bits(material.lobes[0].weight.x, 0.25));
  CHECK(same_bits(material.lobes[0].weight.y, 0.125));
  CHECK(same_bits(material.lobes[0].weight.z, 0.0625));
}

TEST_CASE("holdout: a path that reaches a holdout surface ends there, drawing nothing from K")
{
  /* Holdout alone: the first primary hit ends the path. The radiance is the holdout's emission,
   * zero, and k_consumed is zero. A Diffuse control at the same pixel draws from K. */
  PainterlyScene holdout_scene;
  std::vector<int> holdout_materials = add_reference_materials(holdout_scene);
  holdout_materials[TESTED_OBJECT] = holdout_scene.add_node_material(
      holdout_scene.add_shader(holdout_graph()));
  build_reference_scene(holdout_scene, holdout_materials);
  const std::pair<int, int> pixel = [&] {
    PainterlyDeviceScene ds;
    holdout_scene.device_update(ds);
    const PainterlyGlobalsCPU kg = ds.globals();
    return primary_hits_on(kg, holdout_materials[TESTED_OBJECT]).at(0);
  }();
  PainterlyScene control_scene;
  std::vector<int> control_materials = add_reference_materials(control_scene);
  control_materials[TESTED_OBJECT] = control_scene.add_node_material(
      control_scene.add_shader(diffuse_graph()));
  build_reference_scene(control_scene, control_materials);

  const PainterlyPathResult held = trace_one_pixel(holdout_scene, pixel.first, pixel.second);
  CHECK(same_bits(held.radiance.x, 0.0));
  CHECK(same_bits(held.radiance.y, 0.0));
  CHECK(same_bits(held.radiance.z, 0.0));
  CHECK(held.k_consumed == 0);
  const PainterlyPathResult control = trace_one_pixel(control_scene, pixel.first, pixel.second);
  CHECK(control.k_consumed >= 1);
}

TEST_CASE("holdout: a holdout beside an Emission ends the path with the emission times gain")
{
  /* Add Shader of a Holdout and an Emission (1, 2, 4): no lobe, so the path ends with
   * (1, 2, 4) * emission_gain = (2, 4, 8) and draws nothing from K. */
  PainterlyScene scene;
  std::vector<int> materials = add_reference_materials(scene);
  materials[TESTED_OBJECT] = scene.add_node_material(scene.add_shader(holdout_emission_graph()));
  build_reference_scene(scene, materials);
  const std::pair<int, int> pixel = first_pixel_on_tested_object(scene, materials[TESTED_OBJECT]);
  const PainterlyPathResult result = trace_one_pixel(scene, pixel.first, pixel.second);
  CHECK(same_bits(result.radiance.x, 2.0));
  CHECK(same_bits(result.radiance.y, 4.0));
  CHECK(same_bits(result.radiance.z, 8.0));
  CHECK(result.k_consumed == 0);
}

CCL_NAMESPACE_END
