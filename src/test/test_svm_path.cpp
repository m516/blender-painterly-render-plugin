/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* The SVM in painterly_trace_pixel (M6b B4, painterly/kernel/svm/hit_material.h). A node material
 * is shaded by Cycles' own SVM at each hit, and its lobes and emission are sampled as SPEC §6
 * samples a constant material's.
 *
 * What is compared, and how exactly:
 * - Lobe kinds (six cases): a node material equivalent to a constant material renders the same
 *   film and the same K counts, bit for bit (memcmp), on the SPEC §9 reference geometry at 100 px
 *   and 4 passes, one thread. The constant equivalents are the closure policy's (collect.h:62-95)
 *   applied to dyadic colours, so float32 is exact and no tolerance appears.
 * - Zero closures: a Transparent BSDF of Color (0, 0, 0) gives one black diffuse lobe (collect.h:
 *   205-210); its render equals the constant black diffuse material's, K included.
 * - Per hit: at 16 primary hits on the node material, the lobe list that painterly_hit_material
 *   returns (the path's own resolution) equals the lobe list of an independent setup, SVM run and
 *   collect on a fresh ShaderData, compared through describe() with %.17g (so bit equality).
 *
 * What the per-hit case cannot catch: an error inside painterly_svm_shader_setup itself, which is
 * B3's card (test_svm_shader_data.cpp). The 16 hits are computed from the same ray, so the case
 * checks the path's resolution and the shader id, the mask, the ShaderData reset and the
 * closure budget, not the geometry the setup derives. No value here is a tolerance. */

#include <doctest/doctest.h>

#include <atomic>
#include <cstdio>
#include <cstring>
#include <memory>
#include <set>
#include <string>
#include <utility>
#include <vector>

#include "bitwise.h"
#include "cycles/shader_node_registry.h"
#include "graph/node_type.h"
#include "painterly/integrator/buffers.h"
#include "painterly/integrator/path_trace.h"
#include "painterly/kernel/bvh/bvh.h"
#include "painterly/kernel/camera/camera.h"
#include "painterly/kernel/integrator/path.h"
#include "painterly/kernel/svm/collect.h"
#include "painterly/kernel/svm/hit_material.h"
#include "painterly/kernel/svm/shader_data.h"
#include "painterly/scene/device_scene.h"
#include "painterly/scene/scene.h"
#include "painterly/util/thread_pool.h"
#include "scene/shader_graph.h"
#include "scene/shader_nodes.h"
#include "svm_eval_nodes.h" /* the test calls svm_eval_nodes() directly (V1X-SVMTU: no longer via background_shader.h) */
#include "util/string.h"

CCL_NAMESPACE_BEGIN

namespace {

/* The reference image (100 px, 4 passes, as M6b B4's card fixes; BRIEF.md:174). */
constexpr int WIDTH = 100;
constexpr int HEIGHT = 100;
constexpr int PASSES = 4;
/* The reference knobs (src/blender/addon/sync/reference.py:72-86, SPEC §8). */
constexpr int MAX_DEPTH = 20;                 /* smallpaint_painterly.cpp:190 */
constexpr double DIFFUSE_GAIN = double(0.1f); /* smallpaint_painterly.cpp:209-211 */
constexpr double EMISSION_GAIN = 2.0;         /* smallpaint_painterly.cpp:200 */
constexpr double RAY_EPSILON = double(1e-4f); /* smallpaint_painterly.cpp:39 */
/* The reference glass IOR (reference.py:109, the default `ior`). */
constexpr double GLASS_IOR = 1.5;
/* The reference light's emission (reference.py LIGHT_EMISSION, smallpaint's light). */
constexpr double LIGHT_EMISSION = 120.0;
/* The object whose material the cases replace: the left diffuse sphere (reference.py:49). */
constexpr int TESTED_OBJECT = 2;
/* The number of primary hits of the per-hit case (card M6b B4 step 9). */
constexpr int HIT_SAMPLES = 16;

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

/* The SPEC §9 reference geometry, with ghost spheres (reference.py "all"), the camera and the
 * reference knobs. materials[i] is the material of REFERENCE_SCENE row i, so the caller decides
 * what the tested object carries. */
void build_reference_scene(PainterlyScene &scene,
                           const std::vector<int> &materials,
                           const bool continue_after_emitter)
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
  scene.integrator.set_continue_after_emitter(continue_after_emitter);
}

/* Renders all passes on one thread, as test_path_trace.cpp's render_scene does. */
PainterlyRenderBuffers render_one_thread(PainterlyScene &scene)
{
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  PainterlyThreadPool pool(1);
  PainterlyRenderBuffers buffers;
  buffers.reset(WIDTH, HEIGHT);
  /* PainterlyPathTrace keeps the address of the globals it is given, so they live in a local. */
  const PainterlyGlobalsCPU kg = ds.globals();
  PainterlyPathTrace trace(kg, buffers, pool);
  const std::atomic<bool> never_cancelled{false};
  REQUIRE(trace.render_passes(0, PASSES, never_cancelled));
  return buffers;
}

/* True when the film sums and the K counts of the two renders hold the same bits (memcmp, so
 * -0.0 and +0.0 differ). */
bool bit_identical(const PainterlyRenderBuffers &a, const PainterlyRenderBuffers &b)
{
  return a.combined.size() == b.combined.size() && a.k_consumed.size() == b.k_consumed.size() &&
         std::memcmp(a.combined.data(), b.combined.data(), a.combined.size() * sizeof(double)) ==
             0 &&
         std::memcmp(a.k_consumed.data(),
                     b.k_consumed.data(),
                     a.k_consumed.size() * sizeof(uint64_t)) == 0;
}

bool any_positive(const std::vector<double> &values)
{
  for (const double v : values) {
    if (v > 0.0) {
      return true;
    }
  }
  return false;
}

/* One line per lobe, "<kind> <r> <g> <b> <ior>", then "emission <r> <g> <b>" and "dropped <n>".
 * %.17g prints a double that reads back to the same bits, so two descriptions are equal iff the
 * materials are. */
std::string describe(const PainterlySvmMaterial &material)
{
  const char *const kinds[] = {"none", "diffuse", "mirror", "glass", "transparent"};
  std::string text;
  char line[256];
  for (int i = 0; i < material.num_lobes; i++) {
    const KernelPainterlyLobe &l = material.lobes[i];
    std::snprintf(line,
                  sizeof(line),
                  "%s %.17g %.17g %.17g %.17g\n",
                  (l.kind >= 1 && l.kind <= 4) ? kinds[l.kind] : kinds[0],
                  l.weight.x,
                  l.weight.y,
                  l.weight.z,
                  l.ior);
    text += line;
  }
  std::snprintf(line,
                sizeof(line),
                "emission %.17g %.17g %.17g\n",
                material.emission.x,
                material.emission.y,
                material.emission.z);
  text += line;
  text += "dropped " + std::to_string(material.num_dropped) + "\n";
  return text;
}

/* A shader graph with the painterly closure node types registered. */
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

void set_enum(ShaderNode *node, const char *member_name, const char *enum_name)
{
  const SocketType *socket = node->type->find_input(ustring(member_name));
  REQUIRE(socket != nullptr);
  node->set(*socket, ustring(enum_name));
}

/* Connects `closure`'s output to the Surface of the graph's output node. */
std::unique_ptr<ShaderGraph> surface_graph(std::unique_ptr<ShaderGraph> graph,
                                           ShaderNode *closure,
                                           const char *output)
{
  graph->connect(closure->output(output), graph->output()->input("Surface"));
  return graph;
}

std::unique_ptr<ShaderGraph> diffuse_graph()
{
  std::unique_ptr<ShaderGraph> graph = new_graph();
  ShaderNode *diffuse = create_node_by_name(*graph, "diffuse_bsdf");
  diffuse->input("Color")->set(make_float3(0.5f, 0.25f, 0.125f));
  return surface_graph(std::move(graph), diffuse, "BSDF");
}

std::unique_ptr<ShaderGraph> mirror_graph()
{
  std::unique_ptr<ShaderGraph> graph = new_graph();
  ShaderNode *glossy = create_node_by_name(*graph, "glossy_bsdf");
  set_enum(glossy, "distribution", "ggx");
  glossy->input("Color")->set(make_float3(0.5f, 0.25f, 0.125f));
  return surface_graph(std::move(graph), glossy, "BSDF");
}

std::unique_ptr<ShaderGraph> glass_graph()
{
  std::unique_ptr<ShaderGraph> graph = new_graph();
  ShaderNode *glass = create_node_by_name(*graph, "glass_bsdf");
  set_enum(glass, "distribution", "ggx");
  glass->input("Color")->set(make_float3(0.5f, 0.25f, 1.0f));
  glass->input("IOR")->set(1.45f);
  return surface_graph(std::move(graph), glass, "BSDF");
}

std::unique_ptr<ShaderGraph> transparent_graph(const float3 color)
{
  std::unique_ptr<ShaderGraph> graph = new_graph();
  ShaderNode *transparent = create_node_by_name(*graph, "transparent_bsdf");
  transparent->input("Color")->set(color);
  return surface_graph(std::move(graph), transparent, "BSDF");
}

std::unique_ptr<ShaderGraph> emission_graph()
{
  std::unique_ptr<ShaderGraph> graph = new_graph();
  ShaderNode *emission = create_node_by_name(*graph, "emission");
  emission->input("Color")->set(make_float3(0.25f, 0.5f, 1.0f));
  emission->input("Strength")->set(4.0f);
  return surface_graph(std::move(graph), emission, "Emission");
}

/* Mix Shader, Fac 0.5, of Diffuse (0.5, 0.25, 0.125) and GGX Glossy (0.25, 0.5, 0.125). */
std::unique_ptr<ShaderGraph> mix_graph()
{
  std::unique_ptr<ShaderGraph> graph = new_graph();
  ShaderNode *mix = create_node_by_name(*graph, "mix_closure");
  ShaderNode *diffuse = create_node_by_name(*graph, "diffuse_bsdf");
  ShaderNode *glossy = create_node_by_name(*graph, "glossy_bsdf");
  set_enum(glossy, "distribution", "ggx");
  mix->input("Fac")->set(0.5f);
  diffuse->input("Color")->set(make_float3(0.5f, 0.25f, 0.125f));
  glossy->input("Color")->set(make_float3(0.25f, 0.5f, 0.125f));
  graph->connect(diffuse->output("BSDF"), mix->input("Closure1"));
  graph->connect(glossy->output("BSDF"), mix->input("Closure2"));
  return surface_graph(std::move(graph), mix, "Closure");
}

/* Checker Texture of Texture Coordinate's Object output, with Color1 (0.5, 0.25, 0.125), Color2
 * (0.25, 0.125, 0.0625) and Scale 2, into a Diffuse BSDF. Nothing folds on the host, because the
 * checker's Vector is linked. */
std::unique_ptr<ShaderGraph> checker_graph()
{
  std::unique_ptr<ShaderGraph> graph = new_graph();
  ShaderNode *tex_coord = create_node_by_name(*graph, "texture_coordinate");
  ShaderNode *checker = create_node_by_name(*graph, "checker_texture");
  ShaderNode *diffuse = create_node_by_name(*graph, "diffuse_bsdf");
  checker->input("Color1")->set(make_float3(0.5f, 0.25f, 0.125f));
  checker->input("Color2")->set(make_float3(0.25f, 0.125f, 0.0625f));
  checker->input("Scale")->set(2.0f);
  graph->connect(tex_coord->output("Object"), checker->input("Vector"));
  graph->connect(checker->output("Color"), diffuse->input("Color"));
  return surface_graph(std::move(graph), diffuse, "BSDF");
}

/* A GGX glass whose Normal input is a Combine XYZ node tilted from the sphere's normal, so the
 * closure N differs from Ng and the valid-reflection correction is taken (bsdf_util.h:399-409). */
std::unique_ptr<ShaderGraph> tilted_glass_graph()
{
  std::unique_ptr<ShaderGraph> graph = new_graph();
  ShaderNode *tilt = create_node_by_name(*graph, "combine_xyz");
  ShaderNode *glass = create_node_by_name(*graph, "glass_bsdf");
  set_enum(glass, "distribution", "ggx");
  glass->input("Color")->set(make_float3(0.5f, 0.25f, 1.0f));
  glass->input("IOR")->set(1.45f);
  tilt->input("X")->set(0.2f);
  tilt->input("Y")->set(0.0f);
  tilt->input("Z")->set(0.98f);
  graph->connect(tilt->output("Vector"), glass->input("Normal"));
  return surface_graph(std::move(graph), glass, "BSDF");
}

using GraphBuilder = std::unique_ptr<ShaderGraph> (*)();

/* The render of the reference scene with object 2 on a constant material with `lobes` and
 * `emission`, and the render with object 2 on a node material whose shader `build` makes. The
 * node material's constant fields are empty (Opus ruling 8), which is checked first. Both renders
 * must hold the same bits, K included, and the image must not be black. */
void check_node_renders_as_constant(const std::vector<KernelPainterlyLobe> &lobes,
                                    const double3 emission,
                                    const GraphBuilder build,
                                    const bool continue_after_emitter)
{
  PainterlyScene constant_scene;
  std::vector<int> constant_materials = add_reference_materials(constant_scene);
  constant_materials[TESTED_OBJECT] = constant_scene.add_material(lobes, emission);
  build_reference_scene(constant_scene, constant_materials, continue_after_emitter);

  PainterlyScene node_scene;
  std::vector<int> node_materials = add_reference_materials(node_scene);
  const int shader = node_scene.add_shader(build());
  const int node = node_scene.add_node_material(shader);
  node_materials[TESTED_OBJECT] = node;
  build_reference_scene(node_scene, node_materials, continue_after_emitter);

  /* Premise: the node material's constant lobes and emission are empty, so only the SVM can
   * give the lobes and the emission (Opus ruling 8). */
  const PainterlyMaterial &node_material = node_scene.materials[node];
  CHECK(node_material.lobes.empty());
  CHECK(same_bits(node_material.emission.x, 0.0));
  CHECK(same_bits(node_material.emission.y, 0.0));
  CHECK(same_bits(node_material.emission.z, 0.0));

  const PainterlyRenderBuffers constant_render = render_one_thread(constant_scene);
  const PainterlyRenderBuffers node_render = render_one_thread(node_scene);
  CHECK(any_positive(constant_render.combined));
  CHECK(bit_identical(node_render, constant_render));
}

/* The primary hits (pass 0, jittered, as the path's first ray) on material `material`, in
 * row-major order. */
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

}  // namespace

