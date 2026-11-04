/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* Node batch 11 (card M6b-N11): the golden tests of the seven BSDF and emission nodes whose rows
 * are in the node table (src/blender/addon/sync/shader/node_table.py). Each case builds the node's
 * graph in C++ as its Cycles type, compiles it with PainterlyShaderManager, evaluates it at a
 * surface hit (svm_eval_nodes<painterly_svm_surface_feature_mask>) and collects the lobes with
 * painterly_svm_collect. The result is compared as text with describe() (T6.7).
 *
 * The expected lobes are the closure policy's rows (T6.7 "The closure policy", table in
 * docs/handoff/drafts/M6a/T6.7-svm-closures.md:175-208). Each case's comment names the row it
 * uses. The policy is Opus's; a change to it re-derives these literals and nothing else.
 *
 * Every input is dyadic, so each product is exact in float32 and in the collector's double
 * arithmetic (T6.7:218-232). The one table-dependent value, the Principled diffuse weight, is
 * recomputed from the raw table with reference_lookup_corner(), as in
 * test_cycles_svm_closures.cpp. */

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
#include <string>
#include <vector>

#include <doctest/doctest.h>

/* The raw GGX albedo table of the Principled reference. The file opens its own CCL_NAMESPACE. */
#include "scene/shader.tables"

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

/* lookup_table_read_3D(kg, 1, 1, z, offset, 16, 16, 16) (kernel/util/lookup_table.h:14-74) on the
 * raw `table`, operation by operation: x = y = 1 land on the last grid point, z interpolates
 * between two of them (T6.7:222-225). */
float reference_lookup_corner(const float *table, const float z)
{
  const float zs = saturatef(z) * 15;
  const int index = min(float_to_int(zs), 15);
  const int nindex = min(index + 1, 15);
  const float t = zs - index;
  const float data0 = table[16 * 16 * index + 16 * 15 + 15];
  if (t == 0.0f) {
    return data0;
  }
  const float data1 = table[16 * 16 * nindex + 16 * 15 + 15];
  return (1.0f - t) * data0 + t * data1;
}

/* The Principled reference of the card's Principled case: F0 of IOR 1.5, and the diffuse weight
 * 1 - F with F = f0 + s (1 - f0), where s is the GGX albedo read at z = sqrt((IOR - 1)/(IOR + 1))
 * (kernel/closure/bsdf_microfacet.h:518-523). Derived in test_cycles_svm_closures.cpp:186-210. */
struct PrincipledReference {
  float f0;
  float diffuse;
};

PrincipledReference principled_reference()
{
  const float ior = 1.5f;
  const float f0 = sqr((ior - 1.0f) / (ior + 1.0f));
  const float z = sqrtf(fabsf((ior - 1.0f) / (ior + 1.0f)));
  const float s = reference_lookup_corner(table_ggx_gen_schlick_ior_s, z);
  const float F = f0 + s * (1.0f - f0);
  return PrincipledReference{f0, 1.0f - F};
}

}  // namespace

/* Principled BSDF with GGX, Roughness 1, IOR 1.5 and Base Color (0.5, 0.25, 0.125); every other
 * input keeps its Cycles default (PrincipledBsdfNode.inc:21-60: Metallic 0, Transmission Weight 0,
 * Specular IOR Level 0.5, Coat Weight 0, Emission Strength 0). Layers (T6.7 rows):
 * - the specular layer is microfacet reflection: a mirror lobe of weight f0 (row
 * CLOSURE_IS_BSDF_GLOSSY, weight = closure weight times the Fresnel payload's reflection colour at
 * normal incidence, F0_from_ior);
 * - the base diffuse is a diffuse lobe of Base Color times (1 - F) (row CLOSURE_IS_BSDF_DIFFUSE,
 * weight = closure weight, with the layering weight of the specular layer applied before it,
 * :468-470, 515). So the case expects a mirror lobe then a diffuse lobe, and no emission, no drop.
 *
 * The literals are derived, not computed by the test. In float32, as the C++ does:
 * a = (1.5 - 1) / (1.5 + 1) = 0.2, so f0 = a^2 = 0.0400000028;
 * z = sqrt(a) = 0.44721359, and the table at z (between two grid points, x = y = 1) reads
 * s = 0.00137486821 (the reference above);
 * F = f0 + s (1 - f0) = 0.0413198769, so the diffuse weight is 1 - F = 0.958680153;
 * the diffuse lobe is Base Color times 0.958680153: R 0.479340076, G 0.239670038, B 0.119835019.
 * Those values are the output of a script over third_party/cycles/scene/shader.tables (float32
 * arithmetic, reference_lookup_corner's operations). The runtime reference below cross-checks
 * them and is not the expectation. */
