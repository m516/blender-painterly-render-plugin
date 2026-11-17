/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* V1X-N23 (node batch 23): the Metallic BSDF (ShaderNodeBsdfMetallic, Cycles' MetallicBsdfNode,
 * scene/shader_nodes.cpp:2223-2330). Each case builds the node's graph in C++ as its Cycles type
 * `metallic_bsdf`, compiles it with PainterlyShaderManager, and checks two things:
 * - the byte code: the NODE_CLOSURE_BSDF word, its SVMNodeClosureBsdf (the closure type, which is
 *   the Fresnel type) and the SVMNodeMetallicBsdfData that MetallicBsdfNode::compile writes
 *   (scene/shader_nodes.cpp:2293-2316), decoded word by word;
 * - the lobes that svm_eval_nodes() and painterly_svm_collect() give at a head-on surface hit,
 *   where the Fresnel payload is evaluated at cos(theta) = 1 (collect.h:139-140).
 *
 * Every expected value is a literal (dyadic, so exact in float32), the bit pattern of a literal,
 * or the vendored fresnel_conductor() called on the same IOR and Extinction as the node; every
 * comparison is exact. */

#include "cycles_svm_test_support.h"

#include "cycles/shader_node_registry.h"
#include "painterly/kernel/svm/collect.h"
#include "painterly/scene/svm/shader_manager.h"

#include "graph/node_type.h"
#include "scene/scene.h"
#include "scene/shader.h"
#include "scene/shader_graph.h"
#include "scene/shader_nodes.h"

#include "util/array.h"
#include "util/progress.h"

#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

#include <doctest/doctest.h>

CCL_NAMESPACE_BEGIN

