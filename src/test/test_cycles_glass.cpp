/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* Cycles-sampled glass and refraction in bounce = cycles (V1X-TRANSMISSION; SPEC §4
 * "Cycles-sampled lobes", §6 "Back faces"; painterly/kernel/closure/cycles_sampled.h, ruling D2).
 *
 * The smallpaint table: a fixed scene of node glass spheres (smooth and rough, front and back
 * faces, total internal reflection) rendered in bounce = smallpaint. Its film and K counts hold
 * the bits of main, pinned here (memcmp through an FNV-1a hash of the raw bytes). */

#include "cycles_svm_test_support.h"

#include "cycles/shader_node_registry.h"
#include "painterly/integrator/buffers.h"
#include "painterly/integrator/path_trace.h"
#include "painterly/kernel/closure/bounce.h"
#include "painterly/kernel/closure/cycles_sampled.h"
#include "painterly/kernel/globals.h"
#include "painterly/kernel/sample/sampler.h"
#include "painterly/kernel/svm/collect.h"
#include "painterly/kernel/types.h"
#include "painterly/scene/device_scene.h"
#include "painterly/scene/scene.h"
#include "painterly/scene/svm/shader_manager.h"
#include "painterly/util/thread_pool.h"

#include "graph/node_type.h"
#include "scene/scene.h"
#include "scene/shader.h"
#include "scene/shader_graph.h"
#include "scene/shader_nodes.h"

#include "util/array.h"
#include "util/progress.h"

#include <doctest/doctest.h>

#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <memory>
#include <vector>

CCL_NAMESPACE_BEGIN

namespace {

/* The table's render: a small image and two passes on one thread (the table is pinned, so the
 * sizes are part of it). */
constexpr int TABLE_WIDTH = 48;
constexpr int TABLE_HEIGHT = 48;
constexpr int TABLE_PASSES = 2;
/* The rough cube's pinned mean (render_cube_furnace, roughness 0.3), from this card's build. */
constexpr double PINNED_ROUGH_CUBE_MEAN = 0.98182306382754014;

KernelPainterlyLobe lobe(const int kind, const double3 weight, const double ior = 0.0)
{
  KernelPainterlyLobe l{};
  l.kind = kind;
  l.weight = weight;
  l.ior = ior;
  return l;
}

/* FNV-1a over the raw bytes: a bit-exact digest (the bytes of -0.0 and +0.0 differ). */
uint64_t fnv1a(const void *data, const size_t bytes, uint64_t hash)
{
  const unsigned char *p = static_cast<const unsigned char *>(data);
  for (size_t i = 0; i < bytes; i++) {
    hash ^= p[i];
    hash *= 1099511628211ull;
  }
  return hash;
}

/* A node Glass BSDF (GGX, Color white, IOR 1.45) at roughness `roughness`, to the Surface. */
std::unique_ptr<ShaderGraph> node_glass(const float roughness)
{
  painterly_cycles_shader_node_types();
  std::unique_ptr<ShaderGraph> graph = std::make_unique<ShaderGraph>();
  const NodeType *type = NodeType::find(ustring("glass_bsdf"));
  REQUIRE(type != nullptr);
  ShaderNode *glass = graph->create_node(type);
  const SocketType *distribution = type->find_input(ustring("distribution"));
  REQUIRE(distribution != nullptr);
  glass->set(*distribution, ustring("ggx"));
  glass->input("Color")->set(make_float3(1.0f, 1.0f, 1.0f));
  glass->input("Roughness")->set(roughness);
  glass->input("IOR")->set(1.45f);
  graph->connect(glass->output("BSDF"), graph->output()->input("Surface"));
  return graph;
}

/* The table scene: a diffuse wall, a light sphere, and two node glass spheres in front of the
 * wall, one smooth and one rough, so that the camera rays hit both faces of each, and inside
 * the spheres the paths reach total internal reflection. Smallpaint's own camera and knobs. */
PainterlyRenderBuffers render_table(const int bounce)
{
  PainterlyScene scene;
  const double3 black = make_double3(0.0);
  const int wall = scene.add_material({lobe(LOBE_DIFFUSE, make_double3(0.6), 0.0)}, black);
  const int light = scene.add_material({lobe(LOBE_DIFFUSE, black, 0.0)}, make_double3(120.0));
  const int smooth = scene.add_node_material(scene.add_shader(node_glass(0.0f)));
  const int rough = scene.add_node_material(scene.add_shader(node_glass(0.3f)));

  scene.add_plane(make_double3(0.0, 0.0, 1.0), 5.5, wall, -1);
  scene.add_sphere(make_double3(-1.9, 0.0, -3.0), 0.5, light, SPHERE_GHOST, -1, nullptr);
  scene.add_sphere(make_double3(-0.6, 0.0, -3.0), 0.8, smooth, SPHERE_GHOST, -1, nullptr);
  scene.add_sphere(make_double3(1.2, 0.0, -3.0), 0.8, rough, SPHERE_GHOST, -1, nullptr);

  scene.set_camera_smallpaint(TABLE_WIDTH, TABLE_HEIGHT);
  scene.integrator.set_bounce(bounce);
  scene.integrator.set_spiral_frame(SPIRAL_FRAME_SMALLPAINT);
  scene.integrator.set_max_depth(20);
  scene.integrator.set_diffuse_gain(0.1f);
  scene.integrator.set_emission_gain(2.0f);
  scene.integrator.set_ray_epsilon(1e-4f);
  scene.integrator.set_continue_after_emitter(true);

  PainterlyDeviceScene ds;
  scene.device_update(ds);
  PainterlyThreadPool pool(1);
  PainterlyRenderBuffers buffers;
  buffers.reset(TABLE_WIDTH, TABLE_HEIGHT);
  const PainterlyGlobalsCPU kg = ds.globals();
  PainterlyPathTrace trace(kg, buffers, pool);
  const std::atomic<bool> never_cancelled{false};
  REQUIRE(trace.render_passes(0, TABLE_PASSES, never_cancelled));
  return buffers;
}

}  // namespace

