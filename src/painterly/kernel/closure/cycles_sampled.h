/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#pragma once

/* Cycles-sampled lobes (SPEC §4 "Cycles-sampled lobes", §6; V1X-GLOSSY, rulings D1 and D2). In
 * bounce = cycles, a glossy lobe collected from a node material is sampled by the vendored Cycles
 * sampler of its own closure, with the uniforms of the cycles-mode draw (SPEC §4, "The cycles-mode
 * draw for every lobe"). The sampler is called directly, never through bsdf_sample(), which also
 * reads per-object data (D2). Every function is a pure function of its arguments, apart from the
 * outputs it writes. */

#include "kernel/closure/bsdf.h"
#include "kernel/closure/bsdf_ashikhmin_shirley.h"
#include "kernel/closure/bsdf_microfacet.h"

#include "painterly/kernel/globals.h"
#include "painterly/kernel/sample/sampler.h"
#include "painterly/kernel/types.h"
#include "painterly/util/math_double3.h"

CCL_NAMESPACE_BEGIN

/* The largest float below 1. A double u < 1 can round up to 1.0f when it is cast to float (the
 * top 2^-25 of [0, 1)), and Cycles' samplers expect rand in [0, 1). This is the float analogue of
 * SPEC §2's u < 1, not a tuned value: 0x1.fffffep-1 is 1 - 2^-24. */
constexpr float PAINTERLY_FLOAT_BELOW_ONE = 0x1.fffffep-1f;

/* The closure types of the cycles-sampled set (SPEC §4, "Cycles-sampled lobes" and "Shaped
 * closures"): the glossy family of the Glossy BSDF, Principled's specular, metallic and coat
 * layers (GGX, with multiscatter GGX as its energy_scale variant, which the SVM stores as GGX),
 * Beckmann and Ashikhmin-Shirley (V1X-GLOSSY); the microfacet glass and refraction closures (GGX
 * and Beckmann; multiscatter glass is stored as GGX glass; V1X-TRANSMISSION); and the shaped
 * closures of V1X-SHEENTOON (D4): sheen, velvet (Ashikhmin velvet), diffuse toon, glossy toon,
 * translucent, rough translucent and Oren-Nayar. Plain Lambert (CLOSURE_BSDF_DIFFUSE_ID) stays on
 * §4's draw. Rough translucent is written by the vendored SVM only for a thin-walled Principled
 * subsurface (bsdf_thin_subsurface_setup); Burley and the diffuse ramp are __OSL__ only and are
 * not in the set. */
ccl_device_inline bool painterly_cycles_sampled(const ClosureType type)
{
  switch (type) {
    case CLOSURE_BSDF_MICROFACET_GGX_ID:
    case CLOSURE_BSDF_MICROFACET_BECKMANN_ID:
    case CLOSURE_BSDF_ASHIKHMIN_SHIRLEY_ID:
    case CLOSURE_BSDF_MICROFACET_GGX_GLASS_ID:
    case CLOSURE_BSDF_MICROFACET_BECKMANN_GLASS_ID:
    case CLOSURE_BSDF_MICROFACET_GGX_REFRACTION_ID:
    case CLOSURE_BSDF_MICROFACET_BECKMANN_REFRACTION_ID:
    case CLOSURE_BSDF_SHEEN_ID:
    case CLOSURE_BSDF_ASHIKHMIN_VELVET_ID:
    case CLOSURE_BSDF_DIFFUSE_TOON_ID:
    case CLOSURE_BSDF_GLOSSY_TOON_ID:
    case CLOSURE_BSDF_TRANSLUCENT_ID:
    case CLOSURE_BSDF_ROUGH_TRANSLUCENT_ID:
    case CLOSURE_BSDF_OREN_NAYAR_ID:
      return true;
    default:
      return false;
  }
}

/* The three uniforms of the cycles-mode draw for the draw index k_f = base + depth + 1 (SPEC §4):
 * u1, u2 and u3 use shifts 0, 1 and 2 of PURPOSE_BOUNCE_SHIFT. Each is frac(vdc(k_f) + a_i)
 * (painterly_cycles_uniform), cast to float for Cycles' sampler. */
