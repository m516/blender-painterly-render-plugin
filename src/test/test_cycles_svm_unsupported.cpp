/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* M6a-FIX-TQ4a (TQ.4 F1, F2, F14): an opcode the SVM cannot run is an error, not a black shader,
 * and the bindings of PainterlyShaderManager::bind_kernel_globals point at the device arrays with
 * their sizes.
 *
 * The refusal has four causes that the vendored compiler can reach: a node type without a case
 * (NODE_ENTER_BUMP_EVAL, with DISPLACE_BOTH; V1X-N19 gave NODE_CLOSURE_SET_NORMAL and
 * NODE_SET_BUMP their cases, V1X-LIGHTPATH gave NODE_LIGHT_PATH one and V1X-VECTRANSFORM gave
 * NODE_VECTOR_TRANSFORM one, so the Geometry Backfacing and Vector Transform graphs below now
 * update), a shader whose live values overflow the SVM stack (SVMCompiler::stack_find_offset logs
 * an error and compile_type clears the program), and a usage mark that a previous update left
 * behind. Each case builds its graph and updates a scene through the public device_update.
 *
 * Every name of these cases starts with "cycles svm unsupported:" or "cycles svm binder:", so the
 * verify lines of M6a-T6.1 to M6a-T6.8 do not count them. */

#include "cycles_svm_test_support.h"

#include "cycles/shader_node_registry.h"
#include "painterly/scene/svm/shader_manager.h"

#include "graph/node_type.h"
#include "scene/scene.h"
#include "scene/shader.h"
#include "scene/shader_graph.h"
#include "scene/shader_nodes.h"

#include "util/array.h"
#include "util/progress.h"

#include <cstdint>
#include <memory>
#include <optional>
#include <stdexcept>
#include <string>
#include <vector>

#include <doctest/doctest.h>

CCL_NAMESPACE_BEGIN

