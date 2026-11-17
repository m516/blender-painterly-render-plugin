/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* Cycles-sampled glossy lobes in bounce = cycles (V1X-GLOSSY; SPEC §4 "Cycles-sampled lobes" and
 * "The cycles-mode draw for every lobe", §6; painterly/kernel/closure/cycles_sampled.h).
 *
 * The closures come from Cycles' own SVM (cycles_svm, the scene builders of
 * test_cycles_svm_closures.cpp), so every sampler reads the same ShaderData a hit would. Each
 * expected value is computed here from the vendored sampler called directly and from SPEC §4's
 * formula, and compared exactly (CHECK on bits: no tolerance). */

#include "cycles_svm_test_support.h"

#include "cycles/shader_node_registry.h"
#include "painterly/kernel/closure/bounce.h"
#include "painterly/kernel/closure/cycles_sampled.h"
#include "painterly/kernel/closure/lobe.h"
#include "painterly/kernel/globals.h"
#include "painterly/kernel/sample/sampler.h"
#include "painterly/kernel/svm/collect.h"
#include "painterly/scene/svm/shader_manager.h"

#include "graph/node_type.h"
#include "scene/scene.h"
#include "scene/shader.h"
#include "scene/shader_graph.h"
#include "scene/shader_nodes.h"

#include "util/array.h"
#include "util/progress.h"

#include <doctest/doctest.h>

#include <cmath>
#include <memory>
#include <vector>

CCL_NAMESPACE_BEGIN