ccl_device_inline float3 painterly_cycles_rand(const KernelPainterlyIntegrator &p,
                                               const uint64_t k_f,
                                               const int pass,
                                               const int depth)
{
  const float u1 = float(painterly_cycles_uniform(p, k_f, pass, depth, 0u));
  const float u2 = float(painterly_cycles_uniform(p, k_f, pass, depth, 1u));
  const float u3 = float(painterly_cycles_uniform(p, k_f, pass, depth, 2u));
  return make_float3(u1 < 1.0f ? u1 : PAINTERLY_FLOAT_BELOW_ONE,
                     u2 < 1.0f ? u2 : PAINTERLY_FLOAT_BELOW_ONE,
                     u3 < 1.0f ? u3 : PAINTERLY_FLOAT_BELOW_ONE);
}

/* Analytic hits (sd->object = OBJECT_NONE, SPEC Decision 6). The samplers below take the closure,
 * the geometric normal and the view direction, never the object, so this path reads no
 * objects[] entry and OBJECT_NONE never indexes the array. The vendored reads of sd->object that
 * do index it are: bsdf.h:317 (bsdf_sample) and bsdf.h:651 (bsdf_eval), the shadow terminator,
 * which painterly never calls; bsdf.h:94 and :564 (bump_shadowing_term, reached only from those
 * two); svm/closure.h:1038 (hair position offset, guarded by PRIMITIVE_CURVE, which analytic hits
 * never set). Every other object accessor in geom/object.h and svm/ checks OBJECT_NONE first.
 * The test "analytic hits: the cycles-sampled bounce never reads the object" pins this. */

/* The vendored sampler of closure `sc` on the hit `sd`, with the uniforms `rand`. The sampler
 * returns the label (LABEL_NONE on a rejected sample), the evaluation eval, the sampled direction
 * wo and pdf, as Cycles' bsdf_sample() does for these closures (kernel/closure/bsdf.h:173-331).
 * It uses the hit's geometric normal sd->Ng and the view direction sd->wi (already set by
 * shader setup, with the back-face flip of V1X-BACKFACE). Only the closures of the set are
 * accepted; any other type returns LABEL_NONE. The shadow terminator and bump shadowing of
 * bsdf_sample() are not applied (D2). */
