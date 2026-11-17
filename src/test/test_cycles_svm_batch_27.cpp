/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* V1X-N27 (node batch 27): the Sky Texture node's Preetham and Hosek-Wilkie types, end to end
 * through SkyTextureNode::compile(SVMCompiler &) (the shim in src/cycles/shim/scene/
 * sky_texture_compile.inc, inside the shader_nodes unit) and the generated svm_eval_nodes()
 * (NODE_TEX_SKY, kernel/svm/svm.h:452, kernel/svm/sky.h:185-).
 *
 * The precompute statics of scene/shader_nodes.cpp (sky_texture_precompute_preetham and _hosek)
 * are file-local, so they cannot be called from this test. The test instead reads the
 * SVMNodeTexSky header and the SVMNodeTexSkyPreethamData words back from the compiled stream, and
 * checks two things, each exact:
 *   1. the colour the compiled shader emits (svm_eval_nodes, through the NODE_TEX_SKY case) equals
 *      svm_node_tex_sky called directly on those words, with the direction stored where the
 *      compiled Vector input put it;
 *   2. the words are not constant: the colour differs across the five directions.
 * Nishita types (NODE_SKY_SINGLE_SCATTERING) throw std::invalid_argument at compile time (card
 * V1X-N28 owns them). */

#include "cycles_svm_test_support.h"

#include "cycles/shader_node_registry.h"
#include "graph/node_type.h"
#include "scene/scene.h"
#include "scene/shader.h"
#include "scene/shader_graph.h"
#include "scene/shader_nodes.h"
#include "scene/svm.h"
#include "util/array.h"
#include "util/progress.h"

#include <doctest/doctest.h>

#include <cstring>
#include <set>
#include <stdexcept>
#include <vector>

CCL_NAMESPACE_BEGIN