TEST_CASE("painterly svm path: a Diffuse BSDF node renders as its constant diffuse material")
{
  check_node_renders_as_constant(
      {lobe(LOBE_DIFFUSE, d3(0.5f, 0.25f, 0.125f))}, make_double3(0.0), diffuse_graph, true);
}

TEST_CASE("painterly svm path: a Glossy GGX node renders as its constant mirror material")
{
  check_node_renders_as_constant(
      {lobe(LOBE_MIRROR, d3(0.5f, 0.25f, 0.125f))}, make_double3(0.0), mirror_graph, true);
}

TEST_CASE("painterly svm path: a Glass BSDF node renders as its constant glass material")
{
  check_node_renders_as_constant({lobe(LOBE_GLASS, d3(0.5f, 0.25f, 1.0f), double(1.45f))},
                                 make_double3(0.0),
                                 glass_graph,
                                 true);
}

TEST_CASE(
    "painterly svm path: a Transparent BSDF node renders as its constant transparent material")
{
  check_node_renders_as_constant(
      {lobe(LOBE_TRANSPARENT, d3(0.5f, 0.5f, 0.25f))},
      make_double3(0.0),
      [] { return transparent_graph(make_float3(0.5f, 0.5f, 0.25f)); },
      true);
}

TEST_CASE("painterly svm path: an Emission node renders as its constant emitter, which ends paths")
{
  /* Emission: Color * Strength = (1, 2, 4), and no closure gives a lobe, so the material is one
   * diffuse lobe of weight 0 with that emission (SPEC §6). continue_after_emitter is false, so
   * the emitter rule is tested. */
  check_node_renders_as_constant(
      {lobe(LOBE_DIFFUSE, make_double3(0.0))}, make_double3(1.0, 2.0, 4.0), emission_graph, false);
}