TEST_CASE("glass table, bounce = smallpaint: the film and K counts of the node glass spheres")
{
  const PainterlyRenderBuffers buffers = render_table(BOUNCE_SMALLPAINT);
  uint64_t hash = 1469598103934665603ull;
  hash = fnv1a(buffers.combined.data(), buffers.combined.size() * sizeof(double), hash);
  hash = fnv1a(buffers.k_consumed.data(), buffers.k_consumed.size() * sizeof(uint64_t), hash);
  uint64_t k_total = 0;
  for (const uint64_t k : buffers.k_consumed) {
    k_total += k;
  }
  // Pinned from main (6b0c36d) before this card's change: the smallpaint branch is bit-identical.
  CHECK(hash == 0x6d4e9743b4001974ull);
  CHECK(k_total == 6070u);
}

TEST_CASE("glass table, bounce = cycles: the film is finite and non-negative")
{
  const PainterlyRenderBuffers buffers = render_table(BOUNCE_CYCLES);
  bool finite = true;
  bool non_negative = true;
  for (const double v : buffers.combined) {
    finite = finite && std::isfinite(v);
    non_negative = non_negative && v >= 0.0;
  }
  CHECK(finite);
  CHECK(non_negative);
  CHECK(buffers.combined.size() == size_t(TABLE_WIDTH) * TABLE_HEIGHT * 3);
}

/* A white furnace of a glass cube (triangles, outward winding, half-size 1, centred at z = -3), a
 * constant background of radiance 1 and emission_gain 1: every path leaves the cube and reaches
 * the background, so an energy-conserving smooth glass gives 1 on every pixel. Inside the cube the
 * paths meet total internal reflections, which bounce = cycles must continue (SPEC §4, §6). */