namespace {

/* A Scene whose shader_manager is a PainterlyShaderManager (card T6.5). */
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

Shader *add_shader(Scene &scene, unique_ptr<ShaderGraph> &&graph)
{
  unique_ptr<Shader> shader = make_unique<Shader>();
  shader->set_graph(std::move(graph));
  shader->reference();
  scene.shaders.push_back(std::move(shader));
  return scene.shaders[scene.shaders.size() - 1];
}

void compile(Scene &scene)
{
  Progress progress;
  shader_manager(scene).device_update_pre(nullptr, &scene.dscene, &scene, progress);
  shader_manager(scene).device_update_post(nullptr, &scene.dscene, &scene, progress);
  shader_manager(scene).device_update_lookup_tables(&scene.dscene, &scene);
}

/* A glossy-style closure of `node_type` with a roughness, linked to the surface of its own
 * shader. */
void add_bsdf_shader(Scene &scene,
                     const char *node_type,
                     const char *distribution,
                     const float3 color,
                     const float roughness,
                     const float ior)
{
  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  ShaderNode *node = create_node_by_name(*graph, node_type);
  if (distribution != nullptr) {
    set_enum(node, "distribution", distribution);
  }
  node->input("Color")->set(color);
  node->input("Roughness")->set(roughness);
  if (ior > 0.0f) {
    node->input("IOR")->set(ior);
  }
  graph->connect(node->output("BSDF"), graph->output()->input("Surface"));
  add_shader(scene, std::move(graph));
}

/* A Principled BSDF (GGX, Metallic 0, Roughness 0.3, white Base Color) with the given Specular
 * Tint. Specular IOR Level keeps its default 0.5, so eta != 1 and the specular lobe exists
 * (kernel/svm/closure.h:428-437). */
void add_principled_shader(Scene &scene, const float3 specular_tint)
{
  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  ShaderNode *node = create_node_by_name(*graph, "principled_bsdf");
  set_enum(node, "distribution", "ggx");
  node->input("Base Color")->set(make_float3(1.0f, 1.0f, 1.0f));
  node->input("Metallic")->set(0.0f);
  node->input("Roughness")->set(0.3f);
  node->input("Specular Tint")->set(specular_tint);
  graph->connect(node->output("BSDF"), graph->output()->input("Surface"));
  add_shader(scene, std::move(graph));
}

/* One evaluation of shader `shader_id`, at a head-on hit (front face: N = Ng = wi = +Z) or a back
 * face (N = Ng = -Z, wi = -Z, SD_BACKFACING set, as shader setup leaves it: V1X-BACKFACE). The
 * globals are kept, because the vendored samplers take them. */
struct Evaluation {
  std::unique_ptr<KernelGlobalsCPU> globals;
  ShaderData sd;
  PainterlySvmMaterial material;
};

void evaluate(const Scene &scene, const int shader_id, const bool back_face, Evaluation &out)
{
  out.globals = std::make_unique<KernelGlobalsCPU>(painterly_svm_test_globals());
  KernelGlobalsCPU &globals = *out.globals;
  PainterlyShaderManager::bind_kernel_globals(scene.dscene, globals);
  out.sd = painterly_svm_test_shader_data(globals, shader_id);
  out.sd.flag = scene.dscene.shaders[shader_id].flags;
  const float z = back_face ? -1.0f : 1.0f;
  out.sd.N = make_float3(0.0f, 0.0f, z);
  out.sd.Ng = out.sd.N;
  out.sd.wi = make_float3(0.0f, 0.0f, z);
  out.sd.type = PRIMITIVE_TRIANGLE;
  if (back_face) {
    out.sd.flag |= SD_BACKFACING;
  }
  const KernelGlobals kg = &globals;
  svm_eval_nodes<painterly_svm_surface_feature_mask, SHADER_TYPE_SURFACE>(
      kg, nullptr, &out.sd, nullptr, PathRayVisibility(0), uint32_t(0));
  painterly_svm_collect(&out.sd, &out.material);
}

/* The integrator of the tests: row chains, depth 4, the cycles bounce. The seed is fixed. */
KernelPainterlyIntegrator test_integrator()
{
  KernelPainterlyIntegrator p{};
  p.chain = CHAIN_ROW;
  p.lane_length = 1;
  p.seed = 12345u;
  p.bounce = BOUNCE_CYCLES;
  p.u2_mode = U2_SAME;
  p.k0_phase_lock_bits = 0;
  p.max_depth = 4;
  return p;
}

/* SPEC §4's cycles-mode draw, computed here from the formula: u_i = frac(vdc(k_f) + a_i) with
 * a_i = rng_unit(seed, PURPOSE_BOUNCE_SHIFT, depth, i, 0, pass), and cast to float as the sampler
 * takes it (the same cast as painterly_cycles_rand). */
float3 expected_rand(const KernelPainterlyIntegrator &p,
                     const uint64_t k_f,
                     const int pass,
                     const int depth)
{
  double u[3];
  for (uint i = 0; i < 3; i++) {
    const double x = painterly_vdc(k_f);
    const double a = painterly_rng_unit(
        p.seed, PURPOSE_BOUNCE_SHIFT, uint(depth), i, 0u, uint(pass));
    const double sum = x + a;
    u[i] = sum - std::floor(sum);
  }
  return make_float3(float(u[0]), float(u[1]), float(u[2]));
}

}  // namespace

TEST_CASE("cycles-sampled set: the glossy closures of the set and no other closure")
{
  CHECK(painterly_cycles_sampled(CLOSURE_BSDF_MICROFACET_GGX_ID));
  CHECK(painterly_cycles_sampled(CLOSURE_BSDF_MICROFACET_BECKMANN_ID));
  CHECK(painterly_cycles_sampled(CLOSURE_BSDF_ASHIKHMIN_SHIRLEY_ID));
  // The shaped closures entered the set with V1X-SHEENTOON (test_cycles_shaped.cpp), and the
  // glass and refraction closures with V1X-TRANSMISSION (test_cycles_glass.cpp).
  CHECK(painterly_cycles_sampled(CLOSURE_BSDF_ASHIKHMIN_VELVET_ID));
  CHECK(painterly_cycles_sampled(CLOSURE_BSDF_GLOSSY_TOON_ID));
  CHECK(painterly_cycles_sampled(CLOSURE_BSDF_MICROFACET_GGX_GLASS_ID));
  CHECK(painterly_cycles_sampled(CLOSURE_BSDF_MICROFACET_BECKMANN_GLASS_ID));
  CHECK(painterly_cycles_sampled(CLOSURE_BSDF_MICROFACET_GGX_REFRACTION_ID));
  CHECK(painterly_cycles_sampled(CLOSURE_BSDF_MICROFACET_BECKMANN_REFRACTION_ID));
  // Outside the set: plain Lambert (SPEC §4, the diffuse family keeps its own card).
  CHECK(!painterly_cycles_sampled(CLOSURE_BSDF_DIFFUSE_ID));
}

