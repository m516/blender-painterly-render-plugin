/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

// Card M6b B6: the graph the shader-graph API builds, built here in C++ with Cycles' own calls
// (BRIEF.md:207). Every comparison is exact: two renders are compared with memcmp, so -0.0 and
// +0.0 differ, and no tolerance appears. The Python test of tests/core/test_shader_graph_api.py
// compares the graph it builds through Scene.add_shader with the same constant equivalent, so the
// two tests together are BRIEF.md:207's "renders bit for bit like the same graph built in C++".

#include <doctest/doctest.h>

#include <atomic>
#include <cstring>
#include <memory>
#include <utility>
#include <vector>

#include "cycles/shader_node_registry.h"
#include "graph/node_type.h"
#include "painterly/integrator/buffers.h"
#include "painterly/integrator/path_trace.h"
#include "painterly/kernel/bvh/bvh.h"
#include "painterly/kernel/camera/camera.h"
#include "painterly/kernel/svm/hit_material.h"
#include "painterly/kernel/svm/shader_data.h"
#include "painterly/scene/device_scene.h"
#include "painterly/scene/scene.h"
#include "painterly/util/thread_pool.h"
#include "scene/shader_graph.h"
#include "scene/shader_nodes.h"

CCL_NAMESPACE_BEGIN

namespace {

// The image side (card M6b B6 step 5: SIDE = 8). One pass on one thread, as the Python test
// renders.
constexpr int SIDE = 8;
constexpr int PASSES = 1;
// The primary hit of the per-hit case: pixel (row 4, col 4), as the card fixes it.
constexpr int HIT_ROW = 4;
constexpr int HIT_COL = 4;
// The plane z = -4 (card step 5), reached by every primary ray of the smallpaint camera.
constexpr double PLANE_D = 4.0;
// Emission colour (1, 1, 1) times the Math node's product 0.5 * 0.5 = 0.25 (exact in float32).
constexpr double EMISSION_VALUE = 0.25;
// The Math node's operands, both dyadic (exact in float32).
constexpr float MATH_OPERAND = 0.5f;

KernelPainterlyLobe lobe(const int kind, const double3 weight, const double ior = 0.0)
{
  KernelPainterlyLobe l{};
  l.kind = kind;
  l.weight = weight;
  l.ior = ior;
  return l;
}

// The math node of card step 5: multiply, no clamp, Value1 = Value2 = 0.5.
// The emission node: Color (1, 1, 1), Strength linked from the math node's Value. The two nodes
// are returned through `math` and `emission`, which point into the returned graph.
std::unique_ptr<ShaderGraph> reference_graph(ShaderNode *&math, ShaderNode *&emission)
{
  painterly_cycles_shader_node_types();
  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  const NodeType *math_type = NodeType::find(ustring("math"));
  REQUIRE(math_type != nullptr);
  const NodeType *emission_type = NodeType::find(ustring("emission"));
  REQUIRE(emission_type != nullptr);
  math = graph->create_node(math_type);
  emission = graph->create_node(emission_type);
  const SocketType *math_op = math->type->find_input(ustring("math_type"));
  REQUIRE(math_op != nullptr);
  math->set(*math_op, ustring("multiply"));
  const SocketType *clamp = math->type->find_input(ustring("use_clamp"));
  REQUIRE(clamp != nullptr);
  math->set(*clamp, false);
  math->input("Value1")->set(MATH_OPERAND);
  math->input("Value2")->set(MATH_OPERAND);
  emission->input("Color")->set(make_float3(1.0f));
  graph->connect(math->output("Value"), emission->input("Strength"));
  graph->connect(emission->output("Emission"), graph->output()->input("Surface"));
  return graph;
}

// One plane of `material` at z = -4, the smallpaint camera of SIDE x SIDE.
void build_scene(PainterlyScene &scene, const int material)
{
  scene.add_plane(make_double3(0.0, 0.0, 1.0), PLANE_D, material, -1);
  scene.set_camera_smallpaint(SIDE, SIDE);
}

// Renders the scene directly, as the render loop of test_session.cpp:186-207 (render_directly)
// does: object ids once, then the passes, on one thread. Both sides of every comparison use this
// helper.
PainterlyRenderBuffers render_one_thread(PainterlyScene &scene)
{
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  PainterlyThreadPool pool(1);
  PainterlyRenderBuffers buffers;
  buffers.reset(SIDE, SIDE);
  // PainterlyPathTrace keeps the address of the globals it is given, so they live in a local.
  const PainterlyGlobalsCPU kg = ds.globals();
  PainterlyPathTrace trace(kg, buffers, pool);
  trace.render_object_id();
  const std::atomic<bool> never_cancelled{false};
  REQUIRE(trace.render_passes(0, PASSES, never_cancelled));
  return buffers;
}

// True when the film sums and the K counts of the two renders hold the same bits.
bool bit_identical(const PainterlyRenderBuffers &a, const PainterlyRenderBuffers &b)
{
  return a.combined.size() == b.combined.size() && a.k_consumed.size() == b.k_consumed.size() &&
         std::memcmp(a.combined.data(), b.combined.data(), a.combined.size() * sizeof(double)) ==
             0 &&
         std::memcmp(a.k_consumed.data(),
                     b.k_consumed.data(),
                     a.k_consumed.size() * sizeof(uint64_t)) == 0;
}

double sum(const std::vector<double> &values)
{
  double total = 0.0;
  for (const double v : values) {
    total += v;
  }
  return total;
}

}  // namespace