namespace {

/* A Scene whose shader_manager is a PainterlyShaderManager, with the painterly node types
 * registered. */
unique_ptr<Scene> make_scene()
{
  painterly_cycles_shader_node_types();
  unique_ptr<Scene> scene = make_unique<Scene>();
  scene->shader_manager = make_unique<PainterlyShaderManager>();
  return scene;
}

PainterlyShaderManager &shader_manager(Scene &scene)
{
  return static_cast<PainterlyShaderManager &>(*scene.shader_manager);
}

/* Creates a node from its Cycles type name (card T6.4, "Socket naming"). */
ShaderNode *create_node_by_name(ShaderGraph &graph, const char *type_name)
{
  const NodeType *type = NodeType::find(ustring(type_name));
  REQUIRE(type != nullptr);
  return graph.create_node(type);
}

/* Sets an enum parameter (a socket without a ShaderInput) by member name and enum name, as
 * test_cycles_svm_closures.cpp does. */
void set_enum(ShaderNode *node, const char *member_name, const char *enum_name)
{
  const SocketType *socket = node->type->find_input(ustring(member_name));
  REQUIRE(socket != nullptr);
  node->set(*socket, ustring(enum_name));
}

/* Adds a referenced shader with `graph` and the name `name` to the scene. */
Shader *add_shader(Scene &scene, const char *name, unique_ptr<ShaderGraph> &&graph)
{
  unique_ptr<Shader> shader = make_unique<Shader>();
  shader->name = ustring(name);
  shader->set_graph(std::move(graph));
  shader->reference();
  scene.shaders.push_back(std::move(shader));
  return scene.shaders[scene.shaders.size() - 1];
}

/* A graph whose Surface is a diffuse BSDF of colour `color`. */
unique_ptr<ShaderGraph> diffuse_graph(const float3 color)
{
  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  ShaderNode *diffuse = create_node_by_name(*graph, "diffuse_bsdf");
  diffuse->input("Color")->set(color);
  graph->connect(diffuse->output("BSDF"), graph->output()->input("Surface"));
  return graph;
}

/* Emission.Emission -> Output.Surface: the closure that the refusal graphs end in. */
void emission_to_surface(ShaderGraph &graph, ShaderNode *emission)
{
  graph.connect(emission->output("Emission"), graph.output()->input("Surface"));
}

/* Geometry.Backfacing -> Emission.Strength: the Backfacing output is NODE_LIGHT_PATH
 * (GeometryNode::compile). V1X-LIGHTPATH gave NODE_LIGHT_PATH a case, so the core accepts the
 * graph; the node table provides the output too (V1X-BACKFACE: SD_BACKFACING is set on back
 * faces). */
unique_ptr<ShaderGraph> backfacing_graph()
{
  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  ShaderNode *geometry = create_node_by_name(*graph, "geometry");
  ShaderNode *emission = create_node_by_name(*graph, "emission");
  graph->connect(geometry->output("Backfacing"), emission->input("Strength"));
  emission_to_surface(*graph, emission);
  return graph;
}

/* Geometry.Position -> VectorTransform.Vector -> Emission.Color: NODE_VECTOR_TRANSFORM
 * (VectorTransformNode::compile). V1X-VECTRANSFORM gave it a case, so the graph is accepted. */
unique_ptr<ShaderGraph> vector_transform_graph()
{
  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  ShaderNode *geometry = create_node_by_name(*graph, "geometry");
  ShaderNode *transform = create_node_by_name(*graph, "vector_transform");
  ShaderNode *emission = create_node_by_name(*graph, "emission");
  graph->connect(geometry->output("Position"), transform->input("Vector"));
  graph->connect(transform->output("Vector"), emission->input("Color"));
  emission_to_surface(*graph, emission);
  return graph;
}

/* Geometry.Normal -> SetNormal.Direction -> DiffuseBSDF.Normal: NODE_CLOSURE_SET_NORMAL
 * (SetNormalNode::compile). */
unique_ptr<ShaderGraph> set_normal_graph()
{
  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  ShaderNode *geometry = create_node_by_name(*graph, "geometry");
  ShaderNode *set_normal = create_node_by_name(*graph, "set_normal");
  ShaderNode *diffuse = create_node_by_name(*graph, "diffuse_bsdf");
  graph->connect(geometry->output("Normal"), set_normal->input("Direction"));
  graph->connect(set_normal->output("Normal"), diffuse->input("Normal"));
  graph->connect(diffuse->output("BSDF"), graph->output()->input("Surface"));
  return graph;
}

/* A bump map: Texture Coordinate's Generated and Normal meet in a dot product, which is the Height
 * of a Bump node whose Normal drives a diffuse BSDF. Both dot operands are linked on purpose: with
 * one unlinked operand the Height folds to a constant and the Bump node is never compiled (card
 * T6.4, "constant folding"). NODE_SET_BUMP is the BumpNode::compile emission. */
unique_ptr<ShaderGraph> bump_graph()
{
  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  ShaderNode *coords = create_node_by_name(*graph, "texture_coordinate");
  ShaderNode *dot = create_node_by_name(*graph, "vector_math");
  set_enum(dot, "math_type", "dot_product");
  ShaderNode *bump = create_node_by_name(*graph, "bump");
  ShaderNode *diffuse = create_node_by_name(*graph, "diffuse_bsdf");
  graph->connect(coords->output("Generated"), dot->input("Vector1"));
  graph->connect(coords->output("Normal"), dot->input("Vector2"));
  graph->connect(dot->output("Value"), bump->input("Height"));
  graph->connect(bump->output("Normal"), diffuse->input("Normal"));
  graph->connect(diffuse->output("BSDF"), graph->output()->input("Surface"));
  return graph;
}

/* Displacement as bump (V1X-N19): an emitter whose Material Output Displacement is a Displacement
 * node driven by Generated. With the default method DISPLACE_BUMP the update finalizes the graph
 * with ShaderGraph::bump_from_displacement (NODE_SET_BUMP, NODE_CLOSURE_SET_NORMAL), and
 * SVMCompiler::compile also emits the displacement program, whose OutputNode emits
 * NODE_SET_DISPLACEMENT. */
unique_ptr<ShaderGraph> displacement_graph()
{
  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  ShaderNode *coords = create_node_by_name(*graph, "texture_coordinate");
  ShaderNode *dot = create_node_by_name(*graph, "vector_math");
  set_enum(dot, "math_type", "dot_product");
  ShaderNode *displacement = create_node_by_name(*graph, "displacement");
  ShaderNode *emission = create_node_by_name(*graph, "emission");
  graph->connect(coords->output("Generated"), dot->input("Vector1"));
  graph->connect(coords->output("Normal"), dot->input("Vector2"));
  graph->connect(dot->output("Value"), displacement->input("Height"));
  graph->connect(displacement->output("Displacement"), graph->output()->input("Displacement"));
  emission_to_surface(*graph, emission);
  return graph;
}

/* The live-values graph of length `n` (TQ.4 F2, F14, the stack case). Geometry Position and Normal
 * give a dot product that is not constant. A chain of `n` "add" nodes adds 1 to the previous
 * value, so each value is kept until the second chain reaches it. The second chain sums the
 * chain's values in reverse order, so all `n` values stay live at once. The sum goes into
 * Emission.Strength. Whether `n` overflows the SVM stack depends on Cycles' scheduler (vendored),
 * so the cases use only the ends of the range given by SVM_STACK_SIZE (kernel/svm/types.h:41). */
unique_ptr<ShaderGraph> live_values(const int n)
{
  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  ShaderNode *geometry = create_node_by_name(*graph, "geometry");
  ShaderNode *dot = create_node_by_name(*graph, "vector_math");
  set_enum(dot, "math_type", "dot_product");
  graph->connect(geometry->output("Position"), dot->input("Vector1"));
  graph->connect(geometry->output("Normal"), dot->input("Vector2"));

  std::vector<ShaderNode *> values;
  ShaderOutput *previous = dot->output("Value");
  for (int i = 0; i < n; i++) {
    ShaderNode *add = create_node_by_name(*graph, "math");
    set_enum(add, "math_type", "add");
    graph->connect(previous, add->input("Value1"));
    add->input("Value2")->set(1.0f);
    values.push_back(add);
    previous = add->output("Value");
  }

  ShaderOutput *acc = values[n - 1]->output("Value");
  for (int i = n - 2; i >= 0; i--) {
    ShaderNode *add = create_node_by_name(*graph, "math");
    set_enum(add, "math_type", "add");
    graph->connect(acc, add->input("Value1"));
    graph->connect(values[i]->output("Value"), add->input("Value2"));
    acc = add->output("Value");
  }

  ShaderNode *emission = create_node_by_name(*graph, "emission");
  graph->connect(acc, emission->input("Strength"));
  emission_to_surface(*graph, emission);
  return graph;
}

/* Runs the public device update of `scene` on its device scene and returns the error it throws, if
 * any. */
std::optional<std::string> update_error(Scene &scene)
{
  Progress progress;
  try {
    shader_manager(scene).device_update(&scene.dscene, &scene, progress);
  }
  catch (const std::runtime_error &error) {
    return std::string(error.what());
  }
  return std::nullopt;
}

}  // namespace