TEST_CASE("cycles-mode draw: one shift per dimension, u3 uses shift index 2 (SPEC §4)")
{
  const KernelPainterlyIntegrator p = test_integrator();
  // Draw indices from a chain start: the first, a mid-chain one, and one past the 2^23 period.
  const uint64_t draws[] = {1, 7, 1000003, (uint64_t(1) << 23) + 5};
  for (const uint64_t k_f : draws) {
    for (int pass = 0; pass < 3; pass++) {
      for (int depth = 0; depth < 3; depth++) {
        const float3 got = painterly_cycles_rand(p, k_f, pass, depth);
        const float3 want = expected_rand(p, k_f, pass, depth);
        CHECK(got.x == want.x);
        CHECK(got.y == want.y);
        CHECK(got.z == want.z);
        CHECK(got.x >= 0.0f);
        CHECK(got.x < 1.0f);
        CHECK(got.z < 1.0f);
      }
    }
  }
}

TEST_CASE("cycles-sampled bounce: the vendored sampler with the cycles-mode draw, exact")
{
  const unique_ptr<Scene> scene = make_scene();
  add_bsdf_shader(*scene, "glossy_bsdf", "ggx", make_float3(0.5f, 0.25f, 1.0f), 0.3f, 0.0f);
  add_bsdf_shader(*scene, "glossy_bsdf", "beckmann", make_float3(0.5f, 0.25f, 1.0f), 0.3f, 0.0f);
  add_bsdf_shader(
      *scene, "glossy_bsdf", "ashikhmin_shirley", make_float3(0.5f, 0.25f, 1.0f), 0.3f, 0.0f);
  compile(*scene);

  const KernelPainterlyIntegrator p = test_integrator();
  const double p_k = 0.5;
  int successes = 0;
  // Front and back faces. A back face needs the flipped normal (V1X-BACKFACE): the sampler
  // rejects cos_NI <= 0, so the back face gives samples only with the flip.
  for (const bool back_face : {false, true}) {
    for (int shader = 0; shader < 3; shader++) {
      Evaluation e;
      evaluate(*scene, shader, back_face, e);
      REQUIRE(e.material.num_lobes == 1);
      REQUIRE(e.material.closure[0] == 0);
      const ccl_private ShaderClosure *sc = &e.sd.closure[0];
      int shader_successes = 0;
      for (int row = 0; row < 4; row++) {
        for (int pass = 0; pass < 2; pass++) {
          for (int depth = 0; depth < 2; depth++) {
            const uint64_t base = painterly_bounce_base(p, 0, 0, row, row + 1, pass);
            const uint64_t k_f = base + uint64_t(depth) + 1;
            const float3 rand = expected_rand(p, k_f, pass, depth);

            // The vendored sampler of this closure, called directly with the same arguments.
            Spectrum eval = zero_spectrum();
            float3 wo = make_float3(0.0f);
            float pdf = 0.0f;
            int label;
            float2 sampled_roughness = make_float2(0.0f);
            float eta = 1.0f;
            if (shader == 2) {
              label = bsdf_ashikhmin_shirley_sample(
                  sc, e.sd.Ng, e.sd.wi, make_float2(rand), &eval, &wo, &pdf, &sampled_roughness);
            }
            else if (shader == 1) {
              label = bsdf_microfacet_beckmann_sample(e.globals.get(),
                                                      sc,
                                                      e.sd.Ng,
                                                      e.sd.wi,
                                                      rand,
                                                      &eval,
                                                      &wo,
                                                      &pdf,
                                                      &sampled_roughness,
                                                      &eta);
            }
            else {
              label = bsdf_microfacet_ggx_sample(e.globals.get(),
                                                 sc,
                                                 e.sd.Ng,
                                                 e.sd.wi,
                                                 rand,
                                                 &eval,
                                                 &wo,
                                                 &pdf,
                                                 &sampled_roughness,
                                                 &eta);
            }

            PainterlyRay ray;
            ray.o = make_double3(0.0);
            ray.d = make_double3(0.0);
            double3 color = make_double3(0.0);
            int got_label = LABEL_NONE;
            const bool ok = painterly_cycles_sampled_bounce(
                e.globals.get(), p, &e.sd, sc, p_k, base, pass, depth, &ray, &color, &got_label);
            CHECK(got_label == label);
            const bool want_ok = label != LABEL_NONE && pdf != 0.0f &&
                                 (eval.x != 0.0f || eval.y != 0.0f || eval.z != 0.0f);
            CHECK(ok == want_ok);
            if (ok && want_ok) {
              shader_successes++;
              // Direction: the sampler's wo. Colour: (sc->weight / p_k) * eval / pdf, in double.
              CHECK(ray.d.x == double(wo.x));
              CHECK(ray.d.y == double(wo.y));
              CHECK(ray.d.z == double(wo.z));
              CHECK(color.x == double(sc->weight.x) / p_k * double(eval.x) / double(pdf));
              CHECK(color.y == double(sc->weight.y) / p_k * double(eval.y) / double(pdf));
              CHECK(color.z == double(sc->weight.z) / p_k * double(eval.z) / double(pdf));
            }
          }
        }
      }
      // Each closure is sampled on some of the draws, so the comparison above is not vacuous.
      CHECK(shader_successes > 0);
      successes += shader_successes;
    }
  }
  CHECK(successes > 0);
}