ccl_device_inline int painterly_sample_cycles_closure(KernelGlobals kg,
                                                      const ccl_private ShaderData *sd,
                                                      const ccl_private ShaderClosure *sc,
                                                      const float3 rand,
                                                      ccl_private Spectrum *eval,
                                                      ccl_private float3 *wo,
                                                      ccl_private float *pdf)
{
  float2 sampled_roughness = zero_float2();
  float eta = 1.0f;
  *eval = zero_spectrum();
  *pdf = 0.0f;
  switch (sc->type) {
    case CLOSURE_BSDF_MICROFACET_GGX_ID:
      return bsdf_microfacet_ggx_sample(
          kg, sc, sd->Ng, sd->wi, rand, eval, wo, pdf, &sampled_roughness, &eta);
    case CLOSURE_BSDF_MICROFACET_BECKMANN_ID:
      return bsdf_microfacet_beckmann_sample(
          kg, sc, sd->Ng, sd->wi, rand, eval, wo, pdf, &sampled_roughness, &eta);
    case CLOSURE_BSDF_MICROFACET_GGX_GLASS_ID:
    case CLOSURE_BSDF_MICROFACET_GGX_REFRACTION_ID:
      return bsdf_microfacet_ggx_sample(
          kg, sc, sd->Ng, sd->wi, rand, eval, wo, pdf, &sampled_roughness, &eta);
    case CLOSURE_BSDF_MICROFACET_BECKMANN_GLASS_ID:
    case CLOSURE_BSDF_MICROFACET_BECKMANN_REFRACTION_ID:
      return bsdf_microfacet_beckmann_sample(
          kg, sc, sd->Ng, sd->wi, rand, eval, wo, pdf, &sampled_roughness, &eta);
    case CLOSURE_BSDF_ASHIKHMIN_SHIRLEY_ID:
      return bsdf_ashikhmin_shirley_sample(
          sc, sd->Ng, sd->wi, make_float2(rand), eval, wo, pdf, &sampled_roughness);
    /* The shaped closures (V1X-SHEENTOON). Each sampler reads the closure's own N (or -N for the
     * translucent pair, inside the sampler) and the geometric normal sd->Ng, as bsdf_sample()
     * passes them (bsdf.h:173-331, which also applies the shadow terminator and bump shadowing
     * that D2 leaves out). Cycles' integrands are kept as they are. */
    case CLOSURE_BSDF_SHEEN_ID:
      return bsdf_sheen_sample(sc, sd->Ng, sd->wi, make_float2(rand), eval, wo, pdf);
    case CLOSURE_BSDF_ASHIKHMIN_VELVET_ID:
      return bsdf_ashikhmin_velvet_sample(sc, sd->Ng, sd->wi, make_float2(rand), eval, wo, pdf);
    case CLOSURE_BSDF_DIFFUSE_TOON_ID:
      return bsdf_diffuse_toon_sample(sc, sd->Ng, sd->wi, make_float2(rand), eval, wo, pdf);
    case CLOSURE_BSDF_GLOSSY_TOON_ID:
      return bsdf_glossy_toon_sample(sc, sd->Ng, sd->wi, make_float2(rand), eval, wo, pdf);
    case CLOSURE_BSDF_TRANSLUCENT_ID:
      return bsdf_translucent_sample(sc, sd->Ng, sd->wi, make_float2(rand), eval, wo, pdf);
    case CLOSURE_BSDF_ROUGH_TRANSLUCENT_ID:
      return bsdf_rough_translucent_sample(
          sc, sd->Ng, sd->wi, make_float2(rand), eval, wo, pdf, &sampled_roughness, &eta);
    case CLOSURE_BSDF_OREN_NAYAR_ID:
      return bsdf_oren_nayar_sample(
          sc, sd->Ng, sd->wi, make_float2(rand), eval, wo, pdf, &sampled_roughness, &eta);
    default:
      return LABEL_NONE;
  }
}

/* Cycles' filter-glossy widening scale of the ray differentials:
 * integrator.differential_widen_scale = min(1, filter_glossy)
 * (intern/cycles/scene/integrator.cpp:270). Painterly reads it from the vendored KernelIntegrator
 * of the scene (V1X-LIGHTPATHS; shader_manager.h writes min(1, blur_glossy)), and this constant is
 * its value at the default Filter Glossy of 1.0 (scene/integrator.cpp:121 is 0.0 only in the
 * SOCKET default; Blender's scene default is 1.0). It is also the value without Cycles' globals.
 */
constexpr float PAINTERLY_DIFFERENTIAL_WIDEN_SCALE = 1.0f;

/* Cycles' bsdf_widen_dD (kernel/closure/bsdf.h:77-87): a non-specular bounce widens the direction
 * differential to at least scale * sqrt(roughness squared). A zero roughness leaves it as it is.
 */
ccl_device_inline float painterly_widen_dD(const float prev_dD,
                                           const float avg_roughness_squared,
                                           const float scale = PAINTERLY_DIFFERENTIAL_WIDEN_SCALE)
{
  if (!(avg_roughness_squared > 0.0f)) {
    return prev_dD;
  }
  return max(prev_dD, scale * sqrtf(avg_roughness_squared));
}

/* Lambert's normalisation 1 / pi (kernel/closure/bsdf_diffuse.h). */
constexpr double PAINTERLY_INV_PI = 0.31830988618379067154;

/* The pdf of closure `sc` at direction wo, as Cycles' bsdf_eval (kernel/closure/bsdf.h) returns
 * it, for the closures of the set (and the other closures with a Cycles eval, the hair closures
 * included). It is the one pdf of the path: the averaged widening below and min_ray_pdf
 * (filter_glossy.h, painterly_bounce_pdf) both read it. bsdf_eval also multiplies the evaluation
 * by a shadow terminator read from the hit's object (kernel_data_fetch(objects, sd->object)), and
 * an analytic hit has no object (OBJECT_NONE, shader_data.h), so this helper omits that read. The
 * shadow terminator scales only the evaluation, never the pdf, so the pdf is Cycles'. The bump
 * shadowing term still zeroes it, as bsdf_eval does (bsdf.h, its early return). The switch repeats
 * bsdf_eval's cases one for one. Like bsdf_sample() in D2, the per-object data is not read. */