TEST_CASE("batch 11: the principled bsdf")
{
  const unique_ptr<Scene> scene = make_scene();
  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  ShaderNode *principled = create_node_by_name(*graph, "principled_bsdf");
  set_enum(principled, "distribution", "ggx");
  principled->input("Roughness")->set(1.0f);
  principled->input("IOR")->set(1.5f);
  principled->input("Base Color")->set(make_float3(0.5f, 0.25f, 0.125f));
  add_surface(*scene, std::move(graph), principled, "BSDF");
  compile(*scene);

  Evaluation e;
  evaluate(*scene, 0, e);
  CHECK(describe(e.material) ==
        describe({lobe(LOBE_MIRROR, d3(0.0400000028f, 0.0400000028f, 0.0400000028f)),
                  lobe(LOBE_DIFFUSE, d3(0.479340076f, 0.239670038f, 0.119835019f))},
                 make_double3(0.0),
                 0));

  /* Cross-check: the runtime reference reads the same table and gives the same float32 values. */
  const PrincipledReference r = principled_reference();
  CHECK(r.f0 == 0.0400000028f);
  CHECK(0.5f * r.diffuse == 0.479340076f);
  CHECK(0.25f * r.diffuse == 0.239670038f);
  CHECK(0.125f * r.diffuse == 0.119835019f);
}

/* Diffuse BSDF, Color (0.25, 0.5, 0.75), Roughness 0. Row CLOSURE_IS_BSDF_DIFFUSE (Diffuse BSDF):
 * weight = Color times the mix weight 1 (kernel/svm/closure.h:525-541), so one diffuse lobe of
 * Color. Roughness 0 is the smooth closure, which the policy also files as diffuse. No emission,
 * no drop. */
TEST_CASE("batch 11: the diffuse bsdf")
{
  const unique_ptr<Scene> scene = make_scene();
  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  ShaderNode *diffuse = create_node_by_name(*graph, "diffuse_bsdf");
  diffuse->input("Color")->set(make_float3(0.25f, 0.5f, 0.75f));
  diffuse->input("Roughness")->set(0.0f);
  add_surface(*scene, std::move(graph), diffuse, "BSDF");
  compile(*scene);

  Evaluation e;
  evaluate(*scene, 0, e);
  CHECK(describe(e.material) ==
        describe({lobe(LOBE_DIFFUSE, d3(0.25f, 0.5f, 0.75f))}, make_double3(0.0), 0));
}

/* Glossy BSDF (its Blender idname is ShaderNodeBsdfAnisotropic), GGX, Color (0.5, 0.25, 1.0).
 * Row CLOSURE_IS_BSDF_GLOSSY (microfacet reflection): weight = Color times the mix weight 1, and a
 * GGX closure has no Fresnel payload, so the payload's reflection colour is 1
 * (kernel/svm/closure.h:662-735). One mirror lobe of Color. No emission, no drop. */
TEST_CASE("batch 11: the glossy bsdf")
{
  const unique_ptr<Scene> scene = make_scene();
  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  ShaderNode *glossy = create_node_by_name(*graph, "glossy_bsdf");
  set_enum(glossy, "distribution", "ggx");
  glossy->input("Color")->set(make_float3(0.5f, 0.25f, 1.0f));
  add_surface(*scene, std::move(graph), glossy, "BSDF");
  compile(*scene);

  Evaluation e;
  evaluate(*scene, 0, e);
  CHECK(describe(e.material) ==
        describe({lobe(LOBE_MIRROR, d3(0.5f, 0.25f, 1.0f))}, make_double3(0.0), 0));
}

