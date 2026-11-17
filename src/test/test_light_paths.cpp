/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* V1X-LIGHTPATHS: Filter Glossy and the Caustics toggles in bounce = cycles (SPEC §6, "Filter
 * Glossy and Caustics"). The blur of the closures (painterly/kernel/closure/filter_glossy.h), the
 * pdf of the bounce that min_ray_pdf takes, the widening scale and the kernel form that the shader
 * manager writes. Each expected value is computed by the same float operations as Cycles' code, or
 * by a Cycles function that the test calls (kernel/integrator/surface_shader.h:185-213,
 * kernel/closure/bsdf.h:666-697, _surface_shader_bsdf_eval_mis). */

#include "cycles_svm_test_support.h"

#include "painterly/kernel/closure/filter_glossy.h"
#include "painterly/kernel/integrator/path.h"
#include "painterly/kernel/integrator/path_state.h"
#include "painterly/scene/svm/shader_manager.h"

#include "cycles/shader_node_registry.h"
#include "scene/scene.h"
#include "util/progress.h"

#include <doctest/doctest.h>

#include <cmath>
#include <limits>
#include <memory>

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

CCL_NAMESPACE_END
