/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#pragma once

/* Cycles' Filter Glossy and the path's min_ray_pdf in bounce = cycles (V1X-LIGHTPATHS; SPEC §6,
 * "Filter Glossy and Caustics"). Cycles blurs the roughness of every BSDF closure of a hit after a
 * blurry bounce (kernel/integrator/surface_shader.h:185-213), and it tracks the smallest pdf of
 * the bounces so far to decide how blurry (kernel/integrator/shade_surface.h:609-613). Every
 * function here is a pure function of its arguments, apart from the closures of the ShaderData it
 * blurs. The caustics toggles need nothing here: the vendored SVM reads them
 * (kernel/svm/closure.h).
 *
 * The filter value is Cycles' kernel form, KernelIntegrator::filter_glossy = 1 / blur_glossy, and
 * FLT_MAX when Filter Glossy is off (scene/integrator.cpp:269): shader_manager.h writes it. */

#include <limits>

#include "kernel/closure/bsdf.h"
#include "kernel/closure/bsdf_ashikhmin_shirley.h"
#include "kernel/closure/bsdf_ashikhmin_velvet.h"
#include "kernel/closure/bsdf_microfacet.h"
#include "kernel/closure/bsdf_ray_portal.h"
#include "kernel/closure/bsdf_toon.h"

#include "painterly/kernel/globals.h"
#include "painterly/util/math_double3.h"

CCL_NAMESPACE_BEGIN

/* Cycles' pdf of a singular (delta) sample: bsdf_microfacet.h:879-882 and :1350. A mirror or glass
 * bounce that Painterly draws without a Cycles sampler gets this pdf, so it never lowers
 * min_ray_pdf. */
constexpr float PAINTERLY_SINGULAR_PDF = 1e6f;

/* 1 / pi, the Lambert normalisation of kernel/closure/bsdf_diffuse.h. */
constexpr double PAINTERLY_INV_PI = 0.31830988618379067154;

/* Cycles' surface_shader_eval filter glossy (kernel/integrator/surface_shader.h:185-213): with
 * the kernel form filter_glossy (FLT_MAX is off) and min_ray_pdf of the path, blur_pdf =
 * filter_glossy * min_ray_pdf. Below 1, every BSDF closure of sd has its roughness raised to at
 * least sqrt(1 - blur_pdf) / 2 by bsdf_blur (kernel/closure/bsdf.h:666-697), which is
 * max(roughness, alpha) on both axes of a microfacet and of Ashikhmin-Shirley. The blur runs
 * before the closures are collected, so every later reading of the closures sees it. */
ccl_device_inline void painterly_filter_glossy(ccl_private ShaderData *sd,
                                               const float filter_glossy,
                                               const float min_ray_pdf)
{
  if (filter_glossy == std::numeric_limits<float>::max()) {
    return;
  }
  const float blur_pdf = filter_glossy * min_ray_pdf;
  if (!(blur_pdf < 1.0f)) {
    return;
  }
  const float blur_roughness = sqrtf(1.0f - blur_pdf) * 0.5f;
  for (int i = 0; i < sd->num_closure; i++) {
    ccl_private ShaderClosure *sc = &sd->closure[i];
    if (CLOSURE_IS_BSDF(sc->type)) {
      bsdf_blur(sc, blur_roughness);
    }
  }
  /* surface_shader.h:208-210: the flag is set unless the blur leaves the closures almost
   * specular. */
  if (!roughness_is_almost_specular(blur_roughness, blur_roughness)) {
    sd->flag |= SD_BSDF_HAS_EVAL;
  }
}

/* The pdf of closure `sc` at wo: bsdf_eval's pdf (kernel/closure/bsdf.h:555-650) for the closures
 * of the switch below, without its per-object terms. bsdf_eval reads the object's shadow
 * terminator from objects[sd->object] (bsdf.h:651), and an analytic hit has sd->object == -1 and
 * the scene may have no object at all, so the vendored bsdf_eval must not run here (the cycles
 * sampler is called directly for the same reason, painterly/kernel/closure/cycles_sampled.h). The
 * object terms do not change the pdf in Painterly: its objects carry no shadow terminator (the
 * offset is 0, so no shift applies), and bump_shadowing_term only scales the eval, never the pdf,
 * except when it is 0 (the closure then has no eval). A closure type the switch lacks (hair,
 * hair, the two closures of the hair card, v2) gets the Lambert pdf of its normal, the pdf of the
 * diffuse bounce Painterly draws: an approximation, recorded in SPEC §6. Hair is not in the
 * cycles-sampled set and is not blurred (bsdf_blur, bsdf.h:666-697). */
