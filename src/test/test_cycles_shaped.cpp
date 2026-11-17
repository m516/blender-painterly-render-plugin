/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* The shaped closures in bounce = cycles (V1X-SHEENTOON; SPEC §4 "Shaped closures" and
 * "Cycles-sampled lobes", §6; painterly/kernel/closure/cycles_sampled.h and integrator/path.h,
 * LOBE_DIFFUSE).
 *
 * The seven closures are sheen (roughness 0.3 and 0.7), Ashikhmin velvet, diffuse toon, glossy
 * toon, translucent and Oren-Nayar, and rough translucent, which the vendored SVM writes only for
 * a Principled BSDF with Thin Wall and Subsurface Weight > 0 (bsdf_thin_subsurface_setup; this
 * test builds the closure by hand). Each is sampled by the vendored Cycles sampler of its closure
 * with the cycles-mode draw (SPEC §4), and its vertex colour is (sc->weight / p_k) · eval / pdf.
 * The checks:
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

/* One closure of a node material for the path tests (V1X-SHEENTOON: the node types are vendored,
 * so each shaped closure can be built from its node, as a scene builds it). enum_input is the
 * node's enum socket (distribution or component), or nullptr; roughness_input is the socket named
 * "Roughness", which only diffuse_bsdf and sheen_bsdf have, or nullptr. */
struct PathNode {
  const char *type;
  const char *enum_input;
  const char *enum_value;
  const char *roughness_input;
  float roughness;
};

/* The seven closures of the path tests: the node, and whether its lobe is LOBE_DIFFUSE (one K
 * draw) or LOBE_MIRROR (no draw: velvet and glossy toon). */
struct PathCase {
  const char *name;
  PathNode node;
  bool diffuse_kind;
};
constexpr PathNode OREN_NAYAR_NODE{"diffuse_bsdf", nullptr, nullptr, "Roughness", 0.5f};
constexpr PathCase PATH_CASES[] = {
    {"oren_nayar", OREN_NAYAR_NODE, true},
    {"sheen.r0.3", {"sheen_bsdf", "distribution", "microfiber", "Roughness", 0.3f}, true},
    {"sheen.r0.7", {"sheen_bsdf", "distribution", "microfiber", "Roughness", 0.7f}, true},
    {"velvet", {"sheen_bsdf", "distribution", "ashikhmin", "Roughness", 0.5f}, false},
    {"diffuse_toon", {"toon_bsdf", "component", "diffuse", nullptr, 0.0f}, true},
    {"glossy_toon", {"toon_bsdf", "component", "glossy", nullptr, 0.0f}, false},
    {"translucent", {"translucent_bsdf", nullptr, nullptr, nullptr, 0.0f}, true},
};

/* The path scene of the path tests: a node material of one closure on a ghost sphere in front of
 * an emitter plane, and a black background. A node material needs its Cycles node type, which
 * painterly_cycles_shader_node_types() builds from the vendored NODE_DEFINE fragments. */
void build_path_scene(PainterlyScene &scene,
                      const int bounce,
                      const int spiral_frame,
                      const int max_depth,
                      const PathNode &node = OREN_NAYAR_NODE)
{
  painterly_cycles_shader_node_types();
  std::unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  const NodeType *type = NodeType::find(ustring(node.type));
  REQUIRE(type != nullptr);
  ShaderNode *shader_node = graph->create_node(type);
  if (node.enum_input != nullptr) {
    const SocketType *socket = shader_node->type->find_input(ustring(node.enum_input));
    REQUIRE(socket != nullptr);
    shader_node->set(*socket, ustring(node.enum_value));
  }
  if (node.roughness_input != nullptr) {
    shader_node->input(node.roughness_input)->set(node.roughness);
  }
  shader_node->input("Color")->set(make_float3(0.5f, 0.25f, 1.0f));
  graph->connect(shader_node->output("BSDF"), graph->output()->input("Surface"));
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
 * does). Calls visit(result, diffuse, tint) after each pixel, where diffuse counts the
 * VERTEX_DIFFUSE vertices and tint the VERTEX_TINT ones (the mirror-kind vertex of a
 * cycles-sampled glossy or velvet lobe). */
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
        int tint = 0;
        for (const PainterlyPathVertex &v : scratch) {
          diffuse += v.kind == VERTEX_DIFFUSE ? 1 : 0;
          tint += v.kind == VERTEX_TINT ? 1 : 0;
        }
        visit(result, diffuse, tint);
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
  // Outside the set: plain Lambert (SPEC §4) and the transparent closure. The glass closures are
  // in the set from V1X-TRANSMISSION (test_cycles_glass.cpp).
  CHECK(!painterly_cycles_sampled(CLOSURE_BSDF_DIFFUSE_ID));
  CHECK(!painterly_cycles_sampled(CLOSURE_BSDF_TRANSPARENT_ID));
  CHECK(painterly_cycles_sampled(CLOSURE_BSDF_MICROFACET_GGX_GLASS_ID));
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

TEST_CASE(
    "shaped closures, K: one draw for each diffuse-kind lobe, none for velvet and glossy toon")
{
  // Each sphere hit of a LOBE_DIFFUSE closure draws once, and K advances as the draws recorded.
  // The LOBE_MIRROR closures (velvet, glossy toon) advance K by nothing: a draw in velvet would
  // make k_consumed exceed the diffuse vertices, and the mutant that advances K for velvet fails
  // here.
  for (const PathCase &c : PATH_CASES) {
    unique_ptr<PainterlyScene> scene = make_unique<PainterlyScene>();
    build_path_scene(*scene, BOUNCE_CYCLES, SPIRAL_FRAME_SMALLPAINT, 1, c.node);
    uint64_t draws = 0;
    uint64_t diffuse_vertices = 0;
    uint64_t tint_vertices = 0;
    trace_image(*scene, [&](const PainterlyPathResult &result, int diffuse, int tint) {
      draws += result.k_consumed;
      diffuse_vertices += uint64_t(diffuse);
      tint_vertices += uint64_t(tint);
      CHECK(result.k_consumed == uint64_t(diffuse));
    });
    CHECK(draws == diffuse_vertices);
    if (c.diffuse_kind) {
      CHECK(diffuse_vertices > 0);
      CHECK(tint_vertices == 0);
    }
    else {
      CHECK(draws == 0);
      CHECK(diffuse_vertices == 0);
      CHECK(tint_vertices > 0);
    }
  }
}