TEST_CASE("painterly svm path: a Mix Shader node renders as its two constant lobes, in order")
{
  check_node_renders_as_constant({lobe(LOBE_DIFFUSE, d3(0.25f, 0.125f, 0.0625f)),
                                  lobe(LOBE_MIRROR, d3(0.125f, 0.25f, 0.0625f))},
                                 make_double3(0.0),
                                 mix_graph,
                                 true);
}

TEST_CASE("painterly svm path: a node with zero closures renders as a black diffuse lobe")
{
  /* A Transparent BSDF of Color 0 allocates no closure (bsdf_transparent.h:16-26), so the
   * collector gives one black diffuse lobe (collect.h:205-210). Its constant equivalent is that
   * lobe, and the K counts must agree: the fallback lobe draws from K, as the constant one does.
   */
  check_node_renders_as_constant(
      {lobe(LOBE_DIFFUSE, make_double3(0.0))},
      make_double3(0.0),
      [] { return transparent_graph(make_float3(0.0f)); },
      true);

  /* Premise: at the first primary hit of the node material, the collector gives exactly that
   * lobe. */
  PainterlyScene scene;
  std::vector<int> materials = add_reference_materials(scene);
  materials[TESTED_OBJECT] = scene.add_node_material(
      scene.add_shader(transparent_graph(make_float3(0.0f))));
  build_reference_scene(scene, materials, true);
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
  PainterlySvmMaterial svm{};
  painterly_hit_material(&kg, ray, isect, kg.materials[materials[TESTED_OBJECT]], &sd, &svm);
  CHECK(svm.num_lobes == 1);
  CHECK(svm.lobes[0].kind == LOBE_DIFFUSE);
  CHECK(same_bits(svm.lobes[0].weight.x, 0.0));
  CHECK(same_bits(svm.lobes[0].weight.y, 0.0));
  CHECK(same_bits(svm.lobes[0].weight.z, 0.0));
  CHECK(sd.num_closure == 0);
}