TEST_CASE("shader graph api: the C++ graph renders bit-identically to its constant equivalent")
{
  PainterlyScene node_scene;
  ShaderNode *math = nullptr;
  ShaderNode *emission = nullptr;
  build_scene(
      node_scene,
      node_scene.add_node_material(node_scene.add_shader(reference_graph(math, emission))));
  const PainterlyRenderBuffers node_render = render_one_thread(node_scene);

  PainterlyScene constant_scene;
  build_scene(constant_scene,
              constant_scene.add_material({lobe(LOBE_DIFFUSE, make_double3(0.0), 0.0)},
                                          make_double3(EMISSION_VALUE)));
  const PainterlyRenderBuffers constant_render = render_one_thread(constant_scene);

  // Premise: the scene renders something, so bit equality is not vacuous.
  REQUIRE(sum(node_render.combined) > 0.0);
  CHECK(bit_identical(node_render, constant_render));
}

TEST_CASE("shader graph api: the collector gives the derived lobe list and emission")
{
  ShaderNode *math = nullptr;
  ShaderNode *emission = nullptr;
  PainterlyScene scene;
  const int material = scene.add_node_material(scene.add_shader(reference_graph(math, emission)));
  build_scene(scene, material);
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const PainterlyGlobalsCPU kg = ds.globals();

  const PainterlyRay ray = painterly_camera_generate_ray(&kg, HIT_ROW, HIT_COL, 0, true);
  PainterlyIntersection isect;
  REQUIRE(painterly_scene_intersect(&kg, ray, &isect));
  // painterly_hit_material takes the ray as it was before the hit (path.h, B4 Opus ruling 2).
  ShaderData sd;
  PainterlySvmMaterial svm{};
  painterly_hit_material(&kg, ray, isect, kg.materials[material], &sd, &svm);

  CHECK(svm.num_lobes == 1);
  CHECK(svm.lobes[0].kind == LOBE_DIFFUSE);
  CHECK(svm.lobes[0].weight.x == 0.0);
  CHECK(svm.lobes[0].weight.y == 0.0);
  CHECK(svm.lobes[0].weight.z == 0.0);
  CHECK(svm.emission.x == EMISSION_VALUE);
  CHECK(svm.emission.y == EMISSION_VALUE);
  CHECK(svm.emission.z == EMISSION_VALUE);
}

// Card V1X-VECCURVES step 2: the Vector Curves node's `curves` is a VECTOR_ARRAY
// (VectorCurvesNode.inc:5), which the binding converts as it converts COLOR_ARRAY (python.cpp).
TEST_CASE("shader graph api: the vector curves node takes its curves as a VECTOR_ARRAY")
{
  painterly_cycles_shader_node_types();
  const NodeType *type = NodeType::find(ustring("vector_curves"));
  REQUIRE(type != nullptr);
  const SocketType *curves = type->find_input(ustring("curves"));
  REQUIRE(curves != nullptr);
  CHECK(curves->type == SocketType::VECTOR_ARRAY);
  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  ShaderNode *node = graph->create_node(type);
  array<packed_float3> values(2);
  values[0] = make_float3(0.0f, 0.25f, 0.5f);
  values[1] = make_float3(1.0f, 0.75f, 0.5f);
  node->set(*curves, values);
  CHECK(node->input("Vector") != nullptr);
  CHECK(node->output("Vector") != nullptr);
}

TEST_CASE("shader graph api: the graph holds the names the API passes")
{
  ShaderNode *math = nullptr;
  ShaderNode *emission = nullptr;
  unique_ptr<ShaderGraph> graph = reference_graph(math, emission);
  CHECK(math->type == NodeType::find(ustring("math")));
  const MathNode *typed = static_cast<const MathNode *>(math);
  CHECK(typed->get_math_type() == NODE_MATH_MULTIPLY);
  CHECK(typed->get_use_clamp() == false);
  CHECK(emission->input("Strength")->link == math->output("Value"));
  CHECK(graph->output()->input("Surface")->link == emission->output("Emission"));
}

CCL_NAMESPACE_END
