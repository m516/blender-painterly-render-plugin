/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* V1X-LIGHTPATHS: Filter Glossy and the Caustics toggles in bounce = cycles (SPEC §6, "Filter
 * Glossy and Caustics"). The blur of the closures (painterly/kernel/closure/filter_glossy.h), the
 * pdf of the bounce that min_ray_pdf takes, the widening scale and the kernel form that the shader
 * manager writes. Each expected value is computed by the same float operations as Cycles' code, or
 * by a Cycles function that the test calls (kernel/integrator/surface_shader.h:185-213,
 * kernel/closure/bsdf.h:666-697, _surface_shader_bsdf_eval_mis). */

#include "cycles_svm_test_support.h"

#include "painterly/kernel/camera/camera.h"
#include "painterly/kernel/closure/cycles_sampled.h"
#include "painterly/kernel/closure/filter_glossy.h"
#include "painterly/kernel/integrator/path.h"
#include "painterly/kernel/integrator/path_state.h"
#include "painterly/kernel/svm/hit_material.h"
#include "painterly/scene/device_scene.h"
#include "painterly/scene/scene.h"
#include "painterly/scene/svm/shader_manager.h"
#include "painterly/util/math_double3.h"

#include "cycles/shader_node_registry.h"
#include "scene/scene.h"
#include "util/progress.h"

#include <doctest/doctest.h>

#include <algorithm>
#include <cmath>
#include <cstring>
#include <limits>
#include <memory>
#include <vector>

CCL_NAMESPACE_BEGIN

namespace {

const float kFloatMax = std::numeric_limits<float>::max();

/* A ShaderData with no closures, a flat hit with the view along -z (sd->wi) and the normal +z. */
ShaderData flat_hit()
{
  ShaderData sd = {};
  sd.N = make_float3(0.0f, 0.0f, 1.0f);
  sd.Ng = make_float3(0.0f, 0.0f, 1.0f);
  sd.wi = make_float3(0.0f, 0.0f, 1.0f);
  sd.num_closure = 0;
  sd.num_closure_left = MAX_CLOSURE;
  sd.flag = SD_BSDF;
  return sd;
}

/* A microfacet closure of `type` with alpha (ax, ay), added to sd; its weight is one. */
ccl_private MicrofacetBsdf *add_microfacet(ShaderData &sd,
                                           const ClosureType type,
                                           const float ax,
                                           const float ay)
{
  ccl_private MicrofacetBsdf *bsdf = (ccl_private MicrofacetBsdf *)bsdf_alloc(
      &sd, sizeof(MicrofacetBsdf), one_spectrum());
  REQUIRE(bsdf != nullptr);
  bsdf->type = type;
  bsdf->N = make_float3(0.0f, 0.0f, 1.0f);
  bsdf->alpha_x = ax;
  bsdf->alpha_y = ay;
  bsdf->fresnel_type = MicrofacetFresnel::NONE;
  bsdf->fresnel = nullptr;
  bsdf->ior = 1.45f;
  return bsdf;
}

/* A diffuse closure of weight one. */
ccl_private ShaderClosure *add_diffuse(ShaderData &sd)
{
  ccl_private ShaderClosure *sc = bsdf_alloc(&sd, sizeof(ShaderClosure), one_spectrum());
  REQUIRE(sc != nullptr);
  sc->type = CLOSURE_BSDF_DIFFUSE_ID;
  sc->N = make_float3(0.0f, 0.0f, 1.0f);
  return sc;
}

/* The roughness a blur gives for a pdf the path took: Cycles' sqrtf(1 - blur_pdf) * 0.5f, with
 * blur_pdf = filter * min_pdf in float. */
float blur_roughness(const float filter, const float min_pdf)
{
  const float blur_pdf = filter * min_pdf;
  return sqrtf(1.0f - blur_pdf) * 0.5f;
}

}  // namespace

TEST_CASE("light paths: the camera ray (FLT_MAX) and Filter Glossy off are never blurred")
{
  // Filter Glossy on, the camera ray's min_ray_pdf FLT_MAX: blur_pdf is FLT_MAX, no blur.
  ShaderData sd = flat_hit();
  ccl_private MicrofacetBsdf *ggx = add_microfacet(sd, CLOSURE_BSDF_MICROFACET_GGX_ID, 0.1f, 0.1f);
  ccl_private MicrofacetBsdf *mirror = add_microfacet(
      sd, CLOSURE_BSDF_MICROFACET_GGX_ID, 0.0f, 0.0f);
  painterly_filter_glossy(&sd, 1.0f, kFloatMax);
  CHECK(ggx->alpha_x == 0.1f);
  CHECK(ggx->alpha_y == 0.1f);
  CHECK(mirror->alpha_x == 0.0f);

  // Filter Glossy off (blur_glossy 0, kernel form FLT_MAX): unchanged at any pdf.
  painterly_filter_glossy(&sd, kFloatMax, 0.3f);
  CHECK(ggx->alpha_x == 0.1f);
  CHECK(mirror->alpha_x == 0.0f);

  // blur_pdf >= 1 (1.5 at blur_glossy 1): unchanged.
  painterly_filter_glossy(&sd, 1.0f, 1.5f);
  CHECK(ggx->alpha_x == 0.1f);
  CHECK(mirror->alpha_x == 0.0f);
}

TEST_CASE("light paths: a smooth microfacet gets Cycles' blur roughness on both axes")
{
  // Filter Glossy 1 (blur_glossy 1.0), min_ray_pdf 0.3: roughness sqrt(0.7) / 2, exactly as
  // surface_shader.h:197-199 computes it. A mirror (alpha 0) takes it whole; a rough GGX takes the
  // maximum of its own alpha and it.
  ShaderData sd = flat_hit();
  ccl_private MicrofacetBsdf *mirror = add_microfacet(
      sd, CLOSURE_BSDF_MICROFACET_GGX_ID, 0.0f, 0.0f);
  ccl_private MicrofacetBsdf *rough = add_microfacet(
      sd, CLOSURE_BSDF_MICROFACET_GGX_ID, 0.6f, 0.2f);
  const float r = blur_roughness(1.0f, 0.3f);
  CHECK(r == sqrtf(1.0f - 0.3f) * 0.5f);
  painterly_filter_glossy(&sd, 1.0f, 0.3f);
  CHECK(mirror->alpha_x == r);
  CHECK(mirror->alpha_y == r);
  CHECK(rough->alpha_x == std::fmax(0.6f, r));
  CHECK(rough->alpha_y == std::fmax(0.2f, r));
}

TEST_CASE("light paths: blur_glossy 0.5 is the kernel form 2, and blur_pdf is 0.6")
{
  // blur_glossy 0.5 stores 1 / 0.5 = 2 (scene/integrator.cpp:269), so blur_pdf = 2 * 0.3 = 0.6.
  ShaderData sd = flat_hit();
  ccl_private MicrofacetBsdf *mirror = add_microfacet(
      sd, CLOSURE_BSDF_MICROFACET_GGX_ID, 0.0f, 0.0f);
  const float filter = 1.0f / 0.5f;
  CHECK(filter == 2.0f);
  painterly_filter_glossy(&sd, filter, 0.3f);
  CHECK(mirror->alpha_x == sqrtf(1.0f - 0.6f) * 0.5f);
}

TEST_CASE("light paths: every microfacet family and Ashikhmin-Shirley is blurred, diffuse is not")
{
  ShaderData sd = flat_hit();
  ccl_private MicrofacetBsdf *beckmann = add_microfacet(
      sd, CLOSURE_BSDF_MICROFACET_BECKMANN_ID, 0.0f, 0.0f);
  ccl_private MicrofacetBsdf *glass = add_microfacet(
      sd, CLOSURE_BSDF_MICROFACET_GGX_GLASS_ID, 0.0f, 0.0f);
  ccl_private MicrofacetBsdf *refraction = add_microfacet(
      sd, CLOSURE_BSDF_MICROFACET_GGX_REFRACTION_ID, 0.0f, 0.0f);
  ccl_private MicrofacetBsdf *beckmann_glass = add_microfacet(
      sd, CLOSURE_BSDF_MICROFACET_BECKMANN_GLASS_ID, 0.0f, 0.0f);
  ccl_private MicrofacetBsdf *shirley = add_microfacet(
      sd, CLOSURE_BSDF_ASHIKHMIN_SHIRLEY_ID, 0.0f, 0.0f);
  ccl_private ShaderClosure *diffuse = add_diffuse(sd);
  painterly_filter_glossy(&sd, 1.0f, 0.3f);
  const float r = blur_roughness(1.0f, 0.3f);
  CHECK(beckmann->alpha_x == r);
  CHECK(glass->alpha_x == r);
  CHECK(glass->alpha_y == r);
  CHECK(refraction->alpha_x == r);
  CHECK(beckmann_glass->alpha_y == r);
  CHECK(shirley->alpha_x == r);
  CHECK(diffuse->type == CLOSURE_BSDF_DIFFUSE_ID);
}

TEST_CASE(
    "light paths: the bounce pdf of a diffuse and a glossy closure is the sample-weighted mixture")
{
  KernelGlobalsCPU globals = painterly_svm_test_globals();
  ShaderData sd = flat_hit();
  ccl_private ShaderClosure *diffuse = add_diffuse(sd);
  ccl_private MicrofacetBsdf *ggx = add_microfacet(sd, CLOSURE_BSDF_MICROFACET_GGX_ID, 0.4f, 0.4f);
  // The chosen closure is the diffuse one, whose pdf at wo is cos / pi; the other closure is
  // evaluated by Cycles' bsdf_eval at the same wo.
  const float3 wo = normalize(make_float3(0.3f, 0.2f, 0.9f));
  // The pdfs come from Cycles' own per-closure evals (the switch of painterly_closure_pdf), which
  // are the eval calls bsdf_eval makes (kernel/closure/bsdf.h:571, :603).
  float diffuse_pdf = 0.0f;
  bsdf_diffuse_eval(diffuse, sd.wi, wo, &diffuse_pdf);
  REQUIRE(diffuse_pdf > 0.0f);
  float ggx_pdf = 0.0f;
  bsdf_microfacet_ggx_eval(&globals, (const ccl_private ShaderClosure *)ggx, sd.wi, wo, &ggx_pdf);

  // _surface_shader_bsdf_eval_mis with the sampled closure first: (p_s * w_s + p_o * w_o) / (w_s +
  // w_o).
  const float w_s = diffuse->sample_weight;
  const float w_o = ggx->sample_weight;
  const float expected = (diffuse_pdf * w_s + ggx_pdf * w_o) / (w_s + w_o);
  const float got = painterly_bounce_pdf(&globals, &sd, 0, diffuse_pdf, wo);
  CHECK(got == expected);
  // A single closure is its own pdf, with no mixture.
  ShaderData one = flat_hit();
  add_diffuse(one);
  CHECK(painterly_bounce_pdf(&globals, &one, 0, 0.123f, wo) == 0.123f);
}

TEST_CASE("light paths: a constant material's diffuse bounce has Cycles' Lambert pdf cos / pi")
{
  const double3 N = make_double3(0.0, 0.0, 1.0);
  // cos = 0.5 exactly, and a unit direction.
  const double3 wo = make_double3(std::sqrt(0.75), 0.0, 0.5);
  CHECK(painterly_diffuse_pdf(N, wo) == float(0.5 * PAINTERLY_INV_PI));
  // Below the surface: zero.
  CHECK(painterly_diffuse_pdf(N, make_double3(0.0, 0.0, -1.0)) == 0.0f);
}

TEST_CASE("light paths: the widening scale is min(1, Filter Glossy) (scene/integrator.cpp:270)")
{
  // The manager writes it with the kernel form; the value 1 is the default and the smallpaint one.
  CHECK(painterly_widen_dD(0.125f, 0.25f, 1.0f) == 0.5f);
  CHECK(painterly_widen_dD(0.125f, 0.25f, 0.5f) == 0.25f);
  CHECK(painterly_widen_dD(0.125f, 0.25f, 0.0f) == 0.125f);
  CHECK(painterly_widen_dD(0.125f, 0.25f) == painterly_widen_dD(0.125f, 0.25f, 1.0f));
}

TEST_CASE("light paths: the path state starts with min_ray_pdf FLT_MAX")
{
  const PainterlyPathState camera = painterly_path_state_camera();
  CHECK(camera.min_ray_pdf == kFloatMax);
}

TEST_CASE("light paths: the shader manager writes Cycles' kernel form and the caustics toggles")
{
  painterly_cycles_shader_node_types();
  std::unique_ptr<Scene> scene_owner = std::make_unique<Scene>();
  Scene &scene = *scene_owner;
  scene.shader_manager = std::make_unique<PainterlyShaderManager>();
  PainterlyShaderManager &manager = static_cast<PainterlyShaderManager &>(*scene.shader_manager);
  Progress progress;
  DeviceScene dscene;

  // The defaults: Filter Glossy 1 and both caustics on (Cycles' scene defaults).
  manager.device_update(&dscene, &scene, progress);
  CHECK(dscene.data.integrator.filter_glossy == 1.0f);
  CHECK(dscene.data.integrator.differential_widen_scale == 1.0f);
  CHECK(dscene.data.integrator.caustics_reflective == 1);
  CHECK(dscene.data.integrator.caustics_refractive == 1);

  // blur_glossy 0: the blur is off (FLT_MAX), and the widening scale is min(1, 0) = 0.
  manager.set_light_path(0.0f, true, true);
  manager.device_update(&dscene, &scene, progress);
  CHECK(dscene.data.integrator.filter_glossy == kFloatMax);
  CHECK(dscene.data.integrator.differential_widen_scale == 0.0f);

  // blur_glossy 0.5: the kernel form 2, and the widening scale 0.5.
  manager.set_light_path(0.5f, true, true);
  manager.device_update(&dscene, &scene, progress);
  CHECK(dscene.data.integrator.filter_glossy == 2.0f);
  CHECK(dscene.data.integrator.differential_widen_scale == 0.5f);

  // blur_glossy 2: the kernel form 0.5, and the widening scale stays at 1.
  manager.set_light_path(2.0f, false, true);
  manager.device_update(&dscene, &scene, progress);
  CHECK(dscene.data.integrator.filter_glossy == 0.5f);
  CHECK(dscene.data.integrator.differential_widen_scale == 1.0f);
  CHECK(dscene.data.integrator.caustics_reflective == 0);
  CHECK(dscene.data.integrator.caustics_refractive == 1);

  // A scene without shaders (constant materials) gets the same values.
  manager.set_light_path(1.0f, true, true);
  manager.device_update(&dscene, &scene, progress);
  CHECK(dscene.data.integrator.filter_glossy == 1.0f);
  CHECK(dscene.data.integrator.caustics_reflective == 1);
}

/* ---- Path-level tests (V1X-LIGHTPATHS, card step 4). ----
 * Each scene below is a PainterlyScene in bounce = cycles with Cycles' defaults (Filter Glossy 1,
 * both caustics on) unless a test says otherwise. A path is traced through painterly_trace_pixel,
 * and its end state comes back in a PainterlyPathProbe. The camera is at the origin looking down
 * -Z, and the centre pixel's ray is the one traced. A plane n.p + d = 0 with n = +Z is at z = -d.
 */

namespace {

constexpr int PATH_WIDTH = 48;
constexpr int PATH_HEIGHT = 48;
constexpr int PATH_ROW = 24;
constexpr int PATH_COL = 24;

KernelPainterlyLobe path_lobe(const int kind, const double3 weight, const double ior = 0.0)
{
  KernelPainterlyLobe l{};
  l.kind = kind;
  l.weight = weight;
  l.ior = ior;
  return l;
}

/* A node shader of one BSDF: the Glossy (GGX) or the Glass or Refraction BSDF of the given
 * roughness, white colour. Returns the shader index. */
int add_node_shader(PainterlyScene &scene,
                    const char *node_type,
                    const float roughness,
                    const float ior = 1.45f)
{
  painterly_cycles_shader_node_types();
  std::unique_ptr<ShaderGraph> graph = std::make_unique<ShaderGraph>();
  const NodeType *type = NodeType::find(ustring(node_type));
  REQUIRE(type != nullptr);
  ShaderNode *node = graph->create_node(type);
  const SocketType *distribution = type->find_input(ustring("distribution"));
  REQUIRE(distribution != nullptr);
  node->set(*distribution, ustring("ggx"));
  node->input("Color")->set(make_float3(1.0f, 1.0f, 1.0f));
  node->input("Roughness")->set(roughness);
  if (std::strcmp(node_type, "glossy_bsdf") != 0) {
    node->input("IOR")->set(ior);
  }
  graph->connect(node->output("BSDF"), graph->output()->input("Surface"));
  return scene.add_shader(std::move(graph));
}

/* The integrator of the path tests: bounce = cycles, Cycles' defaults for the Light Paths
 * settings, and an emitter that absorbs the path. */
void set_path_integrator(PainterlyScene &scene, const int max_depth)
{
  scene.set_camera_smallpaint(PATH_WIDTH, PATH_HEIGHT);
  scene.set_background(make_double3(0.0));
  scene.integrator.set_bounce(BOUNCE_CYCLES);
  scene.integrator.set_spiral_frame(SPIRAL_FRAME_SMALLPAINT);
  scene.integrator.set_max_depth(max_depth);
  scene.integrator.set_transparent_max_depth(8);
  scene.integrator.set_diffuse_gain(1.0f);
  scene.integrator.set_emission_gain(1.0f);
  scene.integrator.set_ray_epsilon(1e-4f);
  scene.integrator.set_continue_after_emitter(false);
}

/* The probe of the centre pixel's path, traced with a fresh K. ds must outlive the call. */
PainterlyPathProbe trace_centre(PainterlyDeviceScene &ds)
{
  const PainterlyGlobalsCPU kg = ds.globals();
  std::vector<PainterlyPathVertex> scratch(painterly_scratch_vertices(kg.data->integrator) + 1);
  uint64_t K = 0;
  PainterlyPathProbe probe{-1.0f, -1.0f};
  painterly_trace_pixel(&kg, PATH_ROW, PATH_COL, 0, &K, scratch.data(), &probe);
  return probe;
}

}  // namespace

TEST_CASE("light paths: a path of transparent bounces only keeps min_ray_pdf at FLT_MAX (M5)")
{
  // Two transparent planes, then an emitter that absorbs the path. A transparent bounce changes no
  // pdf (shade_surface.h:609-613 is skipped for it), so the value is still the camera's FLT_MAX.
  PainterlyScene scene;
  set_path_integrator(scene, 8);
  const int sheet = scene.add_material({path_lobe(LOBE_TRANSPARENT, make_double3(0.8))},
                                       make_double3(0.0));
  const int wall = scene.add_material({path_lobe(LOBE_DIFFUSE, make_double3(0.0))},
                                      make_double3(1.0));
  scene.add_plane(make_double3(0.0, 0.0, 1.0), 2.0, sheet, -1);
  scene.add_plane(make_double3(0.0, 0.0, 1.0), 3.0, sheet, -1);
  scene.add_plane(make_double3(0.0, 0.0, 1.0), 4.0, wall, -1);
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  CHECK(trace_centre(ds).min_ray_pdf == kFloatMax);
}

TEST_CASE("light paths: a singular bounce sets min_ray_pdf to Cycles' 1e6, and it is not lowered")
{
  // A constant mirror: its pdf is the singular 1e6 (bsdf_microfacet.h:879-882), below FLT_MAX, so
  // it becomes the minimum. The reflected ray then leaves the scene (a miss).
  PainterlyScene scene;
  set_path_integrator(scene, 8);
  const int mirror = scene.add_material({path_lobe(LOBE_MIRROR, make_double3(1.0))},
                                        make_double3(0.0));
  scene.add_plane(make_double3(0.0, 0.0, 1.0), 2.0, mirror, -1);
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  CHECK(trace_centre(ds).min_ray_pdf == PAINTERLY_SINGULAR_PDF);
}

TEST_CASE("light paths: min_ray_pdf is the minimum of the bounces, not the last one (M6)")
{
  // A diffuse plane, then a mirror sphere of radius 100 around the camera. The diffuse bounce has
  // pdf cos / pi <= 1 / pi, the singular mirror bounce 1e6. The minimum is the diffuse one.
  PainterlyScene scene;
  set_path_integrator(scene, 2);
  const int diffuse = scene.add_material({path_lobe(LOBE_DIFFUSE, make_double3(1.0))},
                                         make_double3(0.0));
  const int mirror = scene.add_material({path_lobe(LOBE_MIRROR, make_double3(1.0))},
                                        make_double3(0.0));
  scene.add_plane(make_double3(0.0, 0.0, 1.0), 2.0, diffuse, -1);
  scene.add_sphere(make_double3(0.0), 100.0, mirror, SPHERE_EXACT, -1, nullptr);
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const float min_pdf = trace_centre(ds).min_ray_pdf;
  CHECK(min_pdf > 0.0f);
  CHECK(min_pdf <= float(PAINTERLY_INV_PI));
  CHECK(min_pdf < PAINTERLY_SINGULAR_PDF);
}

TEST_CASE(
    "light paths: the blur reaches the collector, so a smooth glossy closure is rough there (M7)")
{
  // A node glossy mirror (GGX, roughness 0) hit with min_ray_pdf 0.3: painterly_hit_material blurs
  // its closures before it collects them (kernel/integrator/surface_shader.h:185-213), so the
  // collected roughness squared is the blurred one, r * r with r = sqrt(1 - 0.3) / 2. The camera
  // state (min_ray_pdf FLT_MAX) collects the smooth value 0.
  PainterlyScene scene;
  set_path_integrator(scene, 8);
  scene.integrator.set_filter_glossy(1.0f);
  const int glossy = scene.add_node_material(add_node_shader(scene, "glossy_bsdf", 0.0f));
  scene.add_plane(make_double3(0.0, 0.0, 1.0), 2.0, glossy, -1);
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const PainterlyGlobalsCPU kg = ds.globals();
  const PainterlyRay ray{make_double3(0.0), make_double3(0.0, 0.0, -1.0)};
  PainterlyIntersection isect;
  REQUIRE(painterly_scene_intersect(&kg, ray, &isect));

  const PainterlyPathState camera = painterly_path_state_camera();
  ShaderData sd;
  PainterlySvmMaterial svm{};
  painterly_hit_material(&kg, ray, isect, kg.materials[glossy], &sd, &svm, &camera);
  REQUIRE(svm.num_lobes == 1);
  CHECK(svm.roughness_squared[0] == 0.0);

  PainterlyPathState later = painterly_path_state_camera();
  later.min_ray_pdf = 0.3f;
  painterly_hit_material(&kg, ray, isect, kg.materials[glossy], &sd, &svm, &later);
  REQUIRE(svm.num_lobes == 1);
  const float r = sqrtf(1.0f - 0.3f) * 0.5f;
  CHECK(svm.roughness_squared[0] == double(r * r));
  CHECK(svm.roughness_squared[0] > 0.0);
}

TEST_CASE(
    "light paths: a diffuse then a glossy bounce widens dD by the blur, and Filter Glossy 0 does "
    "not")
{
  // The diffuse bounce's pdf is <= 1 / pi, so the mirror sphere (the second hit) is blurred to a
  // roughness of at least sqrt(1 - 1 / pi) / 2 and widens the ray's dD to at least that. With
  // Filter Glossy 0 (the sentinel) it is not blurred, and dD stays at the camera's.
  auto trace_with = [](const float filter_glossy) {
    PainterlyScene scene;
    set_path_integrator(scene, 2);
    scene.integrator.set_filter_glossy(filter_glossy);
    const int diffuse = scene.add_material({path_lobe(LOBE_DIFFUSE, make_double3(1.0))},
                                           make_double3(0.0));
    const int glossy = scene.add_node_material(add_node_shader(scene, "glossy_bsdf", 0.0f));
    scene.add_plane(make_double3(0.0, 0.0, 1.0), 2.0, diffuse, -1);
    scene.add_sphere(make_double3(0.0), 100.0, glossy, SPHERE_EXACT, -1, nullptr);
    PainterlyDeviceScene ds;
    scene.device_update(ds);
    return trace_centre(ds);
  };
  const PainterlyPathProbe on = trace_with(1.0f);
  const PainterlyPathProbe off = trace_with(0.0f);
  const float blur_floor = 0.5f * sqrtf(1.0f - float(PAINTERLY_INV_PI));
  CHECK(on.dD >= blur_floor);
  CHECK(off.dD < blur_floor);
  CHECK(off.dD < on.dD);
}

TEST_CASE(
    "light paths: a cycles-sampled rough glass widens dD after the bounce, a smooth one does not")
{
  // The glass sphere seen at the centre pixel: the first hit is the glass front, a Cycles-sampled
  // GGX glass (path.h, LOBE_GLASS). Its dD is widened by the closure's roughness squared
  // (kernel/integrator/shade_surface.h:585-591), as after every sampled bounce. The second hit is
  // the last bounce (max_depth 1), which changes no dD. A smooth glass has roughness squared 0.
  // Each device scene is kept alive until its globals have been read.
  PainterlyScene smooth_scene;
  set_path_integrator(smooth_scene, 1);
  const int smooth_glass = smooth_scene.add_node_material(
      add_node_shader(smooth_scene, "glass_bsdf", 0.0f));
  smooth_scene.add_sphere(
      make_double3(0.0, 0.0, -3.0), 1.0, smooth_glass, SPHERE_EXACT, -1, nullptr);
  PainterlyDeviceScene smooth_ds;
  smooth_scene.device_update(smooth_ds);
  const PainterlyPathProbe smooth = trace_centre(smooth_ds);

  PainterlyScene rough_scene;
  set_path_integrator(rough_scene, 1);
  const int rough_glass = rough_scene.add_node_material(
      add_node_shader(rough_scene, "glass_bsdf", 0.7f));
  rough_scene.add_sphere(
      make_double3(0.0, 0.0, -3.0), 1.0, rough_glass, SPHERE_EXACT, -1, nullptr);
  PainterlyDeviceScene rough_ds;
  rough_scene.device_update(rough_ds);
  const PainterlyPathProbe rough = trace_centre(rough_ds);

  // The roughness squared that the front hit collects (collect.h), as the path reads it.
  const PainterlyGlobalsCPU kg = rough_ds.globals();
  const PainterlyPathState camera = painterly_path_state_camera();
  const PainterlyRay ray{make_double3(0.0), make_double3(0.0, 0.0, -1.0)};
  PainterlyIntersection isect;
  REQUIRE(painterly_scene_intersect(&kg, ray, &isect));
  ShaderData sd;
  PainterlySvmMaterial svm{};
  painterly_hit_material(&kg, ray, isect, kg.materials[rough_glass], &sd, &svm, &camera);
  REQUIRE(svm.num_lobes == 1);
  const float widen = std::sqrt(float(svm.roughness_squared[0]));
  CHECK(widen > 0.0f);
  CHECK(rough.dD == std::max(smooth.dD, widen));
  CHECK(rough.dD > smooth.dD);
}

TEST_CASE(
    "light paths: the caustics toggles drop a closure only on a diffuse-visibility ray (SVM)")
{
  // A glossy and a refraction node material, both caustics off. The closure is dropped on a ray
  // that left a diffuse reflection (kernel/svm/closure.h:566-568, :742-744) and kept on a camera
  // ray. A dropped closure is never allocated, so the material is the no-lobe one.
  PainterlyScene scene;
  set_path_integrator(scene, 4);
  scene.integrator.set_caustics_reflective(false);
  scene.integrator.set_caustics_refractive(false);
  const int glossy = scene.add_node_material(add_node_shader(scene, "glossy_bsdf", 0.2f));
  const int refraction = scene.add_node_material(add_node_shader(scene, "refraction_bsdf", 0.2f));
  scene.add_plane(make_double3(0.0, 0.0, 1.0), 2.0, glossy, -1);
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const PainterlyGlobalsCPU kg = ds.globals();
  const PainterlyRay ray{make_double3(0.0), make_double3(0.0, 0.0, -1.0)};
  PainterlyIntersection isect;
  REQUIRE(painterly_scene_intersect(&kg, ray, &isect));

  auto evaluate = [&](const int material, const PathRayVisibility visibility) {
    PainterlyPathState state = painterly_path_state_camera();
    state.visibility = visibility;
    state.flag = 0;
    ShaderData sd;
    PainterlySvmMaterial svm{};
    painterly_hit_material(&kg, ray, isect, kg.materials[material], &sd, &svm, &state);
    return svm;
  };
  const PainterlySvmMaterial camera_glossy = evaluate(glossy, PATH_RAY_VISIBILITY_CAMERA);
  const PainterlySvmMaterial diffuse_glossy = evaluate(glossy, PATH_RAY_VISIBILITY_DIFFUSE);
  REQUIRE(camera_glossy.num_lobes == 1);
  CHECK(camera_glossy.lobes[0].kind == LOBE_MIRROR);
  REQUIRE(diffuse_glossy.num_lobes == 1);
  CHECK(diffuse_glossy.lobes[0].kind == LOBE_DIFFUSE);
  CHECK(diffuse_glossy.lobes[0].weight.x == 0.0);
  const PainterlySvmMaterial camera_refraction = evaluate(refraction, PATH_RAY_VISIBILITY_CAMERA);
  const PainterlySvmMaterial diffuse_refraction = evaluate(refraction,
                                                           PATH_RAY_VISIBILITY_DIFFUSE);
  REQUIRE(camera_refraction.num_lobes == 1);
  CHECK(camera_refraction.lobes[0].kind == LOBE_GLASS);
  REQUIRE(diffuse_refraction.num_lobes == 1);
  CHECK(diffuse_refraction.lobes[0].weight.x == 0.0);

  // With the reflective toggle on, the same diffuse-visibility ray keeps the glossy closure.
  scene.integrator.set_caustics_reflective(true);
  PainterlyDeviceScene on_ds;
  scene.device_update(on_ds);
  const PainterlyGlobalsCPU on_kg = on_ds.globals();
  PainterlyPathState state = painterly_path_state_camera();
  state.visibility = PATH_RAY_VISIBILITY_DIFFUSE;
  state.flag = 0;
  ShaderData sd;
  PainterlySvmMaterial svm{};
  painterly_hit_material(&on_kg, ray, isect, on_kg.materials[glossy], &sd, &svm, &state);
  REQUIRE(svm.num_lobes == 1);
  CHECK(svm.lobes[0].kind == LOBE_MIRROR);
}

TEST_CASE(
    "light paths: the pdf of every shaped closure is its own eval pdf (velvet, toon, sheen...)")
{
  // painterly_closure_pdf mirrors bsdf_eval's switch (kernel/closure/bsdf.h:555-650), so each
  // closure's pdf is the pdf of its own vendored eval. Each case is compared with that eval call
  // at one wo. bsdf_eval zeroes *pdf first, and some evals leave it unwritten on a branch, so the
  // reference is zeroed before every call.
  KernelGlobalsCPU globals = painterly_svm_test_globals();
  const float3 wo = normalize(make_float3(0.3f, 0.2f, 0.9f));
  const float3 wi = make_float3(0.0f, 0.0f, 1.0f);
  auto base = [](ShaderData &sd, const ClosureType type, const size_t bytes) {
    ccl_private ShaderClosure *sc = (ccl_private ShaderClosure *)bsdf_alloc(
        &sd, bytes, one_spectrum());
    REQUIRE(sc != nullptr);
    sc->type = type;
    sc->N = make_float3(0.0f, 0.0f, 1.0f);
    return sc;
  };

  {
    ShaderData sd = flat_hit();
    ccl_private ShaderClosure *sc = base(sd, CLOSURE_BSDF_ASHIKHMIN_VELVET_ID, sizeof(VelvetBsdf));
    ccl_private VelvetBsdf *v = (ccl_private VelvetBsdf *)sc;
    v->sigma = 0.5f;
    v->invsigma2 = 1.0f / (0.5f * 0.5f);
    float ref = 0.0f;
    bsdf_ashikhmin_velvet_eval(sc, wi, wo, &ref);
    REQUIRE(ref > 0.0f);
    CHECK(painterly_closure_pdf(&globals, &sd, sc, wo) == ref);
    CHECK(ref != float(dot(sc->N, wo)) * float(PAINTERLY_INV_PI));
  }
  {
    ShaderData sd = flat_hit();
    ccl_private ShaderClosure *sc = base(sd, CLOSURE_BSDF_DIFFUSE_TOON_ID, sizeof(ToonBsdf));
    ccl_private ToonBsdf *t = (ccl_private ToonBsdf *)sc;
    t->size = 0.8f;
    t->smooth = 0.1f;
    float ref = 0.0f;
    bsdf_diffuse_toon_eval(sc, wi, wo, &ref);
    REQUIRE(ref > 0.0f);
    CHECK(painterly_closure_pdf(&globals, &sd, sc, wo) == ref);
  }
  {
    ShaderData sd = flat_hit();
    ccl_private ShaderClosure *sc = base(sd, CLOSURE_BSDF_GLOSSY_TOON_ID, sizeof(ToonBsdf));
    ccl_private ToonBsdf *t = (ccl_private ToonBsdf *)sc;
    t->size = 0.8f;
    t->smooth = 0.1f;
    float ref = 0.0f;
    bsdf_glossy_toon_eval(sc, wi, wo, &ref);
    CHECK(painterly_closure_pdf(&globals, &sd, sc, wo) == ref);
  }
  {
    ShaderData sd = flat_hit();
    ccl_private ShaderClosure *sc = base(sd, CLOSURE_BSDF_SHEEN_ID, sizeof(SheenBsdf));
    ccl_private SheenBsdf *s = (ccl_private SheenBsdf *)sc;
    s->roughness = 0.5f;
    s->T = make_float3(1.0f, 0.0f, 0.0f);
    s->B = make_float3(0.0f, 1.0f, 0.0f);
    s->transformA = 1.0f;
    s->transformB = 0.0f;
    float ref = 0.0f;
    bsdf_sheen_eval(sc, wi, wo, &ref);
    CHECK(painterly_closure_pdf(&globals, &sd, sc, wo) == ref);
  }
  {
    ShaderData sd = flat_hit();
    ccl_private ShaderClosure *sc = base(sd, CLOSURE_BSDF_OREN_NAYAR_ID, sizeof(OrenNayarBsdf));
    ccl_private OrenNayarBsdf *o = (ccl_private OrenNayarBsdf *)sc;
    o->param.roughness = 0.5f;
    o->param.a = 0.5f;
    o->param.b = 0.2f;
    float ref = 0.0f;
    bsdf_oren_nayar_eval(sc, wi, wo, &ref);
    CHECK(ref > 0.0f);
    CHECK(painterly_closure_pdf(&globals, &sd, sc, wo) == ref);
  }
  {
    ShaderData sd = flat_hit();
    ccl_private ShaderClosure *sc = base(sd, CLOSURE_BSDF_TRANSLUCENT_ID, sizeof(ShaderClosure));
    float ref = 0.0f;
    bsdf_translucent_eval(sc, wi, wo, &ref);
    CHECK(painterly_closure_pdf(&globals, &sd, sc, wo) == ref);
  }
  {
    ShaderData sd = flat_hit();
    ccl_private ShaderClosure *sc = base(
        sd, CLOSURE_BSDF_ROUGH_TRANSLUCENT_ID, sizeof(OrenNayarBsdf));
    ccl_private OrenNayarBsdf *o = (ccl_private OrenNayarBsdf *)sc;
    o->param.roughness = 0.5f;
    o->param.a = 0.5f;
    o->param.b = 0.2f;
    float ref = 0.0f;
    bsdf_rough_translucent_eval(sc, wi, wo, &ref);
    CHECK(painterly_closure_pdf(&globals, &sd, sc, wo) == ref);
  }
  {
    ShaderData sd = flat_hit();
    ccl_private ShaderClosure *sc = base(sd, CLOSURE_BSDF_TRANSPARENT_ID, sizeof(ShaderClosure));
    float ref = 0.0f;
    bsdf_transparent_eval(sc, wi, wo, &ref);
    CHECK(painterly_closure_pdf(&globals, &sd, sc, wo) == ref);
  }
  {
    ShaderData sd = flat_hit();
    ccl_private ShaderClosure *sc = base(sd, CLOSURE_BSDF_RAY_PORTAL_ID, sizeof(RayPortalClosure));
    float ref = 0.0f;
    bsdf_ray_portal_eval(sc, wi, wo, &ref);
    CHECK(painterly_closure_pdf(&globals, &sd, sc, wo) == ref);
  }
  {
    // The microfacet family and Ashikhmin-Shirley, each against its own eval.
    ShaderData sd = flat_hit();
    ccl_private MicrofacetBsdf *ggx = add_microfacet(
        sd, CLOSURE_BSDF_MICROFACET_GGX_ID, 0.4f, 0.4f);
    ccl_private MicrofacetBsdf *beckmann = add_microfacet(
        sd, CLOSURE_BSDF_MICROFACET_BECKMANN_ID, 0.4f, 0.4f);
    ccl_private MicrofacetBsdf *glass = add_microfacet(
        sd, CLOSURE_BSDF_MICROFACET_GGX_GLASS_ID, 0.4f, 0.4f);
    ccl_private MicrofacetBsdf *refraction = add_microfacet(
        sd, CLOSURE_BSDF_MICROFACET_GGX_REFRACTION_ID, 0.4f, 0.4f);
    ccl_private MicrofacetBsdf *beckmann_glass = add_microfacet(
        sd, CLOSURE_BSDF_MICROFACET_BECKMANN_GLASS_ID, 0.4f, 0.4f);
    ccl_private MicrofacetBsdf *shirley = add_microfacet(
        sd, CLOSURE_BSDF_ASHIKHMIN_SHIRLEY_ID, 0.4f, 0.4f);
    float ref = 0.0f;
    ref = 0.0f;
    bsdf_microfacet_ggx_eval(&globals, (ccl_private ShaderClosure *)ggx, wi, wo, &ref);
    CHECK(painterly_closure_pdf(&globals, &sd, (ccl_private ShaderClosure *)ggx, wo) == ref);
    ref = 0.0f;
    bsdf_microfacet_beckmann_eval(&globals, (ccl_private ShaderClosure *)beckmann, wi, wo, &ref);
    CHECK(painterly_closure_pdf(&globals, &sd, (ccl_private ShaderClosure *)beckmann, wo) == ref);
    ref = 0.0f;
    bsdf_microfacet_ggx_eval(&globals, (ccl_private ShaderClosure *)glass, wi, wo, &ref);
    CHECK(painterly_closure_pdf(&globals, &sd, (ccl_private ShaderClosure *)glass, wo) == ref);
    ref = 0.0f;
    bsdf_microfacet_ggx_eval(&globals, (ccl_private ShaderClosure *)refraction, wi, wo, &ref);
    CHECK(painterly_closure_pdf(&globals, &sd, (ccl_private ShaderClosure *)refraction, wo) ==
          ref);
    ref = 0.0f;
    bsdf_microfacet_beckmann_eval(
        &globals, (ccl_private ShaderClosure *)beckmann_glass, wi, wo, &ref);
    CHECK(painterly_closure_pdf(&globals, &sd, (ccl_private ShaderClosure *)beckmann_glass, wo) ==
          ref);
    ref = 0.0f;
    bsdf_ashikhmin_shirley_eval((ccl_private ShaderClosure *)shirley, wi, wo, &ref);
    CHECK(painterly_closure_pdf(&globals, &sd, (ccl_private ShaderClosure *)shirley, wo) == ref);
  }
}

CCL_NAMESPACE_END