TEST_CASE("painterly svm path: a checker of the object coordinates gives each hit its own lobes")
{
  PainterlyScene scene;
  std::vector<int> materials = add_reference_materials(scene);
  const int node = scene.add_node_material(scene.add_shader(checker_graph()));
  materials[TESTED_OBJECT] = node;
  build_reference_scene(scene, materials, true);
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const PainterlyGlobalsCPU kg = ds.globals();

  const std::vector<std::pair<int, int>> pixels = primary_hits_on(kg, node);
  REQUIRE(pixels.size() >= HIT_SAMPLES);
  const size_t stride = pixels.size() / HIT_SAMPLES;
  REQUIRE(stride >= 1);

  std::set<std::string> distinct;
  for (int i = 0; i < HIT_SAMPLES; i++) {
    const std::pair<int, int> pixel = pixels[size_t(i) * stride];
    const PainterlyRay ray = painterly_camera_generate_ray(
        &kg, pixel.first, pixel.second, 0, true);
    PainterlyIntersection isect;
    REQUIRE(painterly_scene_intersect(&kg, ray, &isect));

    /* The path's own resolution, the function painterly_trace_pixel calls. */
    ShaderData sd;
    PainterlySvmMaterial path_svm{};
    const PainterlyHitMaterial hit = painterly_hit_material(
        &kg, ray, isect, kg.materials[node], &sd, &path_svm);
    CHECK(hit.lobes == path_svm.lobes);
    CHECK(hit.num_lobes == path_svm.num_lobes);

    /* The independent reference: a fresh ShaderData, the setup, the vendored SVM and the
     * collector, with nothing of the path's code. */
    ShaderData sd2{};
    painterly_svm_shader_setup(&kg, ray, isect, kg.materials[node].cycles_shader, &sd2);
    svm_eval_nodes<painterly_svm_surface_feature_mask, SHADER_TYPE_SURFACE>(
        kg.cycles, nullptr, &sd2, nullptr, PathRayVisibility(0), uint32_t(0));
    PainterlySvmMaterial ref_svm{};
    painterly_svm_collect(&sd2, &ref_svm);

    const std::string path_text = describe(path_svm);
    CHECK(path_text == describe(ref_svm));
    distinct.insert(path_text);
  }
  /* A checker that folded on the host would give one lobe list for every hit, and this would
   * fail instead of passing vacuously. */
  CHECK(distinct.size() >= 2);
}

namespace {

/* The lobes of the vendored SVM run and the collector on a fresh ShaderData that
 * painterly_svm_shader_setup gives for `ray` at `isect`, with nothing of the path's code. */
void independent_lobes(const PainterlyGlobalsCPU &kg,
                       const PainterlyRay &ray,
                       const PainterlyIntersection &isect,
                       const int shader,
                       PainterlySvmMaterial &out)
{
  ShaderData sd{};
  painterly_svm_shader_setup(&kg, ray, isect, shader, &sd);
  svm_eval_nodes<painterly_svm_surface_feature_mask, SHADER_TYPE_SURFACE>(
      kg.cycles, nullptr, &sd, nullptr, PathRayVisibility(0), uint32_t(0));
  painterly_svm_collect(&sd, &out);
}

/* painterly_trace_pixel of pixel (row, col), pass 0, on `scene`, with K at the chain start of
 * that row (the film's own start, so the K draws match a render). */
PainterlyPathResult trace_one_pixel(PainterlyScene &scene, const int row, const int col)
{
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const PainterlyGlobalsCPU kg = ds.globals();
  std::vector<PainterlyPathVertex> scratch(painterly_scratch_vertices(kg.data->integrator));
  uint64_t K = painterly_chain_start(kg.data->integrator, row, 0, 0);
  return painterly_trace_pixel(&kg, row, col, 0, &K, scratch.data());
}

}  // namespace