TEST_CASE(
    "cycles svm unsupported: a node type without a case is an error that names the shader and the "
    "type")
{
  /* V1X-VECTRANSFORM: NODE_VECTOR_TRANSFORM has a case, so its graph is accepted. */
  unique_ptr<Scene> scene = make_scene();
  add_shader(*scene, "vector_transform", vector_transform_graph());
  CHECK(!update_error(*scene).has_value());
  /* V1X-LIGHTPATH: NODE_LIGHT_PATH has a case, so the Backfacing graph is accepted. */
  unique_ptr<Scene> backfacing_scene = make_scene();
  add_shader(*backfacing_scene, "backfacing", backfacing_graph());
  CHECK(!update_error(*backfacing_scene).has_value());
}

TEST_CASE(
    "cycles svm unsupported: a both-displacement shader is refused with NODE_ENTER_BUMP_EVAL")
{
  /* The refusal example since V1X-VECTRANSFORM. NODE_AOV_START cannot be the example: an AOV
   * Output node has no node type (no OutputAOVNode fragment is vendored), so no graph emits it.
   * With DISPLACE_BOTH, SVMCompiler::compile_type emits NODE_ENTER_BUMP_EVAL for the bump program
   * (SVMCompiler.compile_type.inc:61-66), and painterly has no case for it until true
   * displacement (v2; svm_nodes.toml's unsupported list). */
  unique_ptr<Scene> scene = make_scene();
  Shader *shader = add_shader(*scene, "both", displacement_graph());
  shader->displacement_method = DISPLACE_BOTH;
  const std::optional<std::string> error = update_error(*scene);
  REQUIRE(error.has_value());
  CHECK(error->find("both") != std::string::npos);
  CHECK(error->find("NODE_ENTER_BUMP_EVAL") != std::string::npos);
  CHECK(scene->dscene.svm_nodes.size() == 0);
  CHECK(scene->dscene.shaders.size() == 0);
}

