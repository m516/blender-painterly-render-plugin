/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* V1X-NODES batch 29 (IES Texture, binding revision 3): the IES slots of the core and the IES
 * Texture node's SVM evaluation, end to end through IESLightNode::compile(SVMCompiler &) (the
 * vendored fragment of scene/shader_nodes.cpp:1460-1477), the generated svm_eval_nodes()
 * (NODE_IES, kernel/svm/svm.h:487) and svm_node_ies (kernel/svm/ies.h).
 *
 * The fixture is tests/data/ies/painterly_fixture.ies (5 vertical and 5 horizontal angles, Type
 * C). Each direction's Fac is compared exactly with Strength * kernel_ies_interp
 * (kernel/util/ies.h:58-) on the same table, with the angles computed as svm_node_ies computes
 * them (kernel/svm/ies.h:20-23). The invalid table (a slot whose text does not parse, or the
 * absent slot of a node with no ies_slot) gives 100 * Strength (kernel/util/ies.h:65-66; binding
 * revision 3, correction 1). */

#include "cycles_svm_test_support.h"

#include "cycles/shader_node_registry.h"
#include "graph/node_type.h"
#include "kernel/util/ies.h"
#include "scene/light.h"
#include "scene/scene.h"
#include "scene/shader.h"
#include "scene/shader_graph.h"
#include "scene/shader_nodes.h"
#include "scene/svm.h"
#include "util/array.h"
#include "util/progress.h"

#include <doctest/doctest.h>

#include <cstring>
#include <fstream>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

CCL_NAMESPACE_BEGIN

namespace {

/* A Scene with the Painterly SVM shader manager (as test_cycles_svm_batch_27.cpp's make_scene). */
unique_ptr<Scene> make_scene()
{
  painterly_cycles_shader_node_types();
  unique_ptr<Scene> scene = make_unique<Scene>();
  scene->shader_manager = make_unique<PainterlySvmTestShaderManager>();
  return scene;
}

PainterlySvmTestShaderManager &shader_manager(Scene &scene)
{
  return static_cast<PainterlySvmTestShaderManager &>(*scene.shader_manager);
}

/* The bytes of the fixture file, as Scene.add_ies reads them. */
std::string read_fixture()
{
  std::ifstream in(PAINTERLY_IES_FIXTURE, std::ios::binary);
  REQUIRE(in.good());
  std::stringstream text;
  text << in.rdbuf();
  return text.str();
}

/* An IES node with the given Strength, read from `slot` (or no slot when `slot` is negative),
 * whose Fac is the emitted colour (a float linked to a colour socket, as Cycles' compiler converts
 * it). */
unique_ptr<ShaderGraph> ies_graph(const float strength, const int slot)
{
  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  ShaderNode *ies = graph->create_node(NodeType::find(ustring("ies_light")));
  ShaderNode *emission = graph->create_node(NodeType::find(ustring("emission")));
  REQUIRE(ies != nullptr);
  REQUIRE(emission != nullptr);
  if (slot >= 0) {
    set_ies_light_slot(*ies, slot);
  }
  ies->input("Strength")->set(strength);
  emission->input("Strength")->set(1.0f);
  graph->connect(ies->output("Fac"), emission->input("Color"));
  graph->connect(emission->output("Emission"), graph->output()->input("Surface"));
  return graph;
}

/* Adds a referenced shader with `graph` to the scene. */
void add_shader(Scene &scene, unique_ptr<ShaderGraph> &&graph)
{
  unique_ptr<Shader> shader = make_unique<Shader>();
  shader->set_graph(std::move(graph));
  shader->reference();
  scene.shaders.push_back(std::move(shader));
}

/* Prepares the unfinalized graph as test_cycles_svm_compiler.cpp's prepare_unfolded does. */
void prepare_unfolded(Scene &scene)
{
  uint id = 0;
  for (Shader *shader : scene.shaders) {
    shader->id = id++;
    shader->has_surface = true;
    ShaderNode *closure = shader->graph->output()->input("Surface")->link->parent;
    closure->input("SurfaceMixWeight")->set(1.0f);
  }
}

/* The compiled stream after device_update_post, and the kernel globals that read it with the IES
 * table `table` (the device table of the scene's LightManager, as PainterlyScene::device_update
 * binds it). */
struct Compiled {
  unique_ptr<Scene> scene;
  std::vector<float> table;
};

Compiled compile_scene(unique_ptr<Scene> scene)
{
  prepare_unfolded(*scene);
  Progress progress;
  shader_manager(*scene).device_update_post(nullptr, &scene->dscene, scene.get(), progress);
  Compiled compiled;
  compiled.table = scene->light_manager->device_table();
  compiled.scene = std::move(scene);
  return compiled;
}

/* The index of the NODE_IES header in the stream, with the struct after it. -1 when absent. */
int find_ies_header(const array<int> &words)
{
  for (int i = 0; i < int(words.size()); i++) {
    if (words[i] == int(NODE_IES)) {
      return i;
    }
  }
  return -1;
}

/* The IES table as kernel globals see it, with the scene's stream and shader. */
KernelGlobalsCPU ies_globals(const Compiled &compiled)
{
  KernelGlobalsCPU globals = painterly_svm_test_globals();
  globals.svm_nodes.data = reinterpret_cast<const uint *>(compiled.scene->dscene.svm_nodes.data());
  globals.svm_nodes.width = int(compiled.scene->dscene.svm_nodes.size());
  globals.shaders.data = compiled.scene->dscene.shaders.data();
  globals.shaders.width = int(compiled.scene->dscene.shaders.size());
  globals.data = compiled.scene->dscene.data;
  globals.ies.data = compiled.table.data();
  globals.ies.width = int(compiled.table.size());
  return globals;
}

/* The eight directions of the cases: the horizon in eight compass steps, two above and one below.
 */
const float3 DIRECTIONS[8] = {
    make_float3(1.0f, 0.0f, 1.0f),
    make_float3(0.0f, 1.0f, 1.0f),
    make_float3(-1.0f, 0.0f, 1.0f),
    make_float3(0.0f, -1.0f, 1.0f),
    make_float3(1.0f, 1.0f, 1.0f),
    make_float3(-0.3f, 0.7f, 0.4f),
    make_float3(0.3f, -0.7f, 0.4f),
    make_float3(0.0f, 0.0f, -1.0f),
};

/* svm_node_ies on a stack that holds `dir` at the node's vector offset (the Vector input is
 * unlinked, so the compiled program would have stored its default there), and the node's Fac.
 * Strength is read from the node itself: an unlinked float input is encoded in SVMInputFloat
 * (svm/types.h). */
float evaluate_fac(const KernelGlobalsCPU &globals, const SVMNodeIES &node, const float3 dir)
{
  float stack[SVM_STACK_SIZE] = {};
  stack[node.vector_offset + 0] = dir.x;
  stack[node.vector_offset + 1] = dir.y;
  stack[node.vector_offset + 2] = dir.z;
  ShaderData sd = painterly_svm_test_shader_data(globals, 0);
  const KernelGlobals kg = &globals;
  svm_node_ies(kg, &sd, stack, node);
  return stack[node.fac_offset];
}

}  // namespace