namespace {

/* A Scene whose shader_manager is a PainterlySvmTestShaderManager (cycles_svm_test_support.h). */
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

/* Creates a node from its Cycles type name (card T6.4, "Socket naming"). */
ShaderNode *create_node_by_name(ShaderGraph &graph, const char *type_name)
{
  const NodeType *type = NodeType::find(ustring(type_name));
  REQUIRE(type != nullptr);
  return graph.create_node(type);
}

/* Sets a parameter (a socket without a ShaderInput) by member name and enum name. */
void set_enum(ShaderNode *node, const char *member_name, const char *enum_name)
{
  const SocketType *socket = node->type->find_input(ustring(member_name));
  REQUIRE(socket != nullptr);
  node->set(*socket, ustring(enum_name));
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
  shader_manager(scene).device_update_pre(nullptr, &scene.dscene, &scene, progress);
  shader_manager(scene).device_update_post(nullptr, &scene.dscene, &scene, progress);
  shader_manager(scene).device_update_lookup_tables(&scene.dscene, &scene);
}

/* The two structs that a NODE_CLOSURE_BSDF of the metallic node encodes: the closure header and
 * the node data (MetallicBsdfNode::compile, scene/shader_nodes.cpp:2293-2316). */
struct MetallicProgram {
  bool found;
  SVMNodeClosureBsdf closure;
  SVMNodeMetallicBsdfData data;
};

/* Finds the first NODE_CLOSURE_BSDF of the program. A single shader's program starts after its
 * jump entry, which is 1 + sizeof(SVMNodeShaderJump) / sizeof(int) = 4 words
 * (shader_manager.h:266). Its two structs follow the node word, the closure header first
 * (SVMCompiler::add_bsdf_node, scene/svm.h:119-124). */
MetallicProgram find_metallic(const Scene &scene)
{
  MetallicProgram result{};
  const array<int> &nodes = scene.dscene.svm_nodes;
  const size_t first = 4;
  for (size_t i = first; i < nodes.size(); i++) {
    if (nodes[i] != int(NODE_CLOSURE_BSDF)) {
      continue;
    }
    const size_t closure_words = sizeof(SVMNodeClosureBsdf) / sizeof(int);
    REQUIRE(i + 1 + closure_words + sizeof(SVMNodeMetallicBsdfData) / sizeof(int) <= nodes.size());
    std::memcpy(&result.closure, &nodes[i + 1], sizeof(SVMNodeClosureBsdf));
    std::memcpy(&result.data, &nodes[i + 1 + closure_words], sizeof(SVMNodeMetallicBsdfData));
    result.found = true;
    return result;
  }
  return result;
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

/* The bit pattern of a float, as SVMInputFloat holds a constant input (cycles_svm_test_support.h).
 */
uint bits(const float value)
{
  return __float_as_uint(value);
}

}  // namespace

/* F82 Tint, GGX, Base Color (0.5, 0.25, 0.125), Edge Tint (0.25, 0.5, 0.75). Row metallic_bsdf,
 * closure CLOSURE_BSDF_F82_CONDUCTOR. Its reflection colour at cos(theta) = 1 is f0, the
 * saturated Base Color (kernel/svm/closure.h:644-648, the payload's f0; bsdf_util.h:178-184 at
 * cosi = 1 is F0 exactly, as the mix at s = 0 returns its first operand). Edge Tint is not read at
 * normal incidence. One mirror lobe of weight f0 (the closure weight is 1). */
TEST_CASE("batch 23: the metallic bsdf, F82 tint at normal incidence")
{
  const unique_ptr<Scene> scene = make_scene();
  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  ShaderNode *metallic = create_node_by_name(*graph, "metallic_bsdf");
  set_enum(metallic, "distribution", "ggx");
  set_enum(metallic, "fresnel_type", "f82");
  metallic->input("Base Color")->set(make_float3(0.5f, 0.25f, 0.125f));
  metallic->input("Edge Tint")->set(make_float3(0.25f, 0.5f, 0.75f));
  add_surface(*scene, std::move(graph), metallic, "BSDF");
  compile(*scene);

  /* The encoded node: the closure type is the Fresnel type, and the data holds the Base Color and
   * the Edge Tint in the IOR and Extinction slots (the F82 branch of the compile, :2297-2307). */
  const MetallicProgram program = find_metallic(*scene);
  REQUIRE(program.found);
  CHECK(program.closure.closure_type == CLOSURE_BSDF_F82_CONDUCTOR);
  CHECK(program.data.distribution == CLOSURE_BSDF_MICROFACET_GGX_ID);
  CHECK(program.data.base_ior.x.bits == bits(0.5f));
  CHECK(program.data.base_ior.y.bits == bits(0.25f));
  CHECK(program.data.base_ior.z.bits == bits(0.125f));
  CHECK(program.data.edge_tint_k.x.bits == bits(0.25f));
  CHECK(program.data.edge_tint_k.y.bits == bits(0.5f));
  CHECK(program.data.edge_tint_k.z.bits == bits(0.75f));

  Evaluation e;
  evaluate(*scene, 0, e);
  CHECK(describe(e.material) ==
        describe({lobe(LOBE_MIRROR, d3(0.5f, 0.25f, 0.125f))}, make_double3(0.0), 0));
}

/* Physical Conductor, Beckmann, IOR (0.143, 0.374, 1.442) and Extinction (3.983, 2.385, 1.603):
 * gold's constants per channel, as the node's defaults are not. Row metallic_bsdf, closure
 * CLOSURE_BSDF_PHYSICAL_CONDUCTOR. Its reflection colour at cos(theta) = 1 is the vendored
 * fresnel_conductor(1, ior) on the same complex IOR the closure stores (collect.h:149-150,
 * closure.h:615-625), so the expected lobe is that function's result, exact. */
TEST_CASE("batch 23: the metallic bsdf, physical conductor at normal incidence")
{
  const unique_ptr<Scene> scene = make_scene();
  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  ShaderNode *metallic = create_node_by_name(*graph, "metallic_bsdf");
  set_enum(metallic, "distribution", "beckmann");
  set_enum(metallic, "fresnel_type", "physical_conductor");
  const float3 n = make_float3(0.143f, 0.374f, 1.442f);
  const float3 k = make_float3(3.983f, 2.385f, 1.603f);
  metallic->input("IOR")->set(n);
  metallic->input("Extinction")->set(k);
  add_surface(*scene, std::move(graph), metallic, "BSDF");
  compile(*scene);

  const MetallicProgram program = find_metallic(*scene);
  REQUIRE(program.found);
  CHECK(program.closure.closure_type == CLOSURE_BSDF_PHYSICAL_CONDUCTOR);
  CHECK(program.data.distribution == CLOSURE_BSDF_MICROFACET_BECKMANN_ID);
  CHECK(program.data.base_ior.x.bits == bits(0.143f));
  CHECK(program.data.base_ior.y.bits == bits(0.374f));
  CHECK(program.data.base_ior.z.bits == bits(1.442f));
  CHECK(program.data.edge_tint_k.x.bits == bits(3.983f));
  CHECK(program.data.edge_tint_k.y.bits == bits(2.385f));
  CHECK(program.data.edge_tint_k.z.bits == bits(1.603f));

  const complex<Spectrum> ior = {rgb_to_spectrum(n), rgb_to_spectrum(k)};
  const Spectrum f0 = fresnel_conductor(1.0f, ior);
  Evaluation e;
  evaluate(*scene, 0, e);
  CHECK(describe(e.material) ==
        describe({lobe(LOBE_MIRROR, d3(f0.x, f0.y, f0.z))}, make_double3(0.0), 0));
}

/* Each distribution is encoded as its closure id (the three NodeEnum entries of
 * MetallicBsdfNode, scene/shader_nodes.cpp:2238-2241). The Fresnel type is F82 in each. */
TEST_CASE("batch 23: every distribution encodes its closure id")
{
  const struct {
    const char *name;
    ClosureType id;
  } cases[] = {
      {"beckmann", CLOSURE_BSDF_MICROFACET_BECKMANN_ID},
      {"ggx", CLOSURE_BSDF_MICROFACET_GGX_ID},
      {"multi_ggx", CLOSURE_BSDF_MICROFACET_MULTI_GGX_ID},
  };
  for (const auto &c : cases) {
    const unique_ptr<Scene> scene = make_scene();
    unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
    ShaderNode *metallic = create_node_by_name(*graph, "metallic_bsdf");
    set_enum(metallic, "distribution", c.name);
    set_enum(metallic, "fresnel_type", "f82");
    add_surface(*scene, std::move(graph), metallic, "BSDF");
    compile(*scene);
    const MetallicProgram program = find_metallic(*scene);
    REQUIRE(program.found);
    CHECK(program.data.distribution == c.id);
    CHECK(program.closure.closure_type == CLOSURE_BSDF_F82_CONDUCTOR);
  }
}

/* A non-default Roughness, Anisotropy, Rotation and Thin Film Thickness reach the data words
 * (roughness, anisotropy, rotation and thin_film_thickness are SVMInputFloat constants,
 * scene/shader_nodes.cpp:2309-2312). */
TEST_CASE("batch 23: the scalar inputs reach the node data")
{
  const unique_ptr<Scene> scene = make_scene();
  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  ShaderNode *metallic = create_node_by_name(*graph, "metallic_bsdf");
  set_enum(metallic, "distribution", "ggx");
  set_enum(metallic, "fresnel_type", "f82");
  metallic->input("Roughness")->set(0.25f);
  metallic->input("Anisotropy")->set(0.5f);
  metallic->input("Rotation")->set(0.125f);
  metallic->input("Thin Film Thickness")->set(0.75f);
  add_surface(*scene, std::move(graph), metallic, "BSDF");
  compile(*scene);
  const MetallicProgram program = find_metallic(*scene);
  REQUIRE(program.found);
  CHECK(program.data.roughness.bits == bits(0.25f));
  CHECK(program.data.anisotropy.bits == bits(0.5f));
  CHECK(program.data.rotation.bits == bits(0.125f));
  CHECK(program.data.thin_film_thickness.bits == bits(0.75f));
}

CCL_NAMESPACE_END