PainterlyRenderBuffers render_cube_furnace(const int bounce, const float roughness, int *passes)
{
  PainterlyScene scene;
  const std::vector<float> vertices = {-1, -1, -1, 1, -1, -1, 1, 1, -1, -1, 1, -1,
                                       -1, -1, 1,  1, -1, 1,  1, 1, 1,  -1, 1, 1};
  const std::vector<uint32_t> triangles = {0, 2, 1, 0, 3, 2, 4, 5, 6, 4, 6, 7, 0, 1, 5, 0, 5, 4,
                                           3, 7, 6, 3, 6, 2, 0, 4, 7, 0, 7, 3, 1, 2, 6, 1, 6, 5};
  const int glass = scene.add_node_material(scene.add_shader(node_glass(roughness)));
  const std::vector<int> tri_material(triangles.size() / 3, glass);
  const int mesh = scene.add_mesh(vertices, triangles, tri_material, {}, {}, {});
  const float translate_z[12] = {
      1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f, -3.0f};
  scene.add_object(mesh, translate_z, -1);
  scene.set_background(make_double3(1.0));

  scene.set_camera_smallpaint(TABLE_WIDTH, TABLE_HEIGHT);
  scene.integrator.set_bounce(bounce);
  scene.integrator.set_spiral_frame(SPIRAL_FRAME_SMALLPAINT);
  scene.integrator.set_max_depth(20);
  scene.integrator.set_diffuse_gain(0.1f);
  scene.integrator.set_emission_gain(1.0f);
  scene.integrator.set_ray_epsilon(1e-4f);
  scene.integrator.set_continue_after_emitter(true);

  PainterlyDeviceScene ds;
  scene.device_update(ds);
  PainterlyThreadPool pool(1);
  PainterlyRenderBuffers buffers;
  buffers.reset(TABLE_WIDTH, TABLE_HEIGHT);
  const PainterlyGlobalsCPU kg = ds.globals();
  PainterlyPathTrace trace(kg, buffers, pool);
  const std::atomic<bool> never_cancelled{false};
  REQUIRE(trace.render_passes(0, TABLE_PASSES, never_cancelled));
  *passes = buffers.passes_done;
  return buffers;
}

/* ---- The sampler cases: bounce = cycles on Cycles' own closures (SPEC §4). ---- */