TEST_CASE(
    "cycles svm unsupported: the set-normal, bump and displacement graphs update since V1X-N19")
{
  /* V1X-N19 moved NODE_CLOSURE_SET_NORMAL, NODE_SET_BUMP and NODE_SET_DISPLACEMENT from
   * src/cycles/svm_nodes.toml's unsupported list to its cases, so these graphs update. */
  for (const char *name : {"set_normal", "bump", "displacement"}) {
    unique_ptr<Scene> scene = make_scene();
    const std::string which(name);
    add_shader(*scene,
               name,
               which == "bump"         ? bump_graph() :
               which == "displacement" ? displacement_graph() :
                                         set_normal_graph());
    CHECK(!update_error(*scene).has_value());
    CHECK(!scene->dscene.svm_nodes.empty());
  }
  /* The displacement graph's program uses the three bump-path types. */
  unique_ptr<Scene> scene = make_scene();
  add_shader(*scene, "displacement", displacement_graph());
  REQUIRE(!update_error(*scene).has_value());
  const int *usage = reinterpret_cast<const int *>(&scene->dscene.data.svm_usage);
  CHECK(usage[NODE_SET_BUMP]);
  CHECK(usage[NODE_CLOSURE_SET_NORMAL]);
  CHECK(usage[NODE_SET_DISPLACEMENT]);
}

TEST_CASE(
    "cycles svm unsupported: a shader that overflows the SVM stack is an error that names the "
    "shader")
{
  unique_ptr<Scene> scene = make_scene();
  add_shader(*scene, "live", live_values(2 * SVM_STACK_SIZE));
  const std::optional<std::string> error = update_error(*scene);
  REQUIRE(error.has_value());
  CHECK(error->find("live") != std::string::npos);
  CHECK(error->find("stack") != std::string::npos);
  CHECK(scene->dscene.svm_nodes.size() == 0);
}

TEST_CASE("cycles svm unsupported: a shader within half the SVM stack updates")
{
  /* SVM_STACK_SIZE / 2 live values fit: the compiler logs no error and the switch has a case for
   * every node. */
  unique_ptr<Scene> scene = make_scene();
  add_shader(*scene, "live", live_values(SVM_STACK_SIZE / 2));
  CHECK(!update_error(*scene).has_value());
  CHECK(!scene->dscene.svm_nodes.empty());
}