ccl_device float painterly_closure_pdf(KernelGlobals kg,
                                       const ccl_private ShaderData *sd,
                                       const ccl_private ShaderClosure *sc,
                                       const float3 wo)
{
  float pdf = 0.0f;
  switch (sc->type) {
    case CLOSURE_BSDF_DIFFUSE_ID:
      bsdf_diffuse_eval(sc, sd->wi, wo, &pdf);
      break;
    case CLOSURE_BSDF_OREN_NAYAR_ID:
      bsdf_oren_nayar_eval(sc, sd->wi, wo, &pdf);
      break;
    case CLOSURE_BSDF_ROUGH_TRANSLUCENT_ID:
      bsdf_rough_translucent_eval(sc, sd->wi, wo, &pdf);
      break;
    case CLOSURE_BSDF_TRANSLUCENT_ID:
      bsdf_translucent_eval(sc, sd->wi, wo, &pdf);
      break;
    case CLOSURE_BSDF_TRANSPARENT_ID:
      bsdf_transparent_eval(sc, sd->wi, wo, &pdf);
      break;
    case CLOSURE_BSDF_SHEEN_ID:
      bsdf_sheen_eval(sc, sd->wi, wo, &pdf);
      break;
    case CLOSURE_BSDF_ASHIKHMIN_VELVET_ID:
      bsdf_ashikhmin_velvet_eval(sc, sd->wi, wo, &pdf);
      break;
    case CLOSURE_BSDF_DIFFUSE_TOON_ID:
      bsdf_diffuse_toon_eval(sc, sd->wi, wo, &pdf);
      break;
    case CLOSURE_BSDF_GLOSSY_TOON_ID:
      bsdf_glossy_toon_eval(sc, sd->wi, wo, &pdf);
      break;
    case CLOSURE_BSDF_RAY_PORTAL_ID:
      bsdf_ray_portal_eval(sc, sd->wi, wo, &pdf);
      break;
    case CLOSURE_BSDF_MICROFACET_GGX_ID:
    case CLOSURE_BSDF_MICROFACET_GGX_REFRACTION_ID:
    case CLOSURE_BSDF_MICROFACET_GGX_GLASS_ID:
      bsdf_microfacet_ggx_eval(kg, sc, sd->wi, wo, &pdf);
      break;
    case CLOSURE_BSDF_THIN_GLASS_TRANSMISSION_ID:
      bsdf_thin_glass_transmission_eval(kg, sc, sd->wi, wo, &pdf);
      break;
    case CLOSURE_BSDF_MICROFACET_BECKMANN_ID:
    case CLOSURE_BSDF_MICROFACET_BECKMANN_REFRACTION_ID:
    case CLOSURE_BSDF_MICROFACET_BECKMANN_GLASS_ID:
      bsdf_microfacet_beckmann_eval(kg, sc, sd->wi, wo, &pdf);
      break;
    case CLOSURE_BSDF_ASHIKHMIN_SHIRLEY_ID:
      bsdf_ashikhmin_shirley_eval(sc, sd->wi, wo, &pdf);
      break;
    default: {
      /* Lambert's pdf of the closure's normal, as painterly_diffuse_pdf gives it. */
      const float cos_theta = dot(sc->N, wo);
      return cos_theta > 0.0f ? cos_theta * float(PAINTERLY_INV_PI) : 0.0f;
    }
  }
  return pdf;
}

/* Cycles' pdf of the direction wo, as the path's min_ray_pdf takes it (surface_shader.h:271-316,
 * _surface_shader_bsdf_eval_mis, and shade_surface.h:567-570): the sampled closure `chosen` of sd
 * has pdf chosen_pdf (its own sampler's pdf, or the pdf Painterly gives its draw), and every other
 * BSDF closure of sd contributes its bsdf_eval pdf at wo. The sum is weighted by the closures'
 * sample weights, over all BSDF and BSSRDF closures. With one closure, Cycles uses the sampled pdf
 * as it is. Returns 0 when no closure has a weight. */
ccl_device float painterly_bounce_pdf(KernelGlobals kg,
                                      ccl_private ShaderData *sd,
                                      const int chosen,
                                      const float chosen_pdf,
                                      const float3 wo)
{
  if (sd->num_closure <= 1) {
    return chosen_pdf;
  }
  const ccl_private ShaderClosure *sc_chosen = &sd->closure[chosen];
  float sum_pdf = chosen_pdf * sc_chosen->sample_weight;
  float sum_sample_weight = sc_chosen->sample_weight;
  for (int i = 0; i < sd->num_closure; i++) {
    if (i == chosen) {
      continue;
    }
    const ccl_private ShaderClosure *sc = &sd->closure[i];
    if (CLOSURE_IS_BSDF_OR_BSSRDF(sc->type)) {
      if (CLOSURE_IS_BSDF(sc->type)) {
        const float bsdf_pdf = painterly_closure_pdf(kg, sd, sc, wo);
        if (bsdf_pdf != 0.0f) {
          sum_pdf += bsdf_pdf * sc->sample_weight;
        }
      }
      sum_sample_weight += sc->sample_weight;
    }
  }
  return (sum_sample_weight > 0.0f) ? sum_pdf / sum_sample_weight : 0.0f;
}

/* The pdf of a diffuse bounce of a constant material (no closure in an SVM, so no bsdf_eval):
 * Cycles' Lambert pdf cos(theta) / pi of the closure's normal N (kernel/closure/bsdf_diffuse.h),
 * with wo unit length. Zero below the surface (painterly_diffuse_pdf). */
ccl_device_inline float painterly_diffuse_pdf(const double3 N, const double3 wo)
{
  const double cos_theta = dot(N, wo);
  return cos_theta > 0.0 ? float(cos_theta * PAINTERLY_INV_PI) : 0.0f;
}

CCL_NAMESPACE_END