TEST_CASE("cycles-sampled bounce, dimension 2: a GGX glass choice reads u3 from shift index 2")
{
  const unique_ptr<Scene> scene = make_scene();
  add_bsdf_shader(*scene, "glass_bsdf", "ggx", make_float3(1.0f, 1.0f, 1.0f), 0.3f, 1.5f);
  compile(*scene);
  const KernelPainterlyIntegrator p = test_integrator();

  Evaluation e;
  evaluate(*scene, 0, false, e);
  const ccl_private ShaderClosure *sc = &e.sd.closure[0];
  REQUIRE(sc->type == CLOSURE_BSDF_MICROFACET_GGX_GLASS_ID);

  // The sampler takes its reflect/refract choice from rand.z. With u3 from shift 2 the choice
  // differs from the one that uses u1 in its place, on some draws; the expected values check that
  // rand.z is that shift's u3 exactly (SPEC §4: u3 = frac(vdc(k_f) + a_2)).
  int choice_depends_on_z = 0;
  for (int pass = 0; pass < 4; pass++) {
    for (int row = 0; row < 8; row++) {
      const uint64_t base = painterly_bounce_base(p, 0, 0, row, row + 1, pass);
      const uint64_t k_f = base + 1;
      const float3 rand = painterly_cycles_rand(p, k_f, pass, 0);
      const float3 want = expected_rand(p, k_f, pass, 0);
      CHECK(rand.z == want.z);
      Spectrum eval_a = zero_spectrum(), eval_b = zero_spectrum();
      float3 wo_a = make_float3(0.0f), wo_b = make_float3(0.0f);
      float pdf_a = 0.0f, pdf_b = 0.0f, eta = 1.0f;
      float2 roughness = make_float2(0.0f);
      const int label_a = bsdf_microfacet_ggx_sample(
          e.globals.get(), sc, e.sd.Ng, e.sd.wi, rand, &eval_a, &wo_a, &pdf_a, &roughness, &eta);
      const float3 shared = make_float3(rand.x, rand.y, rand.x);
      const int label_b = bsdf_microfacet_ggx_sample(
          e.globals.get(), sc, e.sd.Ng, e.sd.wi, shared, &eval_b, &wo_b, &pdf_b, &roughness, &eta);
      if (label_a != label_b) {
        choice_depends_on_z++;
      }
    }
  }
  CHECK(choice_depends_on_z > 0);
}

