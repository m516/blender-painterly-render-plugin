/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#pragma once

/* The painterly path (SPEC §6): one sample of one pixel. The forward walk records one vertex per
 * hit, and the backward evaluation visits the vertices in reverse. This replaces smallpaint's
 * recursion trace() (smallpaint_painterly.cpp:189-239) with the same operations in the same order,
 * so the result is bit-identical to the recursion (SPEC §6 "Evaluation order").
 *
 * The caller owns the sequence counter K (SPEC §2) and the scratch array. Every function is a pure
 * function of its arguments, apart from *K and scratch. */

#include <cstdint>

#include "painterly/kernel/bvh/bvh.h"
#include "painterly/kernel/camera/camera.h"
#include "painterly/kernel/closure/bounce.h"
#include "painterly/kernel/closure/lobe.h"
#include "painterly/kernel/geom/analytic.h"
#include "painterly/kernel/geom/triangle.h"
#include "painterly/kernel/globals.h"
#include "painterly/kernel/light/background.h"
#include "painterly/kernel/light/spot.h"
#include "painterly/kernel/svm/hit_material.h"
#include "painterly/kernel/types.h"
#include "painterly/util/math_double3.h"

CCL_NAMESPACE_BEGIN

/* What a recorded vertex contributes to the backward evaluation (SPEC §6). */
enum PainterlyPathVertexKind : int {
  VERTEX_DIFFUSE = 0, /* Spiral diffuse bounce: Li = Li + cost * (L * color) * diffuse_gain. */
  VERTEX_TINT = 1,    /* Tint (mirror, glass, transparent): Li = Li + L * color. */
  VERTEX_END = 2,     /* The path ends here: Li = emission_term. */
};

/* One recorded hit. emission_term is 0.0 + (E * emission_gain) per channel, where E is the
 * emission of the hit, or the background on a miss (SPEC §6). cost and color are read by
 * VERTEX_DIFFUSE and VERTEX_TINT. */
struct PainterlyPathVertex {
  int kind; /* PainterlyPathVertexKind */
  double3 emission_term;
  double cost;
  double3 color;
};

/* 0.0 + (E * gain) per channel, the form of smallpaint_painterly.cpp:200 (clr + emission * 2). The
 * 0.0 + turns a -0.0 into +0.0, as smallpaint's sum does. */
ccl_device_inline double3 painterly_emission_term(const double3 E, const double gain)
{
  return make_double3(0.0 + (E.x * gain), 0.0 + (E.y * gain), 0.0 + (E.z * gain));
}

/* SPEC §6: the emitter test, emission.x > 0 || emission.y > 0 || emission.z > 0. */
ccl_device_inline bool painterly_is_emitter(const double3 E)
{
  return E.x > 0 || E.y > 0 || E.z > 0;
}

/* SPEC §6, "Lobe normal": the glass lobe of a node material on a triangle takes the closure's
 * authored normal. The SVM negates N on a back face (SD_BACKFACING, shader_data.h), so that sign
 * is negated back here. The flag is never set yet (V1X-BACKFACE), so this is inert until then. */
ccl_device_inline double3 painterly_node_glass_normal(const double3 lobe_normal,
                                                      const bool backfacing)
{
  return backfacing ? lobe_normal * -1.0 : lobe_normal;
}

/* SPEC §6, "Lobe normal": a lobe that carries a closure normal. Zero is the hit's normal
 * (collect.h). */
ccl_device_inline bool painterly_lobe_has_normal(const double3 lobe_normal)
{
  return lobe_normal.x != 0.0 || lobe_normal.y != 0.0 || lobe_normal.z != 0.0;
}

/* Cycles' filter-glossy widening scale of the ray differentials:
 * integrator.differential_widen_scale = min(1, filter_glossy)
 * (intern/cycles/scene/integrator.cpp:270), with Blender's default Filter Glossy of 1.0
 * (scene/integrator.cpp:121 is 0.0 only in the SOCKET default; Blender's scene default is 1.0).
 * Painterly has no Filter Glossy socket, so the default is the value. */