TEST_CASE("shaped closures, k_consumed: equal in both bounce modes when each path has one bounce")
{
  // With max_depth 1 every path has one non-transparent bounce in both modes (the second hit is
  // the last bounce and draws nothing), so the draws of each pixel are the same in both modes.
  for (const PathCase &c : PATH_CASES) {
    unique_ptr<PainterlyScene> cycles = make_unique<PainterlyScene>();
    build_path_scene(*cycles, BOUNCE_CYCLES, SPIRAL_FRAME_SMALLPAINT, 1, c.node);
    std::vector<uint64_t> cycles_draws;
    trace_image(*cycles, [&](const PainterlyPathResult &result, int, int) {
      cycles_draws.push_back(result.k_consumed);
    });

    unique_ptr<PainterlyScene> smallpaint = make_unique<PainterlyScene>();
    build_path_scene(*smallpaint, BOUNCE_SMALLPAINT, SPIRAL_FRAME_SMALLPAINT, 1, c.node);
    size_t i = 0;
    bool equal = true;
    trace_image(*smallpaint, [&](const PainterlyPathResult &result, int, int) {
      equal = equal && i < cycles_draws.size() && result.k_consumed == cycles_draws[i];
      i++;
    });
    CHECK(equal);
    CHECK(i == cycles_draws.size());
  }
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
              [&](const PainterlyPathResult &result, int, int) { a.push_back(result.radiance); });
  size_t i = 0;
  bool identical = true;
  int lit = 0;
  trace_image(*smallpaint, [&](const PainterlyPathResult &result, int, int) {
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
  trace_image(*scene, [&](const PainterlyPathResult &result, int, int) {
    hash.value(result.radiance.x);
    hash.value(result.radiance.y);
    hash.value(result.radiance.z);
    hash.count(result.k_consumed);
  });
  CHECK(hash.h == SMALLPAINT_OREN_NAYAR);
}

/* Analytic hits (SPEC Decision 6) carry sd->object = OBJECT_NONE. The vendored shadow terminator
 * reads kernel_data_fetch(objects, sd->object) in bsdf_sample() and bsdf_eval() (bsdf.h:317 and
 * :651), and OBJECT_NONE is -1 as an index. Painterly's cycles-sampled bounce calls the vendored
 * samplers directly and never those two functions, so it reads no object at all. This test pins
 * that: the bounce is bit-identical for sd->object = OBJECT_NONE and for object 0, with a sentinel
 * entry before the objects array (index -1) and object 0 carrying shadow offsets 3 and 2. A read
 * of either entry by the bounce would scale eval by a different factor and change the samples. */
TEST_CASE("analytic hits: the cycles-sampled bounce never reads the object (OBJECT_NONE)")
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

  KernelObject storage[2] = {};
  KernelObject *objects = storage + 1;
  storage[0].shadow_terminator_shading_offset = 3.0f;
  objects[0].shadow_terminator_shading_offset = 2.0f;

  for (const ShapedCase &c : CASES) {
    int successes = 0;
    for (const bool back_face : {false, true}) {
      Evaluation e;
      evaluate(*scene, back_face, c, e);
      e.globals->objects.data = objects;
      e.globals->objects.width = 1;
      const ccl_private ShaderClosure *sc = &e.sd.closure[0];
      /* One draw of the bounce for the hit's object `object`: returns ok, and the direction and
       * colour through the out-parameters. */
      auto run = [&](const int object,
                     const uint64_t base,
                     const int pass,
                     const int depth,
                     double3 *dir,
                     double3 *color) {
        e.sd.object = object;
        PainterlyRay ray;
        ray.o = make_double3(0.0);
        ray.d = make_double3(0.0);
        *color = make_double3(0.0);
        const bool ok = painterly_cycles_sampled_bounce(
            e.globals.get(), p, &e.sd, sc, 0.5, base, pass, depth, &ray, color);
        *dir = ray.d;
        return ok;
      };
      for (int row = 0; row < 4; row++) {
        for (int pass = 0; pass < 2; pass++) {
          for (int depth = 0; depth < 2; depth++) {
            const uint64_t base = painterly_bounce_base(p, 0, 0, row, row + 1, pass);
            double3 dir_none = make_double3(0.0), dir_zero = make_double3(0.0);
            double3 color_none = make_double3(0.0), color_zero = make_double3(0.0);
            const bool ok_none = run(OBJECT_NONE, base, pass, depth, &dir_none, &color_none);
            const bool ok_zero = run(0, base, pass, depth, &dir_zero, &color_zero);
            CHECK(ok_none == ok_zero);
            if (ok_none && ok_zero) {
              successes++;
              CHECK(dir_none.x == dir_zero.x);
              CHECK(dir_none.y == dir_zero.y);
              CHECK(dir_none.z == dir_zero.z);
              CHECK(color_none.x == color_zero.x);
              CHECK(color_none.y == color_zero.y);
              CHECK(color_none.z == color_zero.z);
            }
          }
        }
      }
    }
    // Non-vacuous: each closure is sampled on some draws.
    CHECK(successes > 0);
  }
}

CCL_NAMESPACE_END