ccl_device_inline float painterly_closure_pdf(KernelGlobals kg,
                                              ccl_private ShaderData *sd,
                                              const ccl_private ShaderClosure *sc,
                                              const float3 wo)
{
  float pdf = 0.0f;
  if (bump_shadowing_term(sd, sc, wo, true) == 0.0f) {
    return 0.0f;
  }
  switch (sc->type) {
    case CLOSURE_BSDF_DIFFUSE_ID:
      bsdf_diffuse_eval(sc, sd->wi, wo, &pdf);
      break;
#if defined(__SVM__) || defined(__OSL__)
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
    case CLOSURE_BSDF_ASHIKHMIN_VELVET_ID:
      bsdf_ashikhmin_velvet_eval(sc, sd->wi, wo, &pdf);
      break;
    case CLOSURE_BSDF_DIFFUSE_TOON_ID:
      bsdf_diffuse_toon_eval(sc, sd->wi, wo, &pdf);
      break;
    case CLOSURE_BSDF_GLOSSY_TOON_ID:
      bsdf_glossy_toon_eval(sc, sd->wi, wo, &pdf);
      break;
#  ifdef __PRINCIPLED_HAIR__
    case CLOSURE_BSDF_HAIR_CHIANG_ID:
      bsdf_hair_chiang_eval(kg, sd, sc, wo, &pdf);
      break;
    case CLOSURE_BSDF_HAIR_HUANG_ID:
      bsdf_hair_huang_eval(kg, sd, sc, wo, &pdf);
      break;
#  endif
    case CLOSURE_BSDF_HAIR_REFLECTION_ID:
      bsdf_hair_reflection_eval(sc, sd->wi, wo, &pdf);
      break;
    case CLOSURE_BSDF_HAIR_TRANSMISSION_ID:
      bsdf_hair_transmission_eval(sc, sd->wi, wo, &pdf);
      break;
    case CLOSURE_BSDF_SHEEN_ID:
      bsdf_sheen_eval(sc, sd->wi, wo, &pdf);
      break;
#endif
    default: {
      /* A BSDF the switch lacks is outside the set: Lambert's pdf of its normal, the pdf of the
       * diffuse bounce Painterly draws (painterly_diffuse_pdf, filter_glossy.h). */
      const float cos_theta = dot(sc->N, wo);
      return cos_theta > 0.0f ? cos_theta * float(PAINTERLY_INV_PI) : 0.0f;
    }
  }
  return pdf;
}

/* The average roughness squared that Cycles widens a sampled bounce's dD with (the forward
 * sample's bsdf_avg_roughness_squared, kernel/integrator/surface_shader.h:513-629 and
 * _surface_shader_bsdf_eval_mis, :270-313). With one closure it is that closure's
 * bsdf_get_specular_roughness_squared. With several, it is the pdf-weighted average over every
 * BSDF closure: weight_i = pdf_i * sample_weight_i, over the closures with pdf_i != 0 at the
 * sampled direction wo, of weight_i * roughness_squared_i, divided by the sum of weight_i. The
 * sampled closure contributes first, with the pdf its own sampler returned (sampled_pdf); the
 * others, in closure order, with painterly_closure_pdf (Cycles' bsdf_eval pdf, see there). Float
 * throughout, in Cycles' order of operations. */