TEST_CASE(
    "cycles selection: a Principled with black Specular Tint keeps its GGX lobe selectable "
    "(V1X-GLOSSY-FIXES, SPEC §6)")
{
  const unique_ptr<Scene> scene = make_scene();
  add_principled_shader(*scene, make_float3(0.0f, 0.0f, 0.0f));
  compile(*scene);
  Evaluation e;
  evaluate(*scene, 0, false, e);

  int k = -1;
  for (int i = 0; i < e.material.num_lobes; i++) {
    const int c = e.material.closure[i];
    if (c >= 0 && painterly_cycles_sampled(e.sd.closure[c].type)) {
      k = i;
    }
  }
  REQUIRE(k >= 0);
  const KernelPainterlyLobe glossy = e.material.lobes[k];
  CHECK(glossy.kind == LOBE_MIRROR);
  // The lobe weight carries f0 times the reflection tint, which is zero here: the old selection
  // by this weight gave the lobe probability 0.
  CHECK(glossy.weight.x == 0.0);
  CHECK(glossy.weight.y == 0.0);
  CHECK(glossy.weight.z == 0.0);
  // Cycles' selection weight, the closure's sample_weight (SPEC §6), is positive, and it is the
  // value the SVM left in the closure.
  const ccl_private ShaderClosure *sc = &e.sd.closure[e.material.closure[k]];
  CHECK(e.material.select_weight[k] == double(sc->sample_weight));
  CHECK(e.material.select_weight[k] > 0.0);

  PainterlyGlobalsCPU kg{};
  KernelPainterlyData data{};
  data.integrator.bounce = BOUNCE_CYCLES;
  data.integrator.seed = 12345u;
  kg.data = &data;

  // bounce = cycles with the closure weights: p_k = s_k / sum_j s_j in lobe order, and the
  // returned weight is w_k / p_k, bit for bit (both are the same double operations). The glossy
  // lobe has p = sample_weight / total, about 1e-4 here (its albedo estimate at normal incidence
  // is small), so the 512 x 512 pixels of the choice give it about 27 draws.
  double total = 0.0;
  for (int j = 0; j < e.material.num_lobes; j++) {
    total = total + e.material.select_weight[j];
  }
  int glossy_draws = 0;
  bool p_exact = true;
  bool weight_exact = true;
  for (int row = 0; row < 512; row++) {
    for (int col = 0; col < 512; col++) {
      const PainterlyLobeChoice c = painterly_choose_lobe(
          &kg, e.material.lobes, e.material.num_lobes, row, col, 0, 0, e.material.select_weight);
      p_exact = p_exact && c.index >= 0 && c.index < e.material.num_lobes &&
                c.p == e.material.select_weight[c.index] / total;
      weight_exact = weight_exact && c.lobe.weight.x == e.material.lobes[c.index].weight.x / c.p &&
                     c.lobe.weight.y == e.material.lobes[c.index].weight.y / c.p &&
                     c.lobe.weight.z == e.material.lobes[c.index].weight.z / c.p;
      glossy_draws += c.index == k ? 1 : 0;
    }
  }
  CHECK(p_exact);
  CHECK(weight_exact);
  CHECK(glossy_draws > 0);

  // Without the selection weights (smallpaint's arithmetic, or a constant material), the lobe of
  // weight 0 has s = 0 and is never chosen, and p is the lobe-weight probability, bit for bit.
  double total_w = 0.0;
  for (int j = 0; j < e.material.num_lobes; j++) {
    total_w = total_w + painterly_select_weight(BOUNCE_CYCLES, e.material.lobes[j].weight);
  }
  bool never_glossy = true;
  bool p_w_exact = true;
  for (int row = 0; row < 512; row++) {
    for (int col = 0; col < 512; col++) {
      const PainterlyLobeChoice c = painterly_choose_lobe(
          &kg, e.material.lobes, e.material.num_lobes, row, col, 0, 0, nullptr);
      never_glossy = never_glossy && c.index != k;
      p_w_exact = p_w_exact &&
                  c.p == painterly_select_weight(BOUNCE_CYCLES, e.material.lobes[c.index].weight) /
                             total_w;
    }
  }
  CHECK(never_glossy);
  CHECK(p_w_exact);
}