TEST_CASE("painterly svm path: a checker pixel's path samples the lobes at the hit, not past it")
{
  /* painterly_trace_pixel gives painterly_hit_material the ray as it was before the hit (Opus
   * ruling 2). The checker gives a different colour one step past the hit, so the path's output
   * at such a pixel must equal the constant material of the colour at the hit, and must differ
   * from the constant material of the colour one step past it. */
  PainterlyScene node_scene;
  std::vector<int> node_materials = add_reference_materials(node_scene);
  const int node = node_scene.add_node_material(node_scene.add_shader(checker_graph()));
  node_materials[TESTED_OBJECT] = node;
  build_reference_scene(node_scene, node_materials, true);
  PainterlyDeviceScene ds;
  node_scene.device_update(ds);
  const PainterlyGlobalsCPU kg = ds.globals();
  const int shader = kg.materials[node].cycles_shader;

  const std::vector<std::pair<int, int>> pixels = primary_hits_on(kg, node);
  REQUIRE(!pixels.empty());
  bool found = false;
  for (const std::pair<int, int> pixel : pixels) {
    const PainterlyRay ray = painterly_camera_generate_ray(
        &kg, pixel.first, pixel.second, 0, true);
    PainterlyIntersection isect;
    REQUIRE(painterly_scene_intersect(&kg, ray, &isect));
    /* The ray one step past the hit: the wrong input the path must not give the setup. */
    PainterlyRay past = ray;
    past.o = ray.o + ray.d * isect.t;

    PainterlySvmMaterial at_hit{};
    PainterlySvmMaterial beyond{};
    independent_lobes(kg, ray, isect, shader, at_hit);
    independent_lobes(kg, past, isect, shader, beyond);
    if (describe(at_hit) == describe(beyond)) {
      continue;
    }
    /* The checker is one diffuse lobe, so the constant equivalents below are one lobe each. */
    REQUIRE(at_hit.num_lobes == 1);
    REQUIRE(beyond.num_lobes == 1);
    REQUIRE(at_hit.lobes[0].kind == LOBE_DIFFUSE);
    REQUIRE(beyond.lobes[0].kind == LOBE_DIFFUSE);

    PainterlyScene constant_at_hit;
    std::vector<int> at_hit_materials = add_reference_materials(constant_at_hit);
    at_hit_materials[TESTED_OBJECT] = constant_at_hit.add_material({at_hit.lobes[0]},
                                                                   make_double3(0.0));
    build_reference_scene(constant_at_hit, at_hit_materials, true);

    PainterlyScene constant_beyond;
    std::vector<int> beyond_materials = add_reference_materials(constant_beyond);
    beyond_materials[TESTED_OBJECT] = constant_beyond.add_material({beyond.lobes[0]},
                                                                   make_double3(0.0));
    build_reference_scene(constant_beyond, beyond_materials, true);

    const PainterlyPathResult path = trace_one_pixel(node_scene, pixel.first, pixel.second);
    const PainterlyPathResult expected = trace_one_pixel(
        constant_at_hit, pixel.first, pixel.second);
    const PainterlyPathResult wrong = trace_one_pixel(constant_beyond, pixel.first, pixel.second);

    /* Premise: this pixel tells the two choices apart, so the check has teeth. */
    if (same_bits(expected.radiance.x, wrong.radiance.x) &&
        same_bits(expected.radiance.y, wrong.radiance.y) &&
        same_bits(expected.radiance.z, wrong.radiance.z))
    {
      continue;
    }
    found = true;
    CHECK(same_bits(path.radiance.x, expected.radiance.x));
    CHECK(same_bits(path.radiance.y, expected.radiance.y));
    CHECK(same_bits(path.radiance.z, expected.radiance.z));
    CHECK(path.k_consumed == expected.k_consumed);
    break;
  }
  CHECK(found);
}

TEST_CASE("painterly svm path: one ShaderData serves a two-closure hit, then a one-closure hit")
{
  /* painterly_trace_pixel passes one ShaderData and one PainterlySvmMaterial to every hit of a
   * path (painterly_hit_material's scratch). Here a Mix Shader (two closures), then an Emission
   * (no closure, emission (1, 2, 4)), then a Diffuse (one closure) are evaluated on the same ray
   * and hit with the same scratch. Each hit's lobes must equal an independent setup on a fresh
   * ShaderData, and the Diffuse hit must carry no closure or emission left by the earlier hits. */
  PainterlyScene scene;
  std::vector<int> materials = add_reference_materials(scene);
  materials[TESTED_OBJECT] = scene.add_node_material(scene.add_shader(diffuse_graph()));
  const int mix = scene.add_node_material(scene.add_shader(mix_graph()));
  const int emitter = scene.add_node_material(scene.add_shader(emission_graph()));
  build_reference_scene(scene, materials, true);
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const PainterlyGlobalsCPU kg = ds.globals();

  const std::vector<std::pair<int, int>> pixels = primary_hits_on(kg, materials[TESTED_OBJECT]);
  REQUIRE(!pixels.empty());
  const PainterlyRay ray = painterly_camera_generate_ray(
      &kg, pixels[0].first, pixels[0].second, 0, true);
  PainterlyIntersection isect;
  REQUIRE(painterly_scene_intersect(&kg, ray, &isect));

  ShaderData sd{};
  PainterlySvmMaterial svm{};
  const auto hit_and_check = [&](const int material) {
    const PainterlyHitMaterial hit = painterly_hit_material(
        &kg, ray, isect, kg.materials[material], &sd, &svm);
    PainterlySvmMaterial reference{};
    independent_lobes(kg, ray, isect, kg.materials[material].cycles_shader, reference);
    CHECK(describe(svm) == describe(reference));
    CHECK(hit.num_lobes == reference.num_lobes);
    return reference;
  };

  /* Hit 1: two closures, no emission. Mix Fac 0.5 of Diffuse and GGX Glossy, in closure order. */
  const PainterlySvmMaterial mixed = hit_and_check(mix);
  CHECK(mixed.num_lobes == 2);
  CHECK(sd.num_closure == 2);

  /* Hit 2: no closure, the emission (1, 2, 4) = Color (0.25, 0.5, 1) * Strength 4 (test of
   * emission_graph). The collector gives the weight-0 diffuse fallback. */
  const PainterlySvmMaterial emitted = hit_and_check(emitter);
  CHECK(emitted.num_lobes == 1);
  CHECK(same_bits(emitted.emission.x, 1.0));
  CHECK(same_bits(emitted.emission.y, 2.0));
  CHECK(same_bits(emitted.emission.z, 4.0));

  /* Hit 3: one diffuse closure. Its lobes and emission are its own. */
  const PainterlySvmMaterial plain = hit_and_check(materials[TESTED_OBJECT]);
  CHECK(plain.num_lobes == 1);
  CHECK(plain.lobes[0].kind == LOBE_DIFFUSE);
  CHECK(sd.num_closure == 1);
  CHECK(same_bits(svm.emission.x, 0.0));
  CHECK(same_bits(svm.emission.y, 0.0));
  CHECK(same_bits(svm.emission.z, 0.0));
  CHECK(mixed.num_lobes != plain.num_lobes);
}