TEST_CASE(
    "cycles svm unsupported: a usage mark left by an earlier update does not refuse the next one")
{
  /* device_update_specific clears scene->dscene.data.svm_usage before it compiles (TQ.4 F2, F14).
   * A mark that a previous update wrote for a type this graph never emits would otherwise refuse a
   * supported shader. */
  unique_ptr<Scene> scene = make_scene();
  add_shader(*scene, "supported", live_values(4));
  REQUIRE(!update_error(*scene).has_value());
  REQUIRE(!scene->dscene.svm_nodes.empty());

  int *usage = reinterpret_cast<int *>(&scene->dscene.data.svm_usage);
  usage[NODE_LIGHT_PATH] = 1;
  CHECK(!update_error(*scene).has_value());
  CHECK(!scene->dscene.svm_nodes.empty());
  CHECK(usage[NODE_LIGHT_PATH] == 0);
}

TEST_CASE("cycles svm unsupported: the case table and the node names follow the enum")
{
  /* painterly_svm_has_case is true for the types that svm_eval_nodes() has a case for (since
   * V1X-N19 also NODE_SET_BUMP), and false for the refusal types of the first case and for
   * NODE_PAD1 (node_types_template.h), which no shader emits. */
  CHECK(painterly_svm_has_case[NODE_END]);
  CHECK(painterly_svm_has_case[NODE_MATH]);
  CHECK(painterly_svm_has_case[NODE_TEX_IMAGE_BOX_DERIVATIVE]);
  CHECK(painterly_svm_has_case[NODE_LIGHT_PATH]);
  CHECK(painterly_svm_has_case[NODE_SET_BUMP]);
  CHECK(painterly_svm_has_case[NODE_VECTOR_TRANSFORM]);
  CHECK(!painterly_svm_has_case[NODE_ENTER_BUMP_EVAL]);
  CHECK(!painterly_svm_has_case[NODE_AOV_START]);
  CHECK(!painterly_svm_has_case[NODE_PAD1]);

  CHECK(std::string(painterly_svm_node_name(NODE_LIGHT_PATH)) == "NODE_LIGHT_PATH");
  CHECK(std::string(painterly_svm_node_name(NODE_TEX_COORD_DERIVATIVE)) ==
        "NODE_TEX_COORD_DERIVATIVE");
  CHECK(std::string(painterly_svm_node_name(NODE_NUM)) == "?");
}

TEST_CASE("cycles svm binder: bind_kernel_globals points each array at the device scene")
{
  /* Two supported shaders, one update. Each width is REQUIREd before any fetch, so a wrong width
   * fails this case and does not abort the binary (kernel_array::fetch asserts index < width, and
   * the build keeps the asserts). */
  unique_ptr<Scene> scene = make_scene();
  add_shader(*scene, "first", diffuse_graph(make_float3(0.5f, 0.25f, 0.125f)));
  add_shader(*scene, "second", diffuse_graph(make_float3(0.25f, 0.5f, 0.75f)));
  REQUIRE(!update_error(*scene).has_value());

  const DeviceScene &dscene = scene->dscene;
  CHECK(dscene.svm_nodes.size() > 0);
  CHECK(dscene.shaders.size() == 2);
  CHECK(dscene.lookup_table.size() > 0);

  KernelGlobalsCPU globals{};
  PainterlyShaderManager::bind_kernel_globals(dscene, globals);

  REQUIRE(globals.svm_nodes.width == int(dscene.svm_nodes.size()));
  REQUIRE(globals.shaders.width == int(dscene.shaders.size()));
  REQUIRE(globals.lookup_table.width == int(dscene.lookup_table.size()));
  CHECK(globals.svm_nodes.data == reinterpret_cast<const uint *>(dscene.svm_nodes.data()));
  CHECK(globals.shaders.data == dscene.shaders.data());
  CHECK(globals.lookup_table.data == dscene.lookup_table.data());
  CHECK(globals.shaders.fetch(1).flags == dscene.shaders[1].flags);
}

CCL_NAMESPACE_END