TEST_CASE("scene ies: equal bytes share a slot, and an empty or unparsable text is invalid")
{
  const unique_ptr<Scene> scene = make_scene();
  LightManager &lights = *scene->light_manager;
  const std::string text = read_fixture();
  CHECK(lights.add_ies(text) == 0);
  CHECK(lights.add_ies(text) == 0);
  CHECK(lights.add_ies("not an IES file") == 1);
  CHECK(lights.add_ies("") == 2);
  CHECK(lights.slot_count() == 3);
  CHECK(lights.ies_is_valid(0));
  CHECK_FALSE(lights.ies_is_valid(1));
  CHECK_FALSE(lights.ies_is_valid(2));
  CHECK_THROWS_AS(lights.ies_is_valid(3), std::invalid_argument);
  CHECK_THROWS_AS(lights.ies_is_valid(-1), std::invalid_argument);
  lights.clear();
  CHECK(lights.slot_count() == 0);
  CHECK(lights.add_ies(text) == 0);
}

TEST_CASE("scene ies: the device table holds one offset per slot, then the invalid table")
{
  const unique_ptr<Scene> scene = make_scene();
  LightManager &lights = *scene->light_manager;
  const std::string text = read_fixture();
  lights.add_ies(text);
  lights.add_ies("");
  const std::vector<float> table = lights.device_table();
  /* Three entries (two slots and the invalid table), then the 2 + 5 + 5 + 25 floats of slot 0. */
  REQUIRE(table.size() == 3u + 2u + 5u + 5u + 25u);
  CHECK(__float_as_int(table[0]) == 3);
  CHECK(__float_as_int(table[1]) == -1);
  CHECK(__float_as_int(table[2]) == -1);
  CHECK(__float_as_int(table[3]) == 5); /* h_num */
  CHECK(__float_as_int(table[4]) == 5); /* v_num */
}