ccl_device_inline float painterly_cycles_sampled_avg_roughness_squared(
    KernelGlobals kg,
    ccl_private ShaderData *sd,
    const ccl_private ShaderClosure *sc,
    const float sampled_pdf,
    const float3 wo)
{
  if (sd->num_closure <= 1) {
    return bsdf_get_specular_roughness_squared(sc);
  }
  const float sampled_weight = sampled_pdf * sc->sample_weight;
  float sum_pdf = sampled_weight;
  float sum_pdf_roughness_squared = sampled_weight * bsdf_get_specular_roughness_squared(sc);
  for (int i = 0; i < sd->num_closure; i++) {
    const ccl_private ShaderClosure *other = &sd->closure[i];
    if (other == sc || !CLOSURE_IS_BSDF(other->type)) {
      continue;
    }
    const float other_pdf = painterly_closure_pdf(kg, sd, other, wo);
    if (other_pdf != 0.0f) {
      const float weight = other_pdf * other->sample_weight;
      sum_pdf += weight;
      sum_pdf_roughness_squared += weight * bsdf_get_specular_roughness_squared(other);
    }
  }
  return (sum_pdf > 0.0f) ? sum_pdf_roughness_squared / sum_pdf : 0.0f;
}

/* One cycles-sampled bounce (SPEC §4, §6): draws the lobe's direction from the cycles-mode draw
 * with draw index k_f = base + depth + 1, sets ray->d to the sampler's wo, widens ray->dD with the
 * average roughness squared of the hit's closures (painterly_cycles_sampled_avg_roughness_squared;
 * Cycles' shade_surface.h:585-591 with the forward sample's average), and returns the vertex
 * colour (sc->weight / p_k) * eval / pdf per channel, in double from the float results. p_k is
 * the lobe's selection probability (painterly_choose_lobe). Returns false when the sample has
 * pdf = 0 or eval = 0, or the sampler rejects it: the path then ends with the hit's emission
 * (SPEC §4). `label` receives the sampler's label (LABEL_TRANSMIT for a refraction, LABEL_REFLECT
 * for a reflection, as the path state needs it; LABEL_NONE on rejection). pdf_out, when not null,
 * receives the sampler's pdf (V1X-LIGHTPATHS: min_ray_pdf). K is not touched: a mirror or glass
 * lobe does not advance it (SPEC §6). The caller sets ray->dP to the hit. */
ccl_device_inline bool painterly_cycles_sampled_bounce(
    KernelGlobals kg,
    const KernelPainterlyIntegrator &p,
    ccl_private ShaderData *sd,
    const ccl_private ShaderClosure *sc,
    const double p_k,
    const uint64_t base,
    const int pass,
    const int depth,
    PainterlyRay *ray,
    double3 *color,
    int *label = nullptr,
    float *pdf_out = nullptr,
    const float widen_scale = PAINTERLY_DIFFERENTIAL_WIDEN_SCALE)
{
  const uint64_t k_f = base + uint64_t(depth) + 1;
  const float3 rand = painterly_cycles_rand(p, k_f, pass, depth);
  Spectrum eval;
  float3 wo;
  float pdf;
  const int sampled_label = painterly_sample_cycles_closure(kg, sd, sc, rand, &eval, &wo, &pdf);
  if (label != nullptr) {
    *label = sampled_label;
  }
  if (sampled_label == LABEL_NONE || pdf == 0.0f ||
      (eval.x == 0.0f && eval.y == 0.0f && eval.z == 0.0f))
  {
    return false;
  }

  /* (sc->weight / p_k) * eval / pdf, each channel in double (SPEC §4). */
  const double pdf_d = double(pdf);
  *color = make_double3(double(sc->weight.x) / p_k * double(eval.x) / pdf_d,
                        double(sc->weight.y) / p_k * double(eval.y) / pdf_d,
                        double(sc->weight.z) / p_k * double(eval.z) / pdf_d);
  ray->d = make_double3(double(wo.x), double(wo.y), double(wo.z));
  if (pdf_out != nullptr) {
    *pdf_out = pdf;
  }
  /* Cycles widens the sampled bounce's dD with the average roughness squared of the closures,
   * after the blur of Filter Glossy (painterly_cycles_sampled_avg_roughness_squared), for every
   * cycles-sampled bounce (glass included). */
  ray->dD = painterly_widen_dD(
      ray->dD, painterly_cycles_sampled_avg_roughness_squared(kg, sd, sc, pdf, wo), widen_scale);
  return true;
}

CCL_NAMESPACE_END