/* Glass BSDF, GGX, Color (0.5, 0.25, 1.0), IOR 1.45. Row GLASS (CLOSURE_IS_GLASS): weight = mix
 * weight 1 times the Fresnel payload's transmission tint, which for a Glass BSDF is its Color
 * (kernel/svm/closure.h:779-845). One glass lobe of Color carrying its IOR, as a double of the
 * float 1.45f. No emission, no drop. */
TEST_CASE("batch 11: the glass bsdf")
{
  const unique_ptr<Scene> scene = make_scene();
  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  ShaderNode *glass = create_node_by_name(*graph, "glass_bsdf");
  set_enum(glass, "distribution", "ggx");
  glass->input("Color")->set(make_float3(0.5f, 0.25f, 1.0f));
  glass->input("IOR")->set(1.45f);
  add_surface(*scene, std::move(graph), glass, "BSDF");
  compile(*scene);

  Evaluation e;
  evaluate(*scene, 0, e);
  CHECK(describe(e.material) ==
        describe({lobe(LOBE_GLASS, d3(0.5f, 0.25f, 1.0f), double(1.45f))}, make_double3(0.0), 0));
}

/* Refraction BSDF, GGX, Color (0.5, 0.25, 1.0), IOR 1.25. Row GLASS (CLOSURE_IS_REFRACTION):
 * weight = mix weight 1 times Color, with no Fresnel payload, so the lobe is Color
 * (kernel/svm/closure.h:737-777). One glass lobe of Color carrying IOR 1.25. No emission, no drop.
 */
TEST_CASE("batch 11: the refraction bsdf")
{
  const unique_ptr<Scene> scene = make_scene();
  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  ShaderNode *refraction = create_node_by_name(*graph, "refraction_bsdf");
  set_enum(refraction, "distribution", "ggx");
  refraction->input("Color")->set(make_float3(0.5f, 0.25f, 1.0f));
  refraction->input("IOR")->set(1.25f);
  add_surface(*scene, std::move(graph), refraction, "BSDF");
  compile(*scene);

  Evaluation e;
  evaluate(*scene, 0, e);
  CHECK(describe(e.material) ==
        describe({lobe(LOBE_GLASS, d3(0.5f, 0.25f, 1.0f), 1.25)}, make_double3(0.0), 0));
}

/* Emission, Color (0.25, 0.5, 1.0), Strength 4. No closure, so no lobe: the material has one
 * diffuse lobe of weight 0 (T6.7 policy, "If no closure gives a lobe"). The emission is Color
 * times Strength, (1.0, 2.0, 4.0), which is exact (kernel/closure/emissive.h:29-38;
 * collect.h:170-175). No drop. */
TEST_CASE("batch 11: the emission node")
{
  const unique_ptr<Scene> scene = make_scene();
  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  ShaderNode *emission = create_node_by_name(*graph, "emission");
  emission->input("Color")->set(make_float3(0.25f, 0.5f, 1.0f));
  emission->input("Strength")->set(4.0f);
  add_surface(*scene, std::move(graph), emission, "Emission");
  compile(*scene);

  Evaluation e;
  evaluate(*scene, 0, e);
  CHECK(describe(e.material) ==
        describe({lobe(LOBE_DIFFUSE, make_double3(0.0))}, make_double3(1.0, 2.0, 4.0), 0));
}

/* Transparent BSDF, Color (0.5, 0.5, 0.25). Row CLOSURE_IS_BSDF_TRANSPARENT: weight = Color times
 * the mix weight 1 (kernel/closure/bsdf_transparent.h:16-62), one transparent lobe. No emission,
 * no drop. */
TEST_CASE("batch 11: the transparent bsdf")
{
  const unique_ptr<Scene> scene = make_scene();
  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  ShaderNode *transparent = create_node_by_name(*graph, "transparent_bsdf");
  transparent->input("Color")->set(make_float3(0.5f, 0.5f, 0.25f));
  add_surface(*scene, std::move(graph), transparent, "BSDF");
  compile(*scene);

  Evaluation e;
  evaluate(*scene, 0, e);
  CHECK(describe(e.material) ==
        describe({lobe(LOBE_TRANSPARENT, d3(0.5f, 0.5f, 0.25f))}, make_double3(0.0), 0));
}

CCL_NAMESPACE_END
