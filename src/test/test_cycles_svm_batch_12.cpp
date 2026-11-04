/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* Node batch 12 (card M6b-N12): the doctests of the two mixers' lobe lists and of the Background
 * node's world radiance. The two mixers are golden-tested by B9 scenes
 * (tests/blender_it/golden_batch_12_scenes.py), and the Background node by these cases, because a
 * world is what the node means on a miss and B9's plane covers every pixel (N12 card, `## Open for
 * Opus` 2; Opus ruling 2).
 *
 * The Mix and Add cases build their graph in C++ as their Cycles type, compile it with
 * PainterlyShaderManager, evaluate it at a surface hit
 * (svm_eval_nodes<painterly_svm_surface_feature_mask>) and collect the lobes with
 * painterly_svm_collect, as batch 11's cases do. The expected lobes are the closure policy's rows
 * (T6.7 "The closure policy", docs/handoff/drafts/M6a/T6.7-svm-closures.md:175-208). Every input
 * is dyadic, so each product is exact in float32 and in the collector's double arithmetic
 * (T6.7:218-232). The Background case evaluates B5's painterly_svm_background_radiance on a miss,
 * as test_svm_world.cpp does.
 *
 * Each expected value is derived in the comment beside its CHECK, and no tolerance appears. */

#include "cycles_svm_test_support.h"

#include "cycles/shader_node_registry.h"
#include "painterly/kernel/svm/background_shader.h"
#include "painterly/kernel/svm/collect.h"
#include "painterly/scene/device_scene.h"
#include "painterly/scene/scene.h"
#include "painterly/scene/svm/shader_manager.h"

#include "graph/node_type.h"
#include "scene/scene.h"
#include "scene/shader.h"
#include "scene/shader_graph.h"
#include "scene/shader_nodes.h"

#include "util/array.h"
#include "util/progress.h"

#include <cstdio>
#include <memory>
#include <string>
#include <vector>

#include <doctest/doctest.h>

CCL_NAMESPACE_BEGIN

namespace {

/* The camera's side of the Background case, as test_svm_world.cpp sets it. */
constexpr int CAMERA_SIZE = 8;

/* A Scene whose shader_manager is a PainterlySvmTestShaderManager (cycles_svm_test_support.h). */
unique_ptr<Scene> make_scene()
{
  painterly_cycles_shader_node_types();
  unique_ptr<Scene> scene = make_unique<Scene>();
  scene->shader_manager = make_unique<PainterlySvmTestShaderManager>();
  return scene;
}

/* Creates a node from its Cycles type name (card T6.4, "Socket naming"). */
ShaderNode *create_node_by_name(ShaderGraph &graph, const char *type_name)
{
  const NodeType *type = NodeType::find(ustring(type_name));
  REQUIRE(type != nullptr);
  return graph.create_node(type);
}

/* Adds `graph` as a shader of `scene`. */
Shader *add_shader(Scene &scene, unique_ptr<ShaderGraph> &&graph)
{
  unique_ptr<Shader> shader = make_unique<Shader>();
  shader->set_graph(std::move(graph));
  shader->reference();
  scene.shaders.push_back(std::move(shader));
  return scene.shaders[scene.shaders.size() - 1];
}

/* Links output `output` of `closure` to the Surface of the graph's output, and adds the graph as a
 * shader of `scene`. */
Shader *add_surface(Scene &scene,
                    unique_ptr<ShaderGraph> &&graph,
                    ShaderNode *closure,
                    const char *output)
{
  graph->connect(closure->output(output), graph->output()->input("Surface"));
  return add_shader(scene, std::move(graph));
}

/* Compiles every shader of `scene` as Cycles' device update does (T6.5, T6.7). */
void compile(Scene &scene)
{
  Progress progress;
  PainterlySvmTestShaderManager &manager = static_cast<PainterlySvmTestShaderManager &>(
      *scene.shader_manager);
  manager.device_update_pre(nullptr, &scene.dscene, &scene, progress);
  manager.device_update_post(nullptr, &scene.dscene, &scene, progress);
  manager.device_update_lookup_tables(&scene.dscene, &scene);
}

/* The result of one evaluation at a surface hit seen head-on (N = Ng = wi = +Z). */
struct Evaluation {
  ShaderData sd;
  PainterlySvmMaterial material;
};

/* Evaluates shader `shader_id` of `scene` as surface_shader_eval() does
 * (surface_shader.h:1248-1297), then collects its lobes (collect.h). */
void evaluate(const Scene &scene, const int shader_id, Evaluation &out)
{
  KernelGlobalsCPU globals = painterly_svm_test_globals();
  PainterlyShaderManager::bind_kernel_globals(scene.dscene, globals);
  out.sd = painterly_svm_test_shader_data(globals, shader_id);
  out.sd.flag = scene.dscene.shaders[shader_id].flags;
  out.sd.N = make_float3(0.0f, 0.0f, 1.0f);
  out.sd.Ng = out.sd.N;
  out.sd.wi = out.sd.N;
  out.sd.type = PRIMITIVE_TRIANGLE;
  const KernelGlobals kg = &globals;
  svm_eval_nodes<painterly_svm_surface_feature_mask, SHADER_TYPE_SURFACE>(
      kg, nullptr, &out.sd, nullptr, PathRayVisibility(0), uint32_t(0));
  painterly_svm_collect(&out.sd, &out.material);
}

double3 d3(const float x, const float y, const float z)
{
  return make_double3(double(x), double(y), double(z));
}

KernelPainterlyLobe lobe(const int kind, const double3 weight, const double ior = 0.0)
{
  return KernelPainterlyLobe{kind, weight, ior};
}

/* One line per lobe, "<kind> <r> <g> <b> <ior>", then "emission <r> <g> <b>" and "dropped <n>".
 * %.17g reads back to the same double, so two descriptions are equal iff the materials are. */
std::string describe(const std::vector<KernelPainterlyLobe> &lobes,
                     const double3 emission,
                     const int num_dropped)
{
  const char *const kinds[] = {"none", "diffuse", "mirror", "glass", "transparent"};
  std::string text;
  char line[256];
  for (const KernelPainterlyLobe &l : lobes) {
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
  std::snprintf(
      line, sizeof(line), "emission %.17g %.17g %.17g\n", emission.x, emission.y, emission.z);
  text += line;
  text += "dropped " + std::to_string(num_dropped) + "\n";
  return text;
}

std::string describe(const PainterlySvmMaterial &material)
{
  return describe(
      std::vector<KernelPainterlyLobe>(material.lobes, material.lobes + material.num_lobes),
      material.emission,
      material.num_dropped);
}

/* Adds to `graph` a Diffuse BSDF of `color` and Roughness 0 (the smooth closure, which the policy
 * files as diffuse, batch 11's diffuse case). */
ShaderNode *make_diffuse(ShaderGraph &graph, const float3 color)
{
  ShaderNode *node = create_node_by_name(graph, "diffuse_bsdf");
  node->input("Color")->set(color);
  node->input("Roughness")->set(0.0f);
  return node;
}

}  // namespace

/* Mix Shader, Fac 0.5 (unlinked: MixClosureNode::constant_fold's bypasses need Fac at 0 or 1, so
 * the node stays), Closure1 <- a Diffuse BSDF of (0.25, 0.5, 0.75) and Closure2 <- a Diffuse BSDF
 * of (0.5, 0.25, 0.125). Row CLOSURE_IS_BSDF_DIFFUSE: each lobe's weight is its Color times the
 * mix weight. MixClosureNode has no compile of its own (MixClosureNode.compile-SVMCompiler.inc);
 * transform_multi_closure inserts a MixClosureWeightNode, and svm_node_mix_closure writes
 * in_weight * (1 - weight) and in_weight * weight with in_weight's default 1.0f
 * (kernel/svm/closure.h:1499-1515), i.e. 0.5 and 0.5. So the lobes are (0.25, 0.5, 0.75) * 0.5 =
 * (0.125, 0.25, 0.375) and (0.5, 0.25, 0.125) * 0.5 = (0.25, 0.125, 0.0625), in that order, then
 * no emission and no drop. Every factor is dyadic, so every product is exact. */
TEST_CASE("batch 12: the mix shader")
{
  const unique_ptr<Scene> scene = make_scene();
  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  ShaderNode *mix = create_node_by_name(*graph, "mix_closure");
  ShaderNode *first = make_diffuse(*graph, make_float3(0.25f, 0.5f, 0.75f));
  ShaderNode *second = make_diffuse(*graph, make_float3(0.5f, 0.25f, 0.125f));
  graph->connect(first->output("BSDF"), mix->input("Closure1"));
  graph->connect(second->output("BSDF"), mix->input("Closure2"));
  add_surface(*scene, std::move(graph), mix, "Closure");
  compile(*scene);

  Evaluation e;
  evaluate(*scene, 0, e);
  CHECK(describe(e.material) == describe({lobe(LOBE_DIFFUSE, d3(0.125f, 0.25f, 0.375f)),
                                          lobe(LOBE_DIFFUSE, d3(0.25f, 0.125f, 0.0625f))},
                                         make_double3(0.0),
                                         0));
}

/* Add Shader, Closure1 <- a Diffuse BSDF of (0.25, 0.5, 0.75) and Closure2 <- a Diffuse BSDF of
 * (0.5, 0.25, 0.125); the type has no Fac (AddClosureNode.inc:3-7). With no Fac,
 * transform_multi_closure passes weight_out straight through, and at the root it is null, so each
 * closure's SurfaceMixWeight is set to weight_value + 1.0f = 1.0
 * (scene/shader_graph.cpp:1183-1187). So the lobes are the two Colors at full strength, in that
 * order, then no emission and no drop. */
TEST_CASE("batch 12: the add shader")
{
  const unique_ptr<Scene> scene = make_scene();
  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  ShaderNode *add = create_node_by_name(*graph, "add_closure");
  ShaderNode *first = make_diffuse(*graph, make_float3(0.25f, 0.5f, 0.75f));
  ShaderNode *second = make_diffuse(*graph, make_float3(0.5f, 0.25f, 0.125f));
  graph->connect(first->output("BSDF"), add->input("Closure1"));
  graph->connect(second->output("BSDF"), add->input("Closure2"));
  add_surface(*scene, std::move(graph), add, "Closure");
  compile(*scene);

  Evaluation e;
  evaluate(*scene, 0, e);
  CHECK(describe(e.material) == describe({lobe(LOBE_DIFFUSE, d3(0.25f, 0.5f, 0.75f)),
                                          lobe(LOBE_DIFFUSE, d3(0.5f, 0.25f, 0.125f))},
                                         make_double3(0.0),
                                         0));
}

/* Background, Color (0.125, 0.25, 0.5) and Strength 2.0, both unlinked, as the only node of a
 * world. On a miss B5's painterly_svm_background_radiance evaluates the world's shader and returns
 * the summed Background closure weights. BackgroundNode::compile emits NODE_CLOSURE_SET_WEIGHT of
 * color * strength (the unlinked branch, BackgroundNode.compile-SVMCompiler.inc), and
 * background_setup's closure_emission_background += weight (kernel/closure/emissive.h:16-26) gives
 * (0.25, 0.5, 1.0). Both inputs are dyadic, so the product is exact. A constant world does not
 * depend on the direction, so the three fixed directions must agree. */
TEST_CASE("batch 12: the background node")
{
  painterly_cycles_shader_node_types();
  PainterlyScene scene;
  /* device_update() needs a camera, as test_svm_world.cpp's Gradient case sets one (SIZE 8 there);
   * the camera is not read by this case. */
  scene.set_camera_smallpaint(CAMERA_SIZE, CAMERA_SIZE);
  std::unique_ptr<ShaderGraph> graph = std::make_unique<ShaderGraph>();
  ShaderNode *background = create_node_by_name(*graph, "background_shader");
  background->input("Color")->set(make_float3(0.125f, 0.25f, 0.5f));
  background->input("Strength")->set(2.0f);
  graph->connect(background->output("Background"), graph->output()->input("Surface"));
  const int shader = scene.add_shader(std::move(graph));
  scene.set_background_shader(shader);

  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const PainterlyGlobalsCPU globals = ds.globals();
  const PainterlyGlobals kg = &globals;
  CHECK(ds.data.background.cycles_shader == shader);

  const double3 directions[] = {
      make_double3(0.0, 0.0, 1.0), make_double3(0.0, 1.0, 0.0), make_double3(1.0, 0.0, 0.0)};
  for (const double3 dir : directions) {
    ShaderData sd{};
    const double3 radiance = painterly_svm_background_radiance(kg, dir, shader, &sd);
    CHECK(radiance.x == 0.25);
    CHECK(radiance.y == 0.5);
    CHECK(radiance.z == 1.0);
  }
}

CCL_NAMESPACE_END