namespace {

/* A Scene whose shader_manager is a PainterlyShaderManager (card T6.5). */
unique_ptr<Scene> make_svm_scene()
{
  painterly_cycles_shader_node_types();
  unique_ptr<Scene> scene = make_unique<Scene>();
  scene->shader_manager = make_unique<PainterlySvmTestShaderManager>();
  return scene;
}

Shader *add_svm_shader(Scene &scene, unique_ptr<ShaderGraph> &&graph)
{
  unique_ptr<Shader> shader = make_unique<Shader>();
  shader->set_graph(std::move(graph));
  shader->reference();
  scene.shaders.push_back(std::move(shader));
  return scene.shaders[scene.shaders.size() - 1];
}

void compile_svm_scene(Scene &scene)
{
  Progress progress;
  PainterlySvmTestShaderManager &manager = static_cast<PainterlySvmTestShaderManager &>(
      *scene.shader_manager);
  manager.device_update_pre(nullptr, &scene.dscene, &scene, progress);
  manager.device_update_post(nullptr, &scene.dscene, &scene, progress);
  manager.device_update_lookup_tables(&scene.dscene, &scene);
}

/* One node Glass or Refraction BSDF (white Color) with the distribution, roughness and IOR. */
void add_transmission_shader(Scene &scene,
                             const char *node_type,
                             const char *distribution,
                             const float roughness,
                             const float ior)
{
  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  const NodeType *type = NodeType::find(ustring(node_type));
  REQUIRE(type != nullptr);
  ShaderNode *node = graph->create_node(type);
  const SocketType *socket = type->find_input(ustring("distribution"));
  REQUIRE(socket != nullptr);
  node->set(*socket, ustring(distribution));
  node->input("Color")->set(make_float3(1.0f, 1.0f, 1.0f));
  node->input("Roughness")->set(roughness);
  node->input("IOR")->set(ior);
  graph->connect(node->output("BSDF"), graph->output()->input("Surface"));
  add_svm_shader(scene, std::move(graph));
}

/* SPEC §4's cycles-mode draw, from the formula: u_i = frac(vdc(k_f) + a_i), a_i =
 * rng_unit(seed, PURPOSE_BOUNCE_SHIFT, depth, i, 0, pass), cast to float as the sampler takes it.
 */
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

/* One shader evaluation at a hit. wi is (sin, 0, cos * z) for the angle given by its sine:
 * z = +1 for a front face (N = Ng = +Z), z = -1 for a back face (N = Ng = -Z, SD_BACKFACING set,
 * which the SVM uses to invert the glass IOR, as shader setup leaves it: V1X-BACKFACE). */
struct Evaluation {
  std::unique_ptr<KernelGlobalsCPU> globals;
  ShaderData sd;
  PainterlySvmMaterial material;
};

void evaluate_at(const Scene &scene,
                 const int shader_id,
                 const bool back_face,
                 const float wi_sine,
                 Evaluation &out)
{
  out.globals = std::make_unique<KernelGlobalsCPU>(painterly_svm_test_globals());
  KernelGlobalsCPU &globals = *out.globals;
  PainterlyShaderManager::bind_kernel_globals(scene.dscene, globals);
  out.sd = painterly_svm_test_shader_data(globals, shader_id);
  out.sd.flag = scene.dscene.shaders[shader_id].flags;
  const float z = back_face ? -1.0f : 1.0f;
  out.sd.N = make_float3(0.0f, 0.0f, z);
  out.sd.Ng = out.sd.N;
  const float cos_wi = std::sqrt(1.0f - wi_sine * wi_sine);
  out.sd.wi = make_float3(wi_sine, 0.0f, z * cos_wi);
  out.sd.type = PRIMITIVE_TRIANGLE;
  if (back_face) {
    out.sd.flag |= SD_BACKFACING;
  }
  const KernelGlobals kg = &globals;
  svm_eval_nodes<painterly_svm_surface_feature_mask, SHADER_TYPE_SURFACE>(
      kg, nullptr, &out.sd, nullptr, PathRayVisibility(0), uint32_t(0));
  painterly_svm_collect(&out.sd, &out.material);
}

/* The vendored sampler of closure `sc` on `sd`, called directly, as the expected value of the
 * cycles-sampled path (the dispatch of painterly_sample_cycles_closure). */
int direct_sample(KernelGlobalsCPU *kg,
                  const ccl_private ShaderData *sd,
                  const ccl_private ShaderClosure *sc,
                  const float3 rand,
                  Spectrum *eval,
                  float3 *wo,
                  float *pdf)
{
  float2 roughness = make_float2(0.0f);
  float eta = 1.0f;
  if (sc->type == CLOSURE_BSDF_MICROFACET_BECKMANN_GLASS_ID ||
      sc->type == CLOSURE_BSDF_MICROFACET_BECKMANN_REFRACTION_ID)
  {
    return bsdf_microfacet_beckmann_sample(
        kg, sc, sd->Ng, sd->wi, rand, eval, wo, pdf, &roughness, &eta);
  }
  return bsdf_microfacet_ggx_sample(kg, sc, sd->Ng, sd->wi, rand, eval, wo, pdf, &roughness, &eta);
}

}  // namespace