TEST_CASE(
    "scene ies: svm_node_ies equals Strength times kernel_ies_interp, exact, in eight directions")
{
  const std::string text = read_fixture();
  for (const float strength : {1.0f, 2.5f}) {
    unique_ptr<Scene> built = make_scene();
    built->light_manager->add_ies(text);
    add_shader(*built, ies_graph(strength, 0));
    const Compiled compiled = compile_scene(std::move(built));

    const int header = find_ies_header(compiled.scene->dscene.svm_nodes);
    REQUIRE(header >= 0);
    SVMNodeIES node;
    std::memcpy(&node, &compiled.scene->dscene.svm_nodes[header + 1], sizeof(SVMNodeIES));
    CHECK(node.slot == 0u);

    const KernelGlobalsCPU globals = ies_globals(compiled);
    const KernelGlobals kg = &globals;
    int nonzero = 0;
    for (const float3 dir : DIRECTIONS) {
      INFO("strength " << strength << " direction " << dir.x << " " << dir.y << " " << dir.z);
      /* svm_node_ies normalizes the vector and takes the angles of kernel/svm/ies.h:20-23. */
      const float3 v = normalize(dir);
      const float v_angle = safe_acosf(-v.z);
      const float h_angle = atan2f(v.x, v.y) + M_PI_F;
      const float expected = strength * kernel_ies_interp(kg, 0, h_angle, v_angle);
      CHECK(evaluate_fac(globals, node, dir) == expected);
      if (expected != 0.0f) {
        nonzero++;
      }
    }
    CHECK(nonzero > 0);
  }
}

TEST_CASE("scene ies: an invalid table and a node with no slot give 100 times Strength")
{
  const std::string text = read_fixture();
  unique_ptr<Scene> built = make_scene();
  built->light_manager->add_ies("");
  add_shader(*built, ies_graph(0.5f, 0));
  const Compiled invalid = compile_scene(std::move(built));
  const int header = find_ies_header(invalid.scene->dscene.svm_nodes);
  REQUIRE(header >= 0);
  SVMNodeIES node;
  std::memcpy(&node, &invalid.scene->dscene.svm_nodes[header + 1], sizeof(SVMNodeIES));
  const KernelGlobalsCPU globals = ies_globals(invalid);
  CHECK(evaluate_fac(globals, node, DIRECTIONS[0]) == 50.0f);

  /* A node with no ies_slot reads the table after the last slot, which is the invalid one. */
  unique_ptr<Scene> absent = make_scene();
  absent->light_manager->add_ies(text);
  add_shader(*absent, ies_graph(2.0f, -1));
  const Compiled none = compile_scene(std::move(absent));
  const int absent_header = find_ies_header(none.scene->dscene.svm_nodes);
  REQUIRE(absent_header >= 0);
  SVMNodeIES absent_node;
  std::memcpy(&absent_node, &none.scene->dscene.svm_nodes[absent_header + 1], sizeof(SVMNodeIES));
  CHECK(absent_node.slot == 1u);
  const KernelGlobalsCPU absent_globals = ies_globals(none);
  CHECK(evaluate_fac(absent_globals, absent_node, DIRECTIONS[3]) == 200.0f);
}

TEST_CASE("scene ies: no slot and no absent read gives an empty device table, as Cycles")
{
  /* device_update_ies allocates nothing without slots (scene/light.cpp:1631). The invalid table
   * is uploaded only once an ies_light node reads the absent slot. */
  unique_ptr<Scene> scene = make_scene();
  LightManager &lights = *scene->light_manager;
  CHECK(lights.device_table().empty());
  CHECK(lights.absent_slot() == 0);
  const std::vector<float> table = lights.device_table();
  REQUIRE(table.size() == 1u);
  CHECK(__float_as_int(table[0]) == -1);
  lights.clear();
  CHECK(lights.device_table().empty());
}

TEST_CASE("scene ies: a slot is set only on an IES light node")
{
  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  ShaderNode *emission = graph->create_node(NodeType::find(ustring("emission")));
  REQUIRE(emission != nullptr);
  CHECK_THROWS_AS(set_ies_light_slot(*emission, 0), std::invalid_argument);
}

CCL_NAMESPACE_END