CCL_NAMESPACE_END

CCL_NAMESPACE_BEGIN

namespace {

/* A Principled BSDF with coat, sheen, metallic and transmission all on, so its evaluation
 * allocates several closures and the Fresnel payloads of closure_alloc_extra() (CORE-5). */
std::unique_ptr<ShaderGraph> layered_principled_graph()
{
  std::unique_ptr<ShaderGraph> graph = new_graph();
  ShaderNode *principled = create_node_by_name(*graph, "principled_bsdf");
  principled->input("Base Color")->set(make_float3(0.5f, 0.25f, 0.125f));
  principled->input("Metallic")->set(0.25f);
  principled->input("Roughness")->set(0.25f);
  principled->input("Transmission Weight")->set(0.25f);
  principled->input("Coat Weight")->set(0.5f);
  principled->input("Sheen Weight")->set(0.5f);
  return surface_graph(std::move(graph), principled, "BSDF");
}

}  // namespace

TEST_CASE("painterly svm path: a poisoned closure array changes no lobe")
{
  /* CORE-5: painterly_hit_material zeroes only the fields before the closure array
   * (painterly_svm_shader_data_clear), because the SVM writes every closure it reads. Here each
   * graph is evaluated by painterly_hit_material on a ShaderData whose every byte is first set
   * to a poison byte (0xff: NaN floats and -1 ints; 0x5a: large finite floats and positive
   * ints), and its lobes must equal the independent evaluation on a fresh ShaderData{}. The
   * graphs cover each closure family of the collector's policy, an Emission (no closure), a Mix
   * Shader, a texture and a layered Principled BSDF with Fresnel payloads. */
  using Builder = std::unique_ptr<ShaderGraph> (*)();
  const Builder builders[] = {diffuse_graph,
                              mirror_graph,
                              glass_graph,
                              []() { return transparent_graph(make_float3(0.5f, 0.25f, 1.0f)); },
                              emission_graph,
                              mix_graph,
                              checker_graph,
                              layered_principled_graph};
  const unsigned char poisons[] = {0xff, 0x5a};
  for (const Builder build : builders) {
    PainterlyScene scene;
    std::vector<int> materials = add_reference_materials(scene);
    const int node = scene.add_node_material(scene.add_shader(build()));
    materials[TESTED_OBJECT] = node;
    build_reference_scene(scene, materials, true);
    PainterlyDeviceScene ds;
    scene.device_update(ds);
    const PainterlyGlobalsCPU kg = ds.globals();
    const std::vector<std::pair<int, int>> pixels = primary_hits_on(kg, node);
    REQUIRE(pixels.size() >= HIT_SAMPLES);
    const size_t stride = pixels.size() / HIT_SAMPLES;
    for (int i = 0; i < HIT_SAMPLES; i++) {
      const std::pair<int, int> pixel = pixels[size_t(i) * stride];
      const PainterlyRay ray = painterly_camera_generate_ray(
          &kg, pixel.first, pixel.second, 0, true);
      PainterlyIntersection isect;
      REQUIRE(painterly_scene_intersect(&kg, ray, &isect));
      PainterlySvmMaterial reference{};
      independent_lobes(kg, ray, isect, kg.materials[node].cycles_shader, reference);
      for (const unsigned char poison : poisons) {
        std::unique_ptr<ShaderData> sd = std::make_unique<ShaderData>();
        std::memset(static_cast<void *>(sd.get()), poison, sizeof(ShaderData));
        PainterlySvmMaterial svm{};
        painterly_hit_material(&kg, ray, isect, kg.materials[node], sd.get(), &svm);
        CHECK(describe(svm) == describe(reference));
      }
    }
  }
}

TEST_CASE(
    "painterly svm path, bounce = cycles: Cycles-sampled glossy vertices draw no K (V1X-GLOSSY)")
{
  // The SPEC §9 reference scene with every object but the light a GGX node (a Cycles-sampled
  // closure, V1X-GLOSSY). The light ends the path (continue_after_emitter false), so no vertex is
  // diffuse, and only a diffuse vertex may draw from K (SPEC §4, §6). The render is not empty.
  PainterlyScene scene;
  std::vector<int> materials = add_reference_materials(scene);
  const int shader = scene.add_shader(mirror_graph());
  const int glossy = scene.add_node_material(shader);
  for (int i = 0; i < REF_NUM_OBJECTS; i++) {
    if (i != REF_LIGHT) {
      materials[i] = glossy;
    }
  }
  build_reference_scene(scene, materials, false);
  scene.integrator.set_bounce(BOUNCE_CYCLES);

  const PainterlyRenderBuffers buffers = render_one_thread(scene);
  CHECK(any_positive(buffers.combined));
  uint64_t draws = 0;
  for (const uint64_t k : buffers.k_consumed) {
    draws += k;
  }
  CHECK(draws == 0);
}