TEST_CASE("cycles-sampled glass and refraction: the set holds the four closure types")
{
  CHECK(painterly_cycles_sampled(CLOSURE_BSDF_MICROFACET_GGX_GLASS_ID));
  CHECK(painterly_cycles_sampled(CLOSURE_BSDF_MICROFACET_BECKMANN_GLASS_ID));
  CHECK(painterly_cycles_sampled(CLOSURE_BSDF_MICROFACET_GGX_REFRACTION_ID));
  CHECK(painterly_cycles_sampled(CLOSURE_BSDF_MICROFACET_BECKMANN_REFRACTION_ID));
  CHECK(!painterly_cycles_sampled(CLOSURE_BSDF_TRANSPARENT_ID));
  CHECK(!painterly_cycles_sampled(CLOSURE_BSDF_TRANSLUCENT_ID));
}

TEST_CASE("cycles-sampled glass: the vendored sampler with the cycles-mode draw, exact")
{
  // Rough and smooth glass, Beckmann glass, GGX refraction; front and back faces at two
  // angles. Smooth glass at a back face and a grazing angle is in total internal reflection on
  // most draws; the others mix reflections and refractions.
  struct Case {
    const char *node;
    const char *distribution;
    float roughness;
    float ior;
  };
  const Case cases[] = {
      {"glass_bsdf", "ggx", 0.3f, 1.45f},
      {"glass_bsdf", "ggx", 0.0f, 1.45f},
      {"glass_bsdf", "beckmann", 0.3f, 1.45f},
      {"refraction_bsdf", "ggx", 0.3f, 1.45f},
  };
  const KernelPainterlyIntegrator p = test_integrator();
  const double p_k = 0.5;
  int transmits = 0;
  int reflects = 0;
  for (const Case &c : cases) {
    unique_ptr<Scene> scene = make_svm_scene();
    add_transmission_shader(*scene, c.node, c.distribution, c.roughness, c.ior);
    compile_svm_scene(*scene);
    for (const bool back_face : {false, true}) {
      for (const float wi_sine : {0.0f, 0.5f}) {
        Evaluation e;
        evaluate_at(*scene, 0, back_face, wi_sine, e);
        REQUIRE(e.material.num_lobes == 1);
        REQUIRE(e.material.closure[0] == 0);
        const ccl_private ShaderClosure *sc = &e.sd.closure[0];
        int successes = 0;
        for (int row = 0; row < 32; row++) {
          for (int pass = 0; pass < 2; pass++) {
            for (int depth = 0; depth < 2; depth++) {
              const uint64_t base = painterly_bounce_base(p, 0, 0, row, row + 1, pass);
              const uint64_t k_f = base + uint64_t(depth) + 1;
              const float3 rand = expected_rand(p, k_f, pass, depth);
              Spectrum eval = zero_spectrum();
              float3 wo = make_float3(0.0f);
              float pdf = 0.0f;
              const int label = direct_sample(e.globals.get(), &e.sd, sc, rand, &eval, &wo, &pdf);
              PainterlyRay ray;
              ray.o = make_double3(0.0);
              ray.d = make_double3(0.0);
              double3 color = make_double3(0.0);
              int got_label = LABEL_NONE;
              const bool ok = painterly_cycles_sampled_bounce(
                  e.globals.get(), p, &e.sd, sc, p_k, base, pass, depth, &ray, &color, &got_label);
              const bool want_ok = label != LABEL_NONE && pdf != 0.0f &&
                                   (eval.x != 0.0f || eval.y != 0.0f || eval.z != 0.0f);
              CHECK(ok == want_ok);
              CHECK(got_label == label);
              if (ok && want_ok) {
                successes++;
                CHECK(ray.d.x == double(wo.x));
                CHECK(ray.d.y == double(wo.y));
                CHECK(ray.d.z == double(wo.z));
                CHECK(color.x == double(sc->weight.x) / p_k * double(eval.x) / double(pdf));
                CHECK(color.y == double(sc->weight.y) / p_k * double(eval.y) / double(pdf));
                CHECK(color.z == double(sc->weight.z) / p_k * double(eval.z) / double(pdf));
                transmits += (label & LABEL_TRANSMIT) ? 1 : 0;
                reflects += (label & LABEL_REFLECT) ? 1 : 0;
              }
            }
          }
        }
        CHECK(successes > 0);
      }
    }
  }
  // The comparison covers both reflections and refractions, so it is not one-sided.
  CHECK(transmits > 0);
  CHECK(reflects > 0);
}

