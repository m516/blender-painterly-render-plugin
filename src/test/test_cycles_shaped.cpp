/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* The shaped closures in bounce = cycles (V1X-SHEENTOON; SPEC §4 "Shaped closures" and
 * "Cycles-sampled lobes", §6; painterly/kernel/closure/cycles_sampled.h and integrator/path.h,
 * LOBE_DIFFUSE).
 *
 * The seven closures are sheen (roughness 0.3 and 0.7), Ashikhmin velvet, diffuse toon, glossy
 * toon, translucent and Oren-Nayar, and rough translucent, which the vendored SVM never writes
 * (its sampler is reached only through the set's membership). Each is sampled by the vendored
 * Cycles sampler of its closure with the cycles-mode draw (SPEC §4), and its vertex colour is
 * (sc->weight / p_k) · eval / pdf. The checks:
 * - the membership of the set (exact);
 * - the sampler's direction and colour, exact against the vendored sampler called here with SPEC
 * §4's draw, for front and back faces;
 * - K: one draw for each diffuse-kind closure and none for velvet and glossy toon, and k_consumed
 * equal in both bounce modes when every path has one bounce (max_depth 1);
 * - the direction is the sampler's, not steered by the spiral frame: the radiance of a scene with
 * no Lambert surface is bit-identical under two spiral frames;
 * - bounce = smallpaint is bit-identical to main for a stored table of film hashes (the table was
 *   computed at the base commit, before the shaped closures entered the cycles-sampled set).
 * Every comparison is exact (CHECK on values), so no tolerance appears. */

#include "cycles_svm_test_support.h"

#include "cycles/shader_node_registry.h"
#include "painterly/kernel/closure/bounce.h"
#include "painterly/kernel/closure/cycles_sampled.h"
#include "painterly/kernel/closure/lobe.h"
#include "painterly/kernel/globals.h"
#include "painterly/kernel/integrator/path.h"
#include "painterly/kernel/sample/sampler.h"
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

#include <doctest/doctest.h>

#include <cmath>
#include <cstdint>
#include <memory>
#include <vector>

CCL_NAMESPACE_BEGIN

namespace {

/* The image of the path tests: 100 by 100, two passes (scene parameters, not tuned). */
constexpr int WIDTH = 100;
constexpr int HEIGHT = 100;
constexpr int PASSES = 2;
/* The sphere and the emitter plane (SPEC §5 ghost sphere; SPEC §9 plane n.p + d = 0). The plane
 * z = -5.5 faces the sphere, so a sampled direction with a negative z reaches it and any other
 * direction reaches the black background. */
const double3 SPHERE_CENTRE = make_double3(1.95, -1.75, -3.1);
constexpr double SPHERE_RADIUS = 0.6;
constexpr double EMITTER_D = 5.5;
constexpr double EMISSION = 4.0;
constexpr double DIFFUSE_GAIN = double(0.1f);
constexpr double EMISSION_GAIN = 2.0;

/* The seven shaped closures of the set, in the order of the stored hash table. Their closures are
 * built here with the setup calls of the SVM (svm/closure.h:840-905), so the samplers read the
 * same fields a node would give them. */
struct ShapedCase {
  const char *name;
  ClosureType type;
  bool diffuse_kind; /* LOBE_DIFFUSE (SPEC §4): one K draw; false is a mirror-kind lobe with none.
                      */
  float roughness; /* Sheen and Oren-Nayar roughness, velvet sigma; unused by toon and translucent.
                    */
};
constexpr ShapedCase CASES[] = {
    {"sheen.r0.3", CLOSURE_BSDF_SHEEN_ID, true, 0.3f},
    {"sheen.r0.7", CLOSURE_BSDF_SHEEN_ID, true, 0.7f},
    {"velvet", CLOSURE_BSDF_ASHIKHMIN_VELVET_ID, false, 0.5f},
    {"diffuse_toon", CLOSURE_BSDF_DIFFUSE_TOON_ID, true, 0.0f},
    {"glossy_toon", CLOSURE_BSDF_GLOSSY_TOON_ID, false, 0.0f},
    {"translucent", CLOSURE_BSDF_TRANSLUCENT_ID, true, 0.0f},
    {"oren_nayar", CLOSURE_BSDF_OREN_NAYAR_ID, true, 0.5f},
};

/* A Scene whose shader_manager is a PainterlySvmTestShaderManager (card T6.5). */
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

void compile(Scene &scene)
{
  Progress progress;
  shader_manager(scene).device_update_pre(nullptr, &scene.dscene, &scene, progress);
  shader_manager(scene).device_update_post(nullptr, &scene.dscene, &scene, progress);
  shader_manager(scene).device_update_lookup_tables(&scene.dscene, &scene);
}

Shader *add_shader(Scene &scene, unique_ptr<ShaderGraph> &&graph)
{
  unique_ptr<Shader> shader = make_unique<Shader>();
  shader->set_graph(std::move(graph));
  shader->reference();
  scene.shaders.push_back(std::move(shader));
  return scene.shaders[scene.shaders.size() - 1];
}

/* Shader data of a head-on hit (front face: N = Ng = wi = +Z) or a back face (N = Ng = -Z, wi =
 * -Z, SD_BACKFACING set, as shader setup leaves it: V1X-BACKFACE), with the closure built for `c`
 * by the setup calls of the SVM. The globals are kept, because the samplers take them. */
struct Evaluation {
  std::unique_ptr<KernelGlobalsCPU> globals;
  ShaderData sd;
};

void build_closure(KernelGlobals kg, ShaderData &sd, const ShapedCase &c)
{
  const Spectrum weight = make_spectrum(0.75f);
  const float3 N = sd.N;
  switch (c.type) {
    case CLOSURE_BSDF_SHEEN_ID: {
      ccl_private SheenBsdf *bsdf = (ccl_private SheenBsdf *)bsdf_alloc(
          &sd, sizeof(SheenBsdf), weight);
      REQUIRE(bsdf != nullptr);
      bsdf->N = N;
      bsdf->roughness = c.roughness;
      sd.flag |= bsdf_sheen_setup(kg, &sd, bsdf);
      break;
    }
    case CLOSURE_BSDF_ASHIKHMIN_VELVET_ID: {
      ccl_private VelvetBsdf *bsdf = (ccl_private VelvetBsdf *)bsdf_alloc(
          &sd, sizeof(VelvetBsdf), weight);
      REQUIRE(bsdf != nullptr);
      bsdf->N = N;
      bsdf->sigma = c.roughness;
      sd.flag |= bsdf_ashikhmin_velvet_setup(bsdf);
      break;
    }
    case CLOSURE_BSDF_DIFFUSE_TOON_ID:
    case CLOSURE_BSDF_GLOSSY_TOON_ID: {
      ccl_private ToonBsdf *bsdf = (ccl_private ToonBsdf *)bsdf_alloc(
          &sd, sizeof(ToonBsdf), weight);
      REQUIRE(bsdf != nullptr);
      bsdf->N = N;
      bsdf->size = 0.5f;
      bsdf->smooth = 0.0f;
      sd.flag |= (c.type == CLOSURE_BSDF_DIFFUSE_TOON_ID) ? bsdf_diffuse_toon_setup(bsdf) :
                                                            bsdf_glossy_toon_setup(bsdf);
      break;
    }
    case CLOSURE_BSDF_TRANSLUCENT_ID:
      bsdf_translucent_setup(&sd, N, weight);
      break;
    case CLOSURE_BSDF_OREN_NAYAR_ID:
      bsdf_oren_nayar_setup(&sd, N, weight, c.roughness, make_spectrum(0.5f));
      break;
    default:
      REQUIRE(false);
  }
  REQUIRE(sd.num_closure == 1);
  REQUIRE(sd.closure[0].type == c.type);
}

void evaluate(const Scene &scene, const bool back_face, const ShapedCase &c, Evaluation &out)
{
  out.globals = std::make_unique<KernelGlobalsCPU>(painterly_svm_test_globals());
  KernelGlobalsCPU &globals = *out.globals;
  PainterlyShaderManager::bind_kernel_globals(scene.dscene, globals);
  out.sd = painterly_svm_test_shader_data(globals, 0);
  out.sd.flag = 0;
  out.sd.num_closure = 0;
  const float z = back_face ? -1.0f : 1.0f;
  out.sd.N = make_float3(0.0f, 0.0f, z);
  out.sd.Ng = out.sd.N;
  out.sd.wi = make_float3(0.0f, 0.0f, z);
  out.sd.type = PRIMITIVE_TRIANGLE;
  if (back_face) {
    out.sd.flag |= SD_BACKFACING;
  }
  build_closure(&globals, out.sd, c);
}

/* The integrator of the sampler tests: row chains, depth 4, the cycles bounce. */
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

/* SPEC §4's cycles-mode draw, from the formula: u_i = frac(vdc(k_f) + a_i), a_i = rng_unit(seed,
 * PURPOSE_BOUNCE_SHIFT, depth, i, 0, pass), cast to float as the sampler takes it. */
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

/* The vendored sampler of closure `sc`, called directly with the arguments of its bsdf_sample
 * dispatch (bsdf.h:173-331), as the expected values of the tests. */
int direct_sample(const ccl_private ShaderData *sd,
                  const ccl_private ShaderClosure *sc,
                  const float3 rand,
                  ccl_private Spectrum *eval,
                  ccl_private float3 *wo,
                  ccl_private float *pdf)
{
  float2 sampled_roughness = make_float2(0.0f);
  float eta = 1.0f;
  const float2 rand_xy = make_float2(rand);
  switch (sc->type) {
    case CLOSURE_BSDF_SHEEN_ID:
      return bsdf_sheen_sample(sc, sd->Ng, sd->wi, rand_xy, eval, wo, pdf);
    case CLOSURE_BSDF_ASHIKHMIN_VELVET_ID:
      return bsdf_ashikhmin_velvet_sample(sc, sd->Ng, sd->wi, rand_xy, eval, wo, pdf);
    case CLOSURE_BSDF_DIFFUSE_TOON_ID:
      return bsdf_diffuse_toon_sample(sc, sd->Ng, sd->wi, rand_xy, eval, wo, pdf);
    case CLOSURE_BSDF_GLOSSY_TOON_ID:
      return bsdf_glossy_toon_sample(sc, sd->Ng, sd->wi, rand_xy, eval, wo, pdf);
    case CLOSURE_BSDF_TRANSLUCENT_ID:
      return bsdf_translucent_sample(sc, sd->Ng, sd->wi, rand_xy, eval, wo, pdf);
    case CLOSURE_BSDF_OREN_NAYAR_ID:
      return bsdf_oren_nayar_sample(
          sc, sd->Ng, sd->wi, rand_xy, eval, wo, pdf, &sampled_roughness, &eta);
    default:
      return LABEL_NONE;
  }
}

/* The path scene of the path tests. Only Oren-Nayar is built here: a node material needs its
 * Cycles node type, and sheen_bsdf, toon_bsdf and translucent_bsdf have no NODE_DEFINE fragment in
 * third_party/cycles (only diffuse_bsdf is vendored), so their path scenes wait for those
 * fragments. A diffuse node with roughness, on a ghost sphere in front of an emitter plane, and a
 * black background. */
void build_path_scene(PainterlyScene &scene,
                      const int bounce,
                      const int spiral_frame,
                      const int max_depth)
{
  painterly_cycles_shader_node_types();
  std::unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  const NodeType *type = NodeType::find(ustring("diffuse_bsdf"));
  REQUIRE(type != nullptr);
  ShaderNode *node = graph->create_node(type);
  node->input("Color")->set(make_float3(0.5f, 0.25f, 1.0f));
  node->input("Roughness")->set(0.5f);
  graph->connect(node->output("BSDF"), graph->output()->input("Surface"));
  const int shaped = scene.add_node_material(scene.add_shader(std::move(graph)));
  scene.add_sphere(SPHERE_CENTRE, SPHERE_RADIUS, shaped, SPHERE_GHOST, -1, nullptr);
  KernelPainterlyLobe black_lobe{};
  black_lobe.kind = LOBE_DIFFUSE;
  black_lobe.weight = make_double3(0.0);
  const int lit = scene.add_material({black_lobe}, make_double3(EMISSION));
  scene.add_plane(make_double3(0.0, 0.0, 1.0), EMITTER_D, lit, -1);
  scene.set_camera_smallpaint(WIDTH, HEIGHT);
  scene.set_background(make_double3(0.0));
  scene.integrator.set_bounce(bounce);
  scene.integrator.set_spiral_frame(spiral_frame);
  scene.integrator.set_max_depth(max_depth);
  scene.integrator.set_diffuse_gain(float(DIFFUSE_GAIN));
  scene.integrator.set_emission_gain(float(EMISSION_GAIN));
  scene.integrator.set_continue_after_emitter(false);
}

/* Traces every pixel of every pass, with K at the chain start of its row (as trace_one_pixel
 * does). Calls visit(result, diffuse) after each pixel, where diffuse counts the VERTEX_DIFFUSE
 * vertices. */
template<typename Visit> void trace_image(PainterlyScene &scene, Visit visit)
{
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const PainterlyGlobalsCPU kg = ds.globals();
  std::vector<PainterlyPathVertex> scratch(painterly_scratch_vertices(kg.data->integrator));
  for (int pass = 0; pass < PASSES; pass++) {
    for (int row = 0; row < HEIGHT; row++) {
      for (int col = 0; col < WIDTH; col++) {
        for (PainterlyPathVertex &v : scratch) {
          v.kind = VERTEX_END;
        }
        uint64_t K = painterly_chain_start(kg.data->integrator, row, 0, pass);
        const PainterlyPathResult result = painterly_trace_pixel(
            &kg, row, col, pass, &K, scratch.data());
        int diffuse = 0;
        for (const PainterlyPathVertex &v : scratch) {
          diffuse += v.kind == VERTEX_DIFFUSE ? 1 : 0;
        }
        visit(result, diffuse);
      }
    }
  }
}

/* FNV-1a over the bytes of every radiance channel and every K count, in visiting order. */
struct Hash {
  uint64_t h = 1469598103934665603ull;
  void bytes(const void *data, size_t n)
  {
    const unsigned char *b = static_cast<const unsigned char *>(data);
    for (size_t i = 0; i < n; i++) {
      h = (h ^ b[i]) * 1099511628211ull;
    }
  }
  void value(double v)
  {
    bytes(&v, sizeof(v));
  }
  void count(uint64_t v)
  {
    bytes(&v, sizeof(v));
  }
};

/* The stored film hash of bounce = smallpaint at the base commit (main, before V1X-SHEENTOON), for
 * the Oren-Nayar path scene (max depth 4, PASSES passes, WIDTH x HEIGHT). */
constexpr uint64_t SMALLPAINT_OREN_NAYAR = 902247866672723179ull;

}  // namespace

TEST_CASE("shaped closures: the set has the seven shaped closures and no other closure")
{
  for (const ShapedCase &c : CASES) {
    CHECK(painterly_cycles_sampled(c.type));
  }
  // Outside the set: plain Lambert (SPEC §4), the transparent and the glass closures.
  CHECK(!painterly_cycles_sampled(CLOSURE_BSDF_DIFFUSE_ID));
  CHECK(!painterly_cycles_sampled(CLOSURE_BSDF_TRANSPARENT_ID));
  CHECK(!painterly_cycles_sampled(CLOSURE_BSDF_MICROFACET_GGX_GLASS_ID));
}

TEST_CASE("shaped closures: each sampler's direction and colour, exact, front and back faces")
{
  const KernelPainterlyIntegrator p = test_integrator();
  unique_ptr<Scene> scene = make_scene();
  add_shader(*scene, [] {
    std::unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
    const NodeType *type = NodeType::find(ustring("diffuse_bsdf"));
    REQUIRE(type != nullptr);
    ShaderNode *node = graph->create_node(type);
    graph->connect(node->output("BSDF"), graph->output()->input("Surface"));
    return graph;
  }());
  compile(*scene);
  for (const ShapedCase &c : CASES) {
    int successes = 0;
    for (const bool back_face : {false, true}) {
      Evaluation e;
      evaluate(*scene, back_face, c, e);
      const ccl_private ShaderClosure *sc = &e.sd.closure[0];
      for (int row = 0; row < 4; row++) {
        for (int pass = 0; pass < 2; pass++) {
          for (int depth = 0; depth < 2; depth++) {
            const uint64_t base = painterly_bounce_base(p, 0, 0, row, row + 1, pass);
            const uint64_t k_f = base + uint64_t(depth) + 1;
            const float3 rand = expected_rand(p, k_f, pass, depth);

            Spectrum eval = zero_spectrum();
            float3 wo = make_float3(0.0f);
            float pdf = 0.0f;
            const int label = direct_sample(&e.sd, sc, rand, &eval, &wo, &pdf);

            PainterlyRay ray;
            ray.o = make_double3(0.0);
            ray.d = make_double3(0.0);
            double3 color = make_double3(0.0);
            const double p_k = 0.5;
            const bool ok = painterly_cycles_sampled_bounce(
                e.globals.get(), p, &e.sd, sc, p_k, base, pass, depth, &ray, &color);
            const bool want_ok = label != LABEL_NONE && pdf != 0.0f &&
                                 (eval.x != 0.0f || eval.y != 0.0f || eval.z != 0.0f);
            CHECK(ok == want_ok);
            if (ok && want_ok) {
              successes++;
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
    }
    // Each closure is sampled on some of the draws, so the comparison above is not vacuous.
    CHECK(successes > 0);
  }
}

TEST_CASE("shaped closures, K: one draw for each diffuse-kind lobe, the Oren-Nayar path")
{
  // Oren-Nayar is LOBE_DIFFUSE, so each sphere hit draws once; K advances as the draws recorded.
  unique_ptr<PainterlyScene> scene = make_unique<PainterlyScene>();
  build_path_scene(*scene, BOUNCE_CYCLES, SPIRAL_FRAME_SMALLPAINT, 1);
  uint64_t draws = 0;
  uint64_t diffuse_vertices = 0;
  int sphere_hits = 0;
  trace_image(*scene, [&](const PainterlyPathResult &result, int diffuse) {
    draws += result.k_consumed;
    diffuse_vertices += uint64_t(diffuse);
    sphere_hits += diffuse;
    CHECK(result.k_consumed == uint64_t(diffuse));
  });
  CHECK(draws == diffuse_vertices);
  CHECK(sphere_hits > 0);
}

TEST_CASE("shaped closures, k_consumed: equal in both bounce modes when each path has one bounce")
{
  // With max_depth 1 every path has one non-transparent bounce in both modes (the second hit is
  // the last bounce and draws nothing), so the draws of each pixel are the same in both modes.
  unique_ptr<PainterlyScene> cycles = make_unique<PainterlyScene>();
  build_path_scene(*cycles, BOUNCE_CYCLES, SPIRAL_FRAME_SMALLPAINT, 1);
  std::vector<uint64_t> cycles_draws;
  trace_image(*cycles, [&](const PainterlyPathResult &result, int) {
    cycles_draws.push_back(result.k_consumed);
  });

  unique_ptr<PainterlyScene> smallpaint = make_unique<PainterlyScene>();
  build_path_scene(*smallpaint, BOUNCE_SMALLPAINT, SPIRAL_FRAME_SMALLPAINT, 1);
  size_t i = 0;
  bool equal = true;
  trace_image(*smallpaint, [&](const PainterlyPathResult &result, int) {
    equal = equal && i < cycles_draws.size() && result.k_consumed == cycles_draws[i];
    i++;
  });
  CHECK(equal);
  CHECK(i == cycles_draws.size());
}

TEST_CASE("shaped closures: the cycles-mode radiance does not depend on the spiral frame")
{
  // The shaped closures are not steered by F (SPEC §4, "Shaped closures"), and this scene has no
  // Lambert surface. Its radiance is therefore bit-identical under two spiral frames, though the
  // emitter behind the sphere is reached by some sampled directions and not by others.
  // The world frame with a non-zero rotation is not the identity (the smallpaint frame and this
  // camera's frame both are), so a steered direction changes some hits.
  unique_ptr<PainterlyScene> rotated = make_unique<PainterlyScene>();
  build_path_scene(*rotated, BOUNCE_CYCLES, SPIRAL_FRAME_WORLD, 1);
  rotated->integrator.set_spiral_rotation(make_float3(0.4f, 0.3f, 0.2f));
  unique_ptr<PainterlyScene> smallpaint = make_unique<PainterlyScene>();
  build_path_scene(*smallpaint, BOUNCE_CYCLES, SPIRAL_FRAME_SMALLPAINT, 1);
  std::vector<double3> a;
  trace_image(*rotated,
              [&](const PainterlyPathResult &result, int) { a.push_back(result.radiance); });
  size_t i = 0;
  bool identical = true;
  int lit = 0;
  trace_image(*smallpaint, [&](const PainterlyPathResult &result, int) {
    identical = identical && i < a.size() && result.radiance.x == a[i].x &&
                result.radiance.y == a[i].y && result.radiance.z == a[i].z;
    lit += result.radiance.x > 0.0 ? 1 : 0;
    i++;
  });
  CHECK(identical);
  CHECK(lit > 0);
}

TEST_CASE("shaped closures, bounce = smallpaint: bit-identical to the stored table of main")
{
  // The hash was computed at the base commit, before the shaped closures entered the set. Under
  // bounce = smallpaint the Oren-Nayar node takes the draws of main, so the hash must not change.
  unique_ptr<PainterlyScene> scene = make_unique<PainterlyScene>();
  build_path_scene(*scene, BOUNCE_SMALLPAINT, SPIRAL_FRAME_SMALLPAINT, 4);
  Hash hash;
  trace_image(*scene, [&](const PainterlyPathResult &result, int) {
    hash.value(result.radiance.x);
    hash.value(result.radiance.y);
    hash.value(result.radiance.z);
    hash.count(result.k_consumed);
  });
  CHECK(hash.h == SMALLPAINT_OREN_NAYAR);
}

CCL_NAMESPACE_END