constexpr float PAINTERLY_DIFFERENTIAL_WIDEN_SCALE = 1.0f;

/* Cycles' bsdf_widen_dD (kernel/closure/bsdf.h:77-87): a non-specular bounce widens the direction
 * differential to at least scale * sqrt(roughness squared). A zero roughness leaves it as it is.
 */
ccl_device_inline float painterly_widen_dD(const float prev_dD, const float avg_roughness_squared)
{
  if (!(avg_roughness_squared > 0.0f)) {
    return prev_dD;
  }
  return max(prev_dD, PAINTERLY_DIFFERENTIAL_WIDEN_SCALE * sqrtf(avg_roughness_squared));
}

/* Cycles' shade_surface.h:580-595: the next ray's dP is the hit's dP, and its dD is the incoming
 * dD widened by the bounced lobe's roughness squared. The transparent continuation keeps the
 * direction, so its roughness is 0 and only dP moves to the new origin (the hit). */
ccl_device_inline void painterly_bounce_differentials(PainterlyRay *ray,
                                                      const float hit_dP,
                                                      const float lobe_roughness_squared)
{
  ray->dD = painterly_widen_dD(ray->dD, lobe_roughness_squared);
  ray->dP = hit_dP;
}

/* One painterly path for pixel (row, col) of `pass`, continuing the sequence counter *K (SPEC §2,
 * §6). scratch holds at least max_depth vertices: a path records at most one vertex per depth.
 * Returns the radiance and the number of K draws consumed, which equals the number of
 * VERTEX_DIFFUSE vertices recorded. */