TEST_CASE("cycles-sampled glass: total internal reflection reflects in bounce = cycles")
{
  // Smooth glass, IOR 1.45, seen from inside (a back face, N = Ng = -Z). The incident direction is
  // 64 degrees from the normal (sine 0.9). Inside, the critical angle is asin(1/1.45) = 43.6
  // degrees, so every sample is a total internal reflection (the Fresnel reflectance is 1). The
  // path must continue on the reflected ray, not end (SPEC §6 has no TIR end in cycles mode).
  unique_ptr<Scene> scene = make_svm_scene();
  add_transmission_shader(*scene, "glass_bsdf", "ggx", 0.0f, 1.45f);
  compile_svm_scene(*scene);
  const KernelPainterlyIntegrator p = test_integrator();

  Evaluation e;
  evaluate_at(*scene, 0, true, 0.9f, e);
  const ccl_private ShaderClosure *sc = &e.sd.closure[0];
  int reflected = 0;
  for (int row = 0; row < 8; row++) {
    for (int pass = 0; pass < 2; pass++) {
      const uint64_t base = painterly_bounce_base(p, 0, 0, row, row + 1, pass);
      PainterlyRay ray;
      ray.o = make_double3(0.0);
      ray.d = make_double3(0.0);
      double3 color = make_double3(0.0);
      int label = LABEL_NONE;
      const bool ok = painterly_cycles_sampled_bounce(
          e.globals.get(), p, &e.sd, sc, 1.0, base, pass, 0, &ray, &color, &label);
      CHECK(ok);
      CHECK((label & LABEL_REFLECT) != 0);
      // The reflection stays on the incident side: N = Ng = -Z on this back face.
      CHECK(ray.d.z < 0.0);
      reflected += (ok && (label & LABEL_REFLECT)) ? 1 : 0;
    }
  }
  CHECK(reflected == 16);
}

TEST_CASE("glass furnace, bounce = cycles: a smooth glass cube keeps every pixel at 1")
{
  // Total internal reflection inside the cube continues the path (the cycles-sampled reflection),
  // so every pixel is the background's 1 up to rounding. A path that ends at a reflection loses
  // its share (the Fresnel reflectance, several percent), which this check sees.
  int passes = 0;
  const PainterlyRenderBuffers buffers = render_cube_furnace(BOUNCE_CYCLES, 0.0f, &passes);
  REQUIRE(passes == TABLE_PASSES);
  double worst = 0.0;
  for (const double v : buffers.combined) {
    worst = std::fmax(worst, std::fabs(v / passes - 1.0));
  }
  CHECK(worst < 1e-4);
}

TEST_CASE("glass furnace, bounce = cycles: a rough glass cube's mean is pinned (back-face IOR)")
{
  // Rough glass is not energy-exact (single-scattering microfacets), and its value depends on the
  // IOR the sampler uses on a back face (the SVM's inverted 1/ior, V1X-BACKFACE). The mean is
  // pinned from this card's implementation: an independent reference is the Cycles sampler called
  // in the cases above, and this case catches a change of the IOR the path hands it.
  int passes = 0;
  const PainterlyRenderBuffers buffers = render_cube_furnace(BOUNCE_CYCLES, 0.3f, &passes);
  REQUIRE(passes == TABLE_PASSES);
  double sum = 0.0;
  for (const double v : buffers.combined) {
    sum += v;
  }
  const double mean = sum / (double(passes) * double(buffers.combined.size()));
  CHECK(std::fabs(mean - PINNED_ROUGH_CUBE_MEAN) <= 1e-9 * PINNED_ROUGH_CUBE_MEAN);
  CHECK(mean < 1.0);
}

CCL_NAMESPACE_END