namespace {

/* Mix color, Fac = the Light Path output `output_name`, Color1 (0.5, 0.25, 0.125), Color2 (0.25,
 * 0.125, 0.0625), into a Diffuse BSDF. The diffuse lobe is Color1 where the output is 0 and Color2
 * where it is 1: Mix at Fac 0 or 1 returns Color1 or Color2 exactly (dyadic values). */
std::unique_ptr<ShaderGraph> light_path_mix_graph(const char *output_name)
{
  std::unique_ptr<ShaderGraph> graph = new_graph();
  ShaderNode *light = create_node_by_name(*graph, "light_path");
  ShaderNode *mix = create_node_by_name(*graph, "mix");
  ShaderNode *diffuse = create_node_by_name(*graph, "diffuse_bsdf");
  mix->input("Color1")->set(make_float3(0.5f, 0.25f, 0.125f));
  mix->input("Color2")->set(make_float3(0.25f, 0.125f, 0.0625f));
  graph->connect(light->output(output_name), mix->input("Fac"));
  graph->connect(mix->output("Color"), diffuse->input("Color"));
  return surface_graph(std::move(graph), diffuse, "BSDF");
}

}  // namespace

TEST_CASE("light path: a hit's node graph sees the camera ray through painterly_hit_material")
{
  /* R2: the node graph of a hit sees the path state of the ray that made it. The Light Path
   * node here selects Color2 only if the state's visibility carries the shadow bit, so the lobe
   * must be Color1 (Is Shadow Ray 0). This goes through painterly_hit_material, the function
   * that passes the path to the SVM (hit_material.h), which the SVM-only test cannot reach. */
  PainterlyScene scene;
  std::vector<int> materials = add_reference_materials(scene);
  const int node = scene.add_node_material(
      scene.add_shader(light_path_mix_graph("Is Shadow Ray")));
  materials[TESTED_OBJECT] = node;
  build_reference_scene(scene, materials, true);
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const PainterlyGlobalsCPU kg = ds.globals();

  const std::vector<std::pair<int, int>> pixels = primary_hits_on(kg, node);
  REQUIRE(!pixels.empty());
  const PainterlyRay ray = painterly_camera_generate_ray(
      &kg, pixels[0].first, pixels[0].second, 0, true);
  PainterlyIntersection isect;
  REQUIRE(painterly_scene_intersect(&kg, ray, &isect));
  ShaderData sd;
  PainterlySvmMaterial svm{};
  const PainterlyPathState camera = painterly_path_state_camera();
  painterly_hit_material(&kg, ray, isect, kg.materials[node], &sd, &svm, &camera);
  REQUIRE(svm.num_lobes == 1);
  CHECK(svm.lobes[0].kind == LOBE_DIFFUSE);
  /* Exact (CLAUDE.md rule 2): Mix at Fac 0 returns Color1, and the lobe weight is the closure
   * weight in double. */
  CHECK(same_vec(svm.lobes[0].weight, make_double3(0.5, 0.25, 0.125)));
}

TEST_CASE("light path: a hit after a glass refraction sees Is Glossy Ray 1")
{
  /* R2 and Cycles: path_state_next gives a refraction through smooth glass (LABEL_TRANSMIT |
   * LABEL_SINGULAR) TRANSMIT and GLOSSY visibility (kernel/integrator/path_state.h:198, :221),
   * and the surface shader reads that visibility unmasked (kernel/integrator/shade_surface.h:774,
   * :788-789; path_state_ray_visibility() masks it for intersection only,
   * kernel/integrator/intersect_closest.h:362). So Is Glossy Ray is 1 and the lobe is Color2.
   * The camera ray only places the hit; Light Path reads the state. */
  PainterlyScene scene;
  std::vector<int> materials = add_reference_materials(scene);
  const int node = scene.add_node_material(
      scene.add_shader(light_path_mix_graph("Is Glossy Ray")));
  materials[TESTED_OBJECT] = node;
  build_reference_scene(scene, materials, true);
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const PainterlyGlobalsCPU kg = ds.globals();

  const std::vector<std::pair<int, int>> pixels = primary_hits_on(kg, node);
  REQUIRE(!pixels.empty());
  const PainterlyRay ray = painterly_camera_generate_ray(
      &kg, pixels[0].first, pixels[0].second, 0, true);
  PainterlyIntersection isect;
  REQUIRE(painterly_scene_intersect(&kg, ray, &isect));
  ShaderData sd;
  PainterlySvmMaterial svm{};
  PainterlyPathState glass = painterly_path_state_camera();
  painterly_path_state_next(&glass, LOBE_GLASS);
  painterly_hit_material(&kg, ray, isect, kg.materials[node], &sd, &svm, &glass);
  REQUIRE(svm.num_lobes == 1);
  CHECK(svm.lobes[0].kind == LOBE_DIFFUSE);
  CHECK(same_vec(svm.lobes[0].weight, make_double3(0.25, 0.125, 0.0625)));
}