TEST_CASE(
    "smallpaint selection of a node material: the Rec.709 luma of the lobe weight, never the "
    "closure sample_weight (V1X-GLOSSY-FIXES, SPEC §6)")
{
  // The same Principled as the cycles case above (black Specular Tint): its glossy lobe has
  // weight 0, so its luma is 0 and smallpaint never chooses it, while its Cycles sample_weight is
  // positive. A mutant that selects by select_weights in smallpaint mode would choose it.
  const unique_ptr<Scene> scene = make_scene();
  add_principled_shader(*scene, make_float3(0.0f, 0.0f, 0.0f));
  compile(*scene);
  Evaluation e;
  evaluate(*scene, 0, false, e);
  REQUIRE(e.material.num_lobes == 2);

  int k = -1;
  for (int i = 0; i < e.material.num_lobes; i++) {
    const int c = e.material.closure[i];
    if (c >= 0 && painterly_cycles_sampled(e.sd.closure[c].type)) {
      k = i;
    }
  }
  REQUIRE(k >= 0);
  REQUIRE(e.material.select_weight[k] > 0.0);
  CHECK(e.material.lobes[k].weight.x == 0.0);
  CHECK(e.material.lobes[k].weight.y == 0.0);
  CHECK(e.material.lobes[k].weight.z == 0.0);

  // Rec.709 luma of each lobe weight, written out here from SPEC §6 (0.2126, 0.7152, 0.0722).
  double luma[2];
  for (int j = 0; j < 2; j++) {
    const double3 w = e.material.lobes[j].weight;
    luma[j] = 0.2126 * w.x + 0.7152 * w.y + 0.0722 * w.z;
  }
  const double total = luma[0] + luma[1];
  REQUIRE(total > 0.0);
  CHECK(luma[k] == 0.0);

  PainterlyGlobalsCPU kg{};
  KernelPainterlyData data{};
  data.integrator.bounce = BOUNCE_SMALLPAINT;
  data.integrator.seed = 12345u;
  kg.data = &data;

  // Selection with the closure sample weights passed in (as the cycles path does): smallpaint
  // must ignore them and pick by luma, with p_k = luma_k / total exactly.
  bool p_exact = true;
  bool glossy_never = true;
  int chosen_other = 0;
  for (int row = 0; row < 512; row++) {
    for (int col = 0; col < 512; col++) {
      const PainterlyLobeChoice c = painterly_choose_lobe(
          &kg, e.material.lobes, e.material.num_lobes, row, col, 0, 0, e.material.select_weight);
      p_exact = p_exact && c.index >= 0 && c.index < 2 && c.p == luma[c.index] / total;
      glossy_never = glossy_never && c.index != k;
      chosen_other += c.index != k ? 1 : 0;
    }
  }
  CHECK(p_exact);
  CHECK(glossy_never);
  CHECK(chosen_other > 0);
}