ccl_device PainterlyPathResult painterly_trace_pixel(
    PainterlyGlobals kg, int row, int col, int pass, uint64_t *K, PainterlyPathVertex *scratch)
{
  const KernelPainterlyIntegrator &p = kg->data->integrator;
  const uint64_t K_start = *K;
  /* No radiance: the color of a VERTEX_END vertex and the start of the backward evaluation. The
   * name differs from util/simd.h:90's namespace-scope global, which -Wshadow would report. */
  const double3 black = make_double3(0.0);
  PainterlyRay ray = painterly_camera_generate_ray(kg, row, col, pass, true);
  int n = 0;
  /* B4: one ShaderData and one collector result per call, reused for every bounce (BRIEF.md:168).
   * The SVM writes the closures into sd, and the collector reads that same object in place: a
   * microfacet closure's Fresnel payload is a pointer into sd->closure (collect.h:21-23). Neither
   * is initialised here: painterly_hit_material overwrites both before anything reads them, and a
   * constant material never reads them at all. */
  ShaderData sd;
  PainterlySvmMaterial svm;

  /* Forward walk. depth >= max_depth returns 0 before intersecting (SPEC §6;
   * smallpaint_painterly.cpp:190), so the loop bound is max_depth. */
  for (int depth = 0; depth < p.max_depth; depth++) {
    PainterlyIntersection isect;
    if (!painterly_scene_intersect(kg, ray, &isect)) {
      /* A miss: the background, scaled by emission_gain (SPEC §6). */
      const double3 background = painterly_background_radiance(kg, ray.d, &sd);
      scratch[n++] = PainterlyPathVertex{
          VERTEX_END, painterly_emission_term(background, p.emission_gain), 0.0, black};
      break;
    }

    const bool triangle = isect.kind == HIT_TRIANGLE;
    const KernelPainterlyAnalytic *prim = triangle ? nullptr : &kg->analytic[isect.index];
    const double3 P = ray.o + ray.d * isect.t;
    /* Triangles use the normal flipped to face the ray when two_sided (SPEC §6). Analytic
     * primitives keep smallpaint's normals. */
    const double3 N = triangle ?
                          painterly_triangle_shading_normal(kg, isect, ray, p.two_sided != 0) :
                          painterly_analytic_normal(*prim, P);

    const int material_index = triangle ? painterly_triangle_material(kg, isect) : prim->material;
    const KernelPainterlyMaterial &mat = kg->materials[material_index];
    /* B4: the lobes and the emission of this hit, constant or from the SVM (BRIEF.md:163-166).
     * The SVM gets the ray as it was before the hit, because painterly_svm_shader_setup computes
     * P = ray.o + ray.d * t from it (Opus ruling 2). So ray.o becomes P only after the call. */
    const PainterlyHitMaterial hit = painterly_hit_material(kg, ray, isect, mat, &sd, &svm);
    /* The hit's compact dP (the ShaderData's dP for a node material, the same value otherwise),
     * which the next ray takes as its origin spread. */
    const float hit_dP = painterly_hit_dP(ray, isect);
    ray.o = P;

    /* Emission. A spot ghost sphere scales it by the cone falloff at its normal (SPEC §5). The
     * attenuation applies to whichever emission the hit has (Opus ruling 4). */
    double3 E = hit.emission;
    if (prim != nullptr && prim->spot.enabled) {
      E = E * painterly_spot_attenuation(prim->spot, N);
    }
    const double3 e_term = painterly_emission_term(E, p.emission_gain);

    if (!p.continue_after_emitter && painterly_is_emitter(hit.emission)) {
      /* The emitter absorbs the path (SPEC §6, knob continue_after_emitter). */
      scratch[n++] = PainterlyPathVertex{VERTEX_END, e_term, 0.0, black};
      break;
    }

    int lobe_index = 0;
    const KernelPainterlyLobe lobe = painterly_select_lobe(
        kg, hit.lobes, hit.num_lobes, row, col, pass, depth, &lobe_index);
    const float lobe_roughness_squared = hit.roughness_squared != nullptr ?
                                             float(hit.roughness_squared[lobe_index]) :
                                             0.0f;
    /* The lobe normal (SPEC §6, "Lobe normal"; both bounce modes). A constant material, an
     * analytic hit and a node closure at the SVM's default bounce about the hit normal N, as the
     * constant path does. A node closure that carries its own N (a Normal input, Bump or a Normal
     * Map) bounces about that N, flipped to face the incoming ray when two_sided (the test of
     * painterly_triangle_shading_normal). Glass takes the authored normal, below. */
    const bool node_triangle = triangle && mat.cycles_shader >= 0;
    const bool node_normal = node_triangle && painterly_lobe_has_normal(lobe.normal);
    double3 N_lobe = N;
    if (node_normal) {
      N_lobe = lobe.normal;
      if (p.two_sided != 0 && dot(N_lobe, ray.d) > 0) {
        N_lobe = N_lobe * -1.0;
      }
    }
    bool path_ends = false;
    switch (lobe.kind) {
      case LOBE_DIFFUSE: {
        /* Spiral diffuse (SPEC §4). This is the only vertex that draws from K. */
        /* bounce selects smallpaint's draw or the Cycles-consistent one (SPEC §4). The smallpaint
         * call is unchanged. */
        double cost;
        if (p.bounce == BOUNCE_CYCLES) {
          const uint64_t base = painterly_bounce_base(
              p, kg->data->cam.width, kg->data->cam.height, row, col, pass);
          cost = painterly_cycles_bounce(p, N_lobe, K, base, pass, depth, &ray);
        }
        else {
          cost = painterly_diffuse_bounce(p, N_lobe, K, row, col, pass, depth, &ray);
        }
        painterly_bounce_differentials(&ray, hit_dP, lobe_roughness_squared);
        scratch[n++] = PainterlyPathVertex{VERTEX_DIFFUSE, e_term, cost, lobe.weight};
        break;
      }
      case LOBE_MIRROR:
        painterly_mirror_bounce(N_lobe, &ray);
        painterly_bounce_differentials(&ray, hit_dP, lobe_roughness_squared);
        scratch[n++] = PainterlyPathVertex{VERTEX_TINT, e_term, 0.0, lobe.weight};
        break;
      case LOBE_GLASS: {
        /* The glass lobe always gets the unflipped normal (SPEC §6). A node material's SVM normal
         * is negated on a back face (SD_BACKFACING), so it is negated back here: the authored N.
         */
        double3 N_glass = triangle ? painterly_triangle_shading_normal(kg, isect, ray, false) : N;
        if (node_normal) {
          N_glass = painterly_node_glass_normal(lobe.normal, (sd.flag & SD_BACKFACING) != 0);
        }
        if (painterly_glass_bounce(N_glass, lobe.ior, &ray)) {
          painterly_bounce_differentials(&ray, hit_dP, lobe_roughness_squared);
          scratch[n++] = PainterlyPathVertex{VERTEX_TINT, e_term, 0.0, lobe.weight};
        }
        else {
          /* Total internal reflection: the path ends with its emission (SPEC §6). */
          scratch[n++] = PainterlyPathVertex{VERTEX_END, e_term, 0.0, black};
          path_ends = true;
        }
        break;
      }
      case LOBE_TRANSPARENT:
        /* Straight continuation: ray.d is unchanged (SPEC §6). */
        painterly_bounce_differentials(&ray, hit_dP, lobe_roughness_squared);
        scratch[n++] = PainterlyPathVertex{VERTEX_TINT, e_term, 0.0, lobe.weight};
        break;
      default:
        /* An unknown lobe kind (TQ.1 F6). The scene rejects these (T3.13), so this is a
         * fail-safe: the path ends here with the emission of the hit, as at total internal
         * reflection. */
        scratch[n++] = PainterlyPathVertex{VERTEX_END, e_term, 0.0, black};
        path_ends = true;
        break;
    }
    if (path_ends) {
      break;
    }
  }

  /* Backward evaluation (SPEC §6), last vertex first. Each operation matches smallpaint's order:
   * the diffuse term is cost * (L * color) * diffuse_gain (smallpaint_painterly.cpp:209-211), and
   * the tint adds L * color (:219, :236). */
  double3 L = black;
  for (int i = n - 1; i >= 0; i--) {
    const PainterlyPathVertex &v = scratch[i];
    double3 Li = v.emission_term;
    if (v.kind == VERTEX_DIFFUSE) {
      Li.x = Li.x + v.cost * (L.x * v.color.x) * p.diffuse_gain;
      Li.y = Li.y + v.cost * (L.y * v.color.y) * p.diffuse_gain;
      Li.z = Li.z + v.cost * (L.z * v.color.z) * p.diffuse_gain;
    }
    else if (v.kind == VERTEX_TINT) {
      Li.x = Li.x + L.x * v.color.x;
      Li.y = Li.y + L.y * v.color.y;
      Li.z = Li.z + L.z * v.color.z;
    }
    L = Li;
  }

  return PainterlyPathResult{L, *K - K_start};
}

/* The object id of a miss. Object ids are positions in the scene's object list (SPEC §9), so they
 * are >= 0, and -1 names no object. PainterlyRenderBuffers::reset fills the object_id buffer with
 * it (painterly/integrator/buffers.h). */
constexpr int32_t PAINTERLY_OBJECT_ID_MISS = -1;

/* Object id of the unjittered primary hit, or PAINTERLY_OBJECT_ID_MISS on a miss (SPEC §9 object
 * ids; the object_id buffer). The unjittered ray does not depend on the pass, so pass 0 is
 * used. */
ccl_device int painterly_primary_object_id(PainterlyGlobals kg, int row, int col)
{
  const PainterlyRay ray = painterly_camera_generate_ray(kg, row, col, 0, false);
  PainterlyIntersection isect;
  if (!painterly_scene_intersect(kg, ray, &isect)) {
    return PAINTERLY_OBJECT_ID_MISS;
  }
  if (isect.kind == HIT_TRIANGLE) {
    return kg->objects[isect.index].object_id;
  }
  return kg->analytic[isect.index].object_id;
}

CCL_NAMESPACE_END