namespace {

/* A Scene with the Painterly SVM shader manager (as test_cycles_svm_compiler.cpp's make_scene). */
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

/* The sun of the cases (card V1X-N27, Steps 4 "Tests"): normalize(0.3, 0.2, 0.9), turbidity 3,
 * ground albedo 0.3. The sky is the emitted colour, Strength 1 (so the emission is the colour
 * times 1), and its Vector input is a constant `dir`, so the direction the node sees is `dir`. */
unique_ptr<ShaderGraph> sky_graph(const NodeSkyType sky_type, const float3 dir)
{
  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  ShaderNode *sky = graph->create_node(NodeType::find(ustring("sky_texture")));
  ShaderNode *emission = graph->create_node(NodeType::find(ustring("emission")));
  REQUIRE(sky != nullptr);
  REQUIRE(emission != nullptr);
  SkyTextureNode *sky_node = static_cast<SkyTextureNode *>(sky);
  sky_node->set_sky_type(sky_type);
  sky_node->set_sun_direction(normalize(make_float3(0.3f, 0.2f, 0.9f)));
  sky_node->set_turbidity(3.0f);
  sky_node->set_ground_albedo(0.3f);
  sky->input("Vector")->set(dir);
  emission->input("Strength")->set(1.0f);
  graph->connect(sky->output("Color"), emission->input("Color"));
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

/* Prepares the unfinalized graph as test_cycles_svm_compiler.cpp's prepare_unfolded does: the
 * shader id is its index, the surface is linked, and the closure's SurfaceMixWeight is 1. */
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

/* The compiled stream of shader 0 after device_update_post, with the sky node's header found by
 * its type word and sky_type word. Returns the index of the NODE_TEX_SKY header. The stream holds
 * other words equal to NODE_TEX_SKY's value, so the search also requires the next word to be the
 * sky_type the graph set. */
int find_sky_header(const array<int> &words, const NodeSkyType sky_type)
{
  for (int i = 0; i + 1 < int(words.size()); i++) {
    if (words[i] == int(NODE_TEX_SKY) && words[i + 1] == int(sky_type)) {
      return i;
    }
  }
  return -1;
}

/* One direction's result: the emitted colour of the compiled shader (svm_eval_nodes through
 * NODE_TEX_SKY) and the same evaluation done directly by svm_node_tex_sky on the words read back
 * from the stream. */
struct SkyEval {
  float3 evaluated;
  float3 direct;
};

SkyEval evaluate_sky(const NodeSkyType sky_type, const float3 dir)
{
  const unique_ptr<Scene> scene = make_scene();
  add_shader(*scene, sky_graph(sky_type, dir));
  prepare_unfolded(*scene);
  Progress progress;
  shader_manager(*scene).device_update_post(nullptr, &scene->dscene, scene.get(), progress);

  /* The evaluated colour: the whole compiled shader, as surface_shader_eval() runs it. */
  const ShaderData sd = [&]() {
    KernelGlobalsCPU globals = painterly_svm_test_globals();
    globals.svm_nodes.data = reinterpret_cast<const uint *>(scene->dscene.svm_nodes.data());
    globals.svm_nodes.width = int(scene->dscene.svm_nodes.size());
    globals.shaders.data = scene->dscene.shaders.data();
    globals.shaders.width = int(scene->dscene.shaders.size());
    globals.data = scene->dscene.data;
    ShaderData data = painterly_svm_test_shader_data(globals, 0);
    data.flag = scene->dscene.shaders[0].flags;
    painterly_svm_trace() = PainterlySvmTrace{};
    const KernelGlobals kg = &globals;
    svm_eval_nodes<painterly_svm_test_node_feature_mask, SHADER_TYPE_SURFACE>(
        kg, nullptr, &data, nullptr, PathRayVisibility(0), uint32_t(0));
    return data;
  }();
  const float3 evaluated = sd.closure_emission_background;

  /* The words read back from the compiled stream: the header, then SVMNodeTexSky, then the
   * SVMNodeTexSkyPreethamData (added by add_node_data right after the header struct). */
  const array<int> &words = scene->dscene.svm_nodes;
  const int header = find_sky_header(words, sky_type);
  REQUIRE(header >= 0);
  SVMNodeTexSky node;
  std::memcpy(&node, &words[header + 1], sizeof(SVMNodeTexSky));
  REQUIRE(node.sky_type == sky_type);
  const int data_offset = header + 1 + int(sizeof(SVMNodeTexSky) / sizeof(int));
  REQUIRE(data_offset + int(sizeof(SVMNodeTexSkyPreethamData) / sizeof(int)) <= int(words.size()));

  /* The direction is what the compiled Vector input stored at dir_offset; the direct call reads
   * it from a stack that holds exactly that. */
  float stack[SVM_STACK_SIZE] = {};
  stack[node.dir_offset + 0] = dir.x;
  stack[node.dir_offset + 1] = dir.y;
  stack[node.dir_offset + 2] = dir.z;

  KernelGlobalsCPU globals = painterly_svm_test_globals();
  globals.svm_nodes.data = reinterpret_cast<const uint *>(words.data());
  globals.svm_nodes.width = int(words.size());
  globals.data = scene->dscene.data;
  ShaderData direct_sd = painterly_svm_test_shader_data(globals, 0);
  const KernelGlobals kg = &globals;
  svm_node_tex_sky(kg, &direct_sd, PathRayVisibility(0), stack, node, data_offset);
  const float3 direct = make_float3(
      stack[node.out_offset + 0], stack[node.out_offset + 1], stack[node.out_offset + 2]);
  return {evaluated, direct};
}

/* The five fixed directions of the cases, all above the horizon (z > 0): the sun's own direction,
 * the axes and two diagonals, each normalized. */
const float3 DIRECTIONS[5] = {
    make_float3(0.0f, 0.0f, 1.0f),
    make_float3(0.6f, 0.0f, 0.8f),
    make_float3(0.0f, 0.6f, 0.8f),
    make_float3(0.3f, 0.2f, 0.9f),
    make_float3(-0.5f, 0.5f, 0.7f),
};

}  // namespace

TEST_CASE("cycles svm batch 27: Preetham and Hosek-Wilkie colours from the compiled stream")
{
  for (const NodeSkyType sky_type : {NODE_SKY_PREETHAM, NODE_SKY_HOSEK}) {
    INFO("sky_type " << int(sky_type));
    std::set<float> distinct;
    for (const float3 dir : DIRECTIONS) {
      const SkyEval result = evaluate_sky(sky_type, normalize(dir));
      /* Exact: the switch case and the direct call run the same float operations on the same
       * words, so their results are equal bit for bit. */
      CHECK(result.evaluated.x == result.direct.x);
      CHECK(result.evaluated.y == result.direct.y);
      CHECK(result.evaluated.z == result.direct.z);
      distinct.insert(result.evaluated.x);
    }
    /* The values are not constant across directions (the sky varies with the sun's angle). */
    CHECK(distinct.size() > 1);
  }
}

TEST_CASE("cycles svm batch 27: a Nishita type is rejected at compile time")
{
  for (const NodeSkyType sky_type : {NODE_SKY_SINGLE_SCATTERING, NODE_SKY_MULTIPLE_SCATTERING}) {
    const unique_ptr<Scene> scene = make_scene();
    add_shader(*scene, sky_graph(sky_type, make_float3(0.0f, 0.0f, 1.0f)));
    prepare_unfolded(*scene);
    Progress progress;
    CHECK_THROWS_AS(
        shader_manager(*scene).device_update_post(nullptr, &scene->dscene, scene.get(), progress),
        std::invalid_argument);
  }
}

CCL_NAMESPACE_END