TEST_CASE("analytic primitives: an inside hit of a node glass is a back face, as a triangle is")
{
  /* An analytic sphere keeps its outward normal (SPEC §6, "Back faces"), and a ray from its centre
   * hits it from inside: Ng is (0, 0, 1) and wi is (0, 0, -1), so dot(Ng, wi) = -1. Shader setup
   * treats that hit as a back face, as Cycles does for a triangle (shader_data.h:116-121): it sets
   * SD_BACKFACING and negates N and Ng, so Ng faces wi and Cycles' valid-reflection correction is
   * defined (bsdf_util.h:327). The expected state is the one of a triangle back face: the same
   * ray hits a triangle at z = 1 whose geometric normal is the sphere's outward normal, so the
   * triangle's SD_BACKFACING, N and Ng are computed here, not copied. The lobe normal is the
   * authored Normal input: a back face does not negate an authored normal (SPEC §6). */
  const PainterlyRay ray{make_double3(0.0), make_double3(0.0, 0.0, 1.0)};
  const float identity[12] = {
      1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f};

  PainterlyScene sphere_scene;
  const int sphere_node = sphere_scene.add_node_material(
      sphere_scene.add_shader(tilted_glass_graph()));
  sphere_scene.add_sphere(make_double3(0.0), 1.0, sphere_node, SPHERE_EXACT, -1, nullptr);
  sphere_scene.set_camera_smallpaint(WIDTH, HEIGHT);
  PainterlyDeviceScene sphere_ds;
  sphere_scene.device_update(sphere_ds);
  const PainterlyGlobalsCPU sphere_kg = sphere_ds.globals();
  PainterlyIntersection sphere_isect;
  REQUIRE(painterly_scene_intersect(&sphere_kg, ray, &sphere_isect));
  REQUIRE(sphere_isect.kind == HIT_ANALYTIC);
  ShaderData sphere_sd;
  PainterlySvmMaterial sphere_svm{};
  const PainterlyPathState camera = painterly_path_state_camera();
  painterly_hit_material(&sphere_kg,
                         ray,
                         sphere_isect,
                         sphere_kg.materials[sphere_node],
                         &sphere_sd,
                         &sphere_svm,
                         &camera);

  /* The equivalent triangle: the square-ish triangle at z = 1 that the ray meets at (0, 0, 1). */
  PainterlyScene triangle_scene;
  const int triangle_node = triangle_scene.add_node_material(
      triangle_scene.add_shader(tilted_glass_graph()));
  const std::vector<float> vertices = {-2.0f, -2.0f, 1.0f, 2.0f, -2.0f, 1.0f, 0.0f, 2.0f, 1.0f};
  const int mesh = triangle_scene.add_mesh(vertices, {0, 1, 2}, {triangle_node}, {}, {}, {});
  triangle_scene.add_object(mesh, identity, -1);
  triangle_scene.set_camera_smallpaint(WIDTH, HEIGHT);
  PainterlyDeviceScene triangle_ds;
  triangle_scene.device_update(triangle_ds);
  const PainterlyGlobalsCPU triangle_kg = triangle_ds.globals();
  PainterlyIntersection triangle_isect;
  REQUIRE(painterly_scene_intersect(&triangle_kg, ray, &triangle_isect));
  REQUIRE(triangle_isect.kind == HIT_TRIANGLE);
  ShaderData triangle_sd;
  PainterlySvmMaterial triangle_svm{};
  painterly_hit_material(&triangle_kg,
                         ray,
                         triangle_isect,
                         triangle_kg.materials[triangle_node],
                         &triangle_sd,
                         &triangle_svm,
                         &camera);

  /* Premise, both hits: an inside hit of a back face, so Ng faces wi after shader setup. */
  CHECK((triangle_sd.flag & SD_BACKFACING) != 0);
  CHECK((sphere_sd.flag & SD_BACKFACING) != 0);
  CHECK(dot(triangle_sd.Ng, triangle_sd.wi) > 0.0f);
  CHECK(dot(sphere_sd.Ng, sphere_sd.wi) > 0.0f);
  /* The analytic back face has the triangle's state exactly: N and Ng are the negated outward
   * normal, as the triangle's are. */
  CHECK(sphere_sd.Ng.x == triangle_sd.Ng.x);
  CHECK(sphere_sd.Ng.y == triangle_sd.Ng.y);
  CHECK(sphere_sd.Ng.z == triangle_sd.Ng.z);
  CHECK(sphere_sd.N.x == triangle_sd.N.x);
  CHECK(sphere_sd.N.y == triangle_sd.N.y);
  CHECK(sphere_sd.N.z == triangle_sd.N.z);
  CHECK(sphere_sd.Ng.z == -1.0f);
  CHECK(sphere_sd.N.z == -1.0f);
  /* The glass closure's IOR is inverted on the back face, as the triangle's is (the SVM stores
   * 1/ior, kernel/svm/closure.h:816). */
  REQUIRE(sphere_svm.num_lobes == 1);
  REQUIRE(triangle_svm.num_lobes == 1);
  CHECK(sphere_svm.lobes[0].kind == LOBE_GLASS);
  CHECK(triangle_svm.lobes[0].kind == LOBE_GLASS);
  CHECK(sphere_svm.lobes[0].ior == triangle_svm.lobes[0].ior);
  CHECK(sphere_svm.lobes[0].ior == double(1.45f));
  /* The authored Normal input, normalised as the SVM normalises it. It is float32 arithmetic in
   * the Combine XYZ node, so the comparison is to the normalised float values with a bound on
   * their round-off. */
  const double3 authored = normalize(make_double3(0.2, 0.0, 0.98));
  const double3 diff = sphere_svm.lobes[0].normal - authored;
  CHECK(dot(diff, diff) < 1e-10);
  CHECK(sphere_svm.lobes[0].normal.x == triangle_svm.lobes[0].normal.x);
  CHECK(sphere_svm.lobes[0].normal.y == triangle_svm.lobes[0].normal.y);
  CHECK(sphere_svm.lobes[0].normal.z == triangle_svm.lobes[0].normal.z);
}

CCL_NAMESPACE_END