// Cycles widens a sampled bounce's dD with the average roughness squared of all the hit's closures
// (kernel/integrator/shade_surface.h:585-591, kernel/integrator/surface_shader.h:270-313), not the
// sampled closure's own. The material is a Mix Shader (Fac 0.5) of a rough GGX glossy (roughness
// 0.5) and a sharp one (roughness 0.05), so the two closures differ and the average lies between
// their squared roughnesses. Each sampled draw computes Cycles' average in Cycles' order (the
// sampled closure first, with its sampler's pdf, the others by painterly_closure_pdf in closure
// order) and compares the widened dD bit for bit.
TEST_CASE("cycles-sampled bounce widens dD with the closures' average roughness, as Cycles")
{
  const unique_ptr<Scene> scene = make_scene();
  {
    unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
    ShaderNode *mix = create_node_by_name(*graph, "mix_closure");
    ShaderNode *rough = create_node_by_name(*graph, "glossy_bsdf");
    ShaderNode *sharp = create_node_by_name(*graph, "glossy_bsdf");
    set_enum(rough, "distribution", "ggx");
    set_enum(sharp, "distribution", "ggx");
    rough->input("Color")->set(make_float3(1.0f, 1.0f, 1.0f));
    rough->input("Roughness")->set(0.5f);
    sharp->input("Color")->set(make_float3(1.0f, 1.0f, 1.0f));
    sharp->input("Roughness")->set(0.05f);
    mix->input("Fac")->set(0.5f);
    graph->connect(rough->output("BSDF"), mix->input("Closure1"));
    graph->connect(sharp->output("BSDF"), mix->input("Closure2"));
    graph->connect(mix->output("Closure"), graph->output()->input("Surface"));
    add_shader(*scene, std::move(graph));
  }
  compile(*scene);

  const KernelPainterlyIntegrator p = test_integrator();
  const double p_k = 0.5;
  Evaluation e;
  evaluate(*scene, 0, false, e);
  REQUIRE(e.sd.num_closure == 2);
  REQUIRE(e.sd.closure[0].type == CLOSURE_BSDF_MICROFACET_GGX_ID);
  REQUIRE(e.sd.closure[1].type == CLOSURE_BSDF_MICROFACET_GGX_ID);

  int sampled = 0;
  int differs_from_single = 0;
  for (int k = 0; k < 2; k++) {
    const ccl_private ShaderClosure *sc = &e.sd.closure[k];
    for (int row = 0; row < 4; row++) {
      for (int pass = 0; pass < 2; pass++) {
        for (int depth = 0; depth < 2; depth++) {
          const uint64_t base = painterly_bounce_base(p, 0, 0, row, row + 1, pass);
          const uint64_t k_f = base + uint64_t(depth) + 1;
          const float3 rand = expected_rand(p, k_f, pass, depth);

          // The sampler of the sampled closure, with the same draw: its pdf and direction wo.
          Spectrum eval = zero_spectrum();
          float3 wo = make_float3(0.0f);
          float pdf = 0.0f;
          const int label = painterly_sample_cycles_closure(
              e.globals.get(), &e.sd, sc, rand, &eval, &wo, &pdf);
          const bool ok = label != LABEL_NONE && pdf != 0.0f &&
                          (eval.x != 0.0f || eval.y != 0.0f || eval.z != 0.0f);
          if (!ok) {
            continue;
          }

          // Cycles' average: the sampled closure first with its sampler's pdf, then the others.
          float sum_pdf = pdf * sc->sample_weight;
          float sum_pdf_roughness_squared = sum_pdf * bsdf_get_specular_roughness_squared(sc);
          for (int i = 0; i < e.sd.num_closure; i++) {
            const ccl_private ShaderClosure *other = &e.sd.closure[i];
            if (other == sc) {
              continue;
            }
            const float other_pdf = painterly_closure_pdf(e.globals.get(), &e.sd, other, wo);
            if (other_pdf != 0.0f) {
              const float weight = other_pdf * other->sample_weight;
              sum_pdf += weight;
              sum_pdf_roughness_squared += weight * bsdf_get_specular_roughness_squared(other);
            }
          }
          const float avg = sum_pdf > 0.0f ? sum_pdf_roughness_squared / sum_pdf : 0.0f;

          PainterlyRay ray;
          ray.o = make_double3(0.0);
          ray.d = make_double3(0.0);
          ray.dP = 0.0f;
          ray.dD = 0.0f;
          double3 color = make_double3(0.0);
          int bounce_label = LABEL_NONE;
          REQUIRE(painterly_cycles_sampled_bounce(
              e.globals.get(), p, &e.sd, sc, p_k, base, pass, depth, &ray, &color, &bounce_label));
          sampled++;
          // Cycles' bsdf_widen_dD with the average, scale 1: dD = sqrt(avg) from dD = 0.
          CHECK(ray.dD == std::sqrt(avg));
          CHECK(ray.dD == painterly_widen_dD(0.0f, avg));
          if (avg != bsdf_get_specular_roughness_squared(sc)) {
            differs_from_single++;
          }
        }
      }
    }
  }
  // Both closures are sampled on some draws, and on some of them the average differs from the
  // sampled closure's own roughness squared, so the comparison is not vacuous.
  CHECK(sampled > 0);
  CHECK(differs_from_single > 0);
}

CCL_NAMESPACE_END
