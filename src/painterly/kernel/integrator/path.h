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
#include <limits>

#include "painterly/kernel/bvh/bvh.h"
#include "painterly/kernel/camera/camera.h"
#include "painterly/kernel/closure/bounce.h"
#include "painterly/kernel/closure/cycles_sampled.h"
#include "painterly/kernel/closure/filter_glossy.h"
#include "painterly/kernel/closure/lobe.h"
#include "painterly/kernel/geom/analytic.h"
#include "painterly/kernel/geom/triangle.h"
#include "painterly/kernel/globals.h"
#include "painterly/kernel/integrator/path_state.h"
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

/* The scratch a path needs (SPEC §6, "Termination and hits"): max_depth + 1 +
 * max(transparent_max_depth, 1) vertices. Every caller that sizes scratch for
 * painterly_trace_pixel uses this, in both bounce modes. */
ccl_device_inline size_t painterly_scratch_vertices(const KernelPainterlyIntegrator &p)
{
  const int transparent_budget = p.transparent_max_depth > 1 ? p.transparent_max_depth : 1;
  return size_t(p.max_depth) + 1 + size_t(transparent_budget);
}

/* SPEC §6, "Lobe normal": a lobe that carries a closure normal. Zero is the hit's normal
 * (collect.h). */
ccl_device_inline bool painterly_lobe_has_normal(const double3 lobe_normal)
{
  return lobe_normal.x != 0.0 || lobe_normal.y != 0.0 || lobe_normal.z != 0.0;
}

/* Cycles' shade_surface.h:580-595: the next ray's dP is the hit's dP, and its dD is the incoming
 * dD widened by the bounced lobe's roughness squared. The transparent continuation keeps the
 * direction, so its roughness is 0 and only dP moves to the new origin (the hit). */
ccl_device_inline void painterly_bounce_differentials(
    PainterlyRay *ray,
    const float hit_dP,
    const float lobe_roughness_squared,
    const float widen_scale = PAINTERLY_DIFFERENTIAL_WIDEN_SCALE)
{
  ray->dD = painterly_widen_dD(ray->dD, lobe_roughness_squared, widen_scale);
  ray->dP = hit_dP;
}

/* The state a path ends with (V1X-LIGHTPATHS; a test seam, the path's own values): min_ray_pdf
 * (FLT_MAX until a non-transparent bounce) and the direction differential dD of the last ray. A
 * caller that does not need them passes nullptr. */
struct PainterlyPathProbe {
  float min_ray_pdf;
  float dD;
};

/* One painterly path for pixel (row, col) of `pass`, continuing the sequence counter *K (SPEC §2,
 * §6). scratch holds at least painterly_scratch_vertices(p) vertices. In bounce = cycles the
 * non-transparent vertices, the one VERTEX_END included, number at most max_depth + 1: at most
 * max_depth non-transparent vertices, then the last hit, which records a VERTEX_END or a
 * transparent vertex only. Transparent vertices number at most max(transparent_max_depth, 1),
 * because the count reaching that value ends the path at the next hit (SPEC §6, "Termination and
 * hits"). In bounce = smallpaint the loop breaks at depth >= max_depth before every intersection,
 * so it records at most max_depth non-transparent ones. Returns the radiance and the number of K
 * draws consumed, which equals the number of VERTEX_DIFFUSE vertices recorded. */
ccl_device PainterlyPathResult painterly_trace_pixel(PainterlyGlobals kg,
                                                     int row,
                                                     int col,
                                                     int pass,
                                                     uint64_t *K,
                                                     PainterlyPathVertex *scratch,
                                                     PainterlyPathProbe *probe = nullptr)
{
  const KernelPainterlyIntegrator &p = kg->data->integrator;
  /* V1X-LIGHTPATHS: the widening scale of this scene, min(1, Filter Glossy) (Cycles'
   * integrator.differential_widen_scale, scene/integrator.cpp:270). Without Cycles' globals it is
   * the default, 1. */
  const float widen_scale = kg->cycles != nullptr ?
                                kg->cycles->data.integrator.differential_widen_scale :
                                PAINTERLY_DIFFERENTIAL_WIDEN_SCALE;
  const uint64_t K_start = *K;
  /* No radiance: the color of a VERTEX_END vertex and the start of the backward evaluation. The
   * name differs from util/simd.h:90's namespace-scope global, which -Wshadow would report. */
  const double3 black = make_double3(0.0);
  double camera_t_max = 0.0;
  PainterlyRay ray = painterly_camera_generate_ray(kg, row, col, pass, true, &camera_t_max);
  /* The camera clip left on the camera path (SPEC §7, R8). It starts as camera_t_max and loses
   * the distance of each hit on the camera path (ray.d is unit length, so the distance is t), so a
   * transparent continuation keeps the clip measured from the camera. Cycles keeps the camera
   * ray's origin and tmax and moves only tmin
   * (intern/cycles/kernel/integrator/shade_surface.h:573-576). A non-transparent bounce leaves the
   * camera path, and then the walk has no limit. */
  double camera_t_left = camera_t_max;
  /* True from the camera ray until the first non-transparent bounce (SPEC §7). It is set by the
   * lobe that the path takes, not by depth, so it holds in both bounce modes: in bounce =
   * smallpaint a transparent vertex counts against max_depth, so depth does not identify the
   * camera path. */
  bool on_camera_path = true;
  /* R2 (SPEC §6, "Path state"): the path state of the ray that makes each hit. It starts as the
   * camera ray and is updated after every sampled lobe (painterly_path_state_next). */
  PainterlyPathState path = painterly_path_state_camera();
  int n = 0;
  /* B4: one ShaderData and one collector result per call, reused for every bounce (BRIEF.md:168).
   * The SVM writes the closures into sd, and the collector reads that same object in place: a
   * microfacet closure's Fresnel payload is a pointer into sd->closure (collect.h:21-23). Neither
   * is initialised here: painterly_hit_material overwrites both before anything reads them, and a
   * constant material never reads them at all. */
  ShaderData sd;
  PainterlySvmMaterial svm;

  /* Forward walk. In bounce = smallpaint, depth >= max_depth returns 0 before intersecting (SPEC
   * §6; smallpaint_painterly.cpp:190). In bounce = cycles the walk does not stop there: once
   * depth >= max_depth the next hit is the last non-transparent one (SPEC §6, max_bounce, the
   * S6-1c amendment). depth counts the non-transparent bounces. In bounce = cycles, a transparent
   * vertex counts only in transparent_depth, against transparent_max_depth. Once transparent_depth
   * reaches max(transparent_max_depth, 1), the next hit adds its emission and ends the path, and
   * the walk does not intersect again (SPEC §6). In bounce = smallpaint every vertex counts in
   * depth, and transparent_depth stays 0. */
  const bool cycles_bounce = p.bounce == BOUNCE_CYCLES;
  /* Cycles' transparent budget (SPEC §6). The max(·, 1) is Cycles' own: with a knob of 0 it still
   * crosses one transparent surface (path_state.h:123). */
  const int transparent_budget = p.transparent_max_depth > 1 ? p.transparent_max_depth : 1;
  int depth = 0;
  int transparent_depth = 0;
  for (;;) {
    /* smallpaint: the budget ends the walk before the intersection (SPEC §6). Cycles: nothing
     * breaks here, and last_bounce below marks the last non-transparent hit. */
    if (!cycles_bounce && depth >= p.max_depth) {
      break;
    }
    PainterlyIntersection isect;
    /* SPEC §7 clip: the camera path (the camera ray and its transparent continuations, which keep
     * the camera's origin and direction) is limited to clip_end, measured from the camera; the
     * first non-transparent bounce has no limit. on_camera_path tracks this in both bounce modes.
     */
    const double t_max = on_camera_path ? camera_t_left : std::numeric_limits<double>::infinity();
    if (!painterly_scene_intersect(kg, ray, &isect, t_max)) {
      /* A miss: the background, scaled by emission_gain (SPEC §6). */
      const double3 background = painterly_background_radiance(kg, ray.d, &sd, &path);
      scratch[n++] = PainterlyPathVertex{
          VERTEX_END, painterly_emission_term(background, p.emission_gain), 0.0, black};
      break;
    }
    /* The hit is at isect.t along ray.d from ray.o. If the path goes on along the camera ray, the
     * distance travelled is used up of the clip (ray.d is unit length, camera/camera.h). */
    camera_t_left -= isect.t;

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
    const PainterlyHitMaterial hit = painterly_hit_material(kg, ray, isect, mat, &sd, &svm, &path);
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
    if (hit.holdout) {
      /* A holdout surface has no lobe: the path ends with its emission and draws nothing from K
       * (D7; Cycles' integrate_surface_holdout, kernel/integrator/shade_surface.h:98-118, with
       * Film Transparent off). */
      scratch[n++] = PainterlyPathVertex{VERTEX_END, e_term, 0.0, black};
      break;
    }

    /* The transparent budget is spent (SPEC §6): the next hit of any kind adds its emission and
     * ends the path. It selects no lobe and draws nothing, as Cycles'
     * PATH_RAY_TERMINATE_ON_NEXT_SURFACE (path_state.h:121-130) and integrate_surface_terminate
     * (shade_surface.h:651-660). */
    if (cycles_bounce && transparent_depth >= transparent_budget) {
      scratch[n++] = PainterlyPathVertex{VERTEX_END, e_term, 0.0, black};
      break;
    }

    /* The last non-transparent hit, once depth >= max_depth in bounce = cycles (SPEC §6, S6-1c;
     * path_state.h:143-146, the PATH_RAY_TERMINATE_AFTER_TRANSPARENT flag). It selects no lobe and
     * draws no K and no hash. Cycles leaves it no closure but a transparent one
     * (surface_shader.h:1262-1267, bsdf_transparent.h:40-46), so the path continues straight
     * through the transparent lobes with the raw sum of their weights, which is not divided by a
     * selection probability, and counts a transparent vertex. A hit with no transparent lobe ends
     * the path. */
    const bool last_bounce = cycles_bounce && depth >= p.max_depth;
    if (last_bounce) {
      double3 transparent_weight = black;
      bool has_transparent = false;
      for (int k = 0; k < hit.num_lobes; k++) {
        if (hit.lobes[k].kind == LOBE_TRANSPARENT) {
          transparent_weight = transparent_weight + hit.lobes[k].weight;
          has_transparent = true;
        }
      }
      if (!has_transparent) {
        scratch[n++] = PainterlyPathVertex{VERTEX_END, e_term, 0.0, black};
        break;
      }
      /* Straight continuation: ray.d is unchanged. depth is not incremented, so the next hit is
       * also a last bounce. */
      painterly_bounce_differentials(&ray, hit_dP, 0.0f, widen_scale);
      scratch[n++] = PainterlyPathVertex{VERTEX_TINT, e_term, 0.0, transparent_weight};
      transparent_depth++;
      continue;
    }

    /* The closure hash takes the vertex index: depth + transparent_depth (SPEC §2, §6). In
     * smallpaint mode transparent_depth is 0, so it is depth. */
    /* bounce = cycles selects a node material's lobes by the closures' sample weights (SPEC §6,
     * "Lobe selection"); smallpaint and constant materials select by their lobe weights. */
    const double *select_weights = p.bounce == BOUNCE_CYCLES ? hit.select_weights : nullptr;
    const PainterlyLobeChoice choice = painterly_choose_lobe(
        kg, hit.lobes, hit.num_lobes, row, col, pass, depth + transparent_depth, select_weights);
    const KernelPainterlyLobe lobe = choice.lobe;
    /* The roughness squared of the chosen lobe's closure (collect.h), which widens the next ray's
     * dD (painterly_bounce_differentials). */
    const float lobe_roughness_squared = hit.roughness_squared != nullptr ?
                                             float(hit.roughness_squared[choice.index]) :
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
    /* V1X-LIGHTPATHS: the chosen closure was sampled by its Cycles sampler, and that sampler's pdf
     * (Cycles' pdf of the bounce, for min_ray_pdf). */
    bool sampled_by_cycles = false;
    float sampled_pdf = 0.0f;
    /* The lobe kind that the path state sees (SPEC §6, "Path state"): the lobe's own, unless a
     * cycles-sampled glass lobe reflects. */
    int path_kind = lobe.kind;
    switch (lobe.kind) {
      case LOBE_DIFFUSE: {
        /* Spiral diffuse (SPEC §4). This is the only vertex that draws from K. */
        /* bounce selects smallpaint's draw or the Cycles-consistent one (SPEC §4). The smallpaint
         * call is unchanged. */
        /* bounce = cycles: a node lobe whose closure is a shaped closure of the cycles-sampled set
         * (V1X-SHEENTOON, SPEC §4 "Shaped closures") is sampled by Cycles' own sampler of that
         * closure, with the cycles-mode draw, and its vertex colour is (sc->weight / p_k) * eval /
         * pdf. K advances by one as for every LOBE_DIFFUSE lobe (SPEC §4, S4-1), though the draw
         * does not read it, so k_consumed does not depend on bounce. Lambert and the other lobes
         * keep the draws below. */
        const int closure = (p.bounce == BOUNCE_CYCLES && hit.closures != nullptr) ?
                                hit.closures[choice.index] :
                                -1;
        if (closure >= 0 && painterly_cycles_sampled(sd.closure[closure].type)) {
          *K += 1;
          const ccl_private ShaderClosure *sc = &sd.closure[closure];
          const uint64_t base = painterly_bounce_base(
              p, kg->data->cam.width, kg->data->cam.height, row, col, pass);
          double3 color;
          int label = LABEL_NONE;
          if (painterly_cycles_sampled_bounce(kg->cycles,
                                              p,
                                              &sd,
                                              sc,
                                              choice.p,
                                              base,
                                              pass,
                                              depth,
                                              &ray,
                                              &color,
                                              &label,
                                              &sampled_pdf,
                                              widen_scale))
          {
            /* The sampled bounce widens dD inside painterly_cycles_sampled_bounce; only dP moves
             * to the hit here (the caller's share of Cycles' shade_surface.h:580-595). */
            sampled_by_cycles = true;
            ray.dP = hit_dP;
            /* cost 1: the diffuse family takes diffuse_gain as Lambert does (SPEC §4). */
            scratch[n++] = PainterlyPathVertex{VERTEX_DIFFUSE, e_term, 1.0, color};
          }
          else {
            /* pdf = 0 or eval = 0 (SPEC §4): the path ends with the hit's emission. The vertex is
             * still a diffuse one with cost 0, so the K draws recorded equal k_consumed. */
            scratch[n++] = PainterlyPathVertex{VERTEX_DIFFUSE, e_term, 0.0, black};
            path_ends = true;
          }
          break;
        }
        double cost;
        if (p.bounce == BOUNCE_CYCLES) {
          const uint64_t base = painterly_bounce_base(
              p, kg->data->cam.width, kg->data->cam.height, row, col, pass);
          cost = painterly_cycles_bounce(p, N_lobe, K, base, pass, depth, &ray);
        }
        else {
          cost = painterly_diffuse_bounce(p, N_lobe, K, row, col, pass, depth, &ray);
        }
        painterly_bounce_differentials(&ray, hit_dP, lobe_roughness_squared, widen_scale);
        scratch[n++] = PainterlyPathVertex{VERTEX_DIFFUSE, e_term, cost, lobe.weight};
        break;
      }
      case LOBE_MIRROR: {
        /* bounce = cycles: a node lobe of the cycles-sampled set is sampled by Cycles' own sampler
         * of its closure, with the cycles-mode draw (SPEC §4, "Cycles-sampled lobes"). The lobe's
         * closure is the one at hit.closures[choice.index] in the hit's ShaderData. K is not
         * advanced (SPEC §6). Every other mirror keeps the mirror bounce. */
        const bool cycles_sampled = p.bounce == BOUNCE_CYCLES && hit.closures != nullptr &&
                                    painterly_cycles_sampled(
                                        sd.closure[hit.closures[choice.index]].type);
        if (cycles_sampled) {
          const ccl_private ShaderClosure *sc = &sd.closure[hit.closures[choice.index]];
          const uint64_t base = painterly_bounce_base(
              p, kg->data->cam.width, kg->data->cam.height, row, col, pass);
          double3 color;
          int label = LABEL_NONE;
          if (painterly_cycles_sampled_bounce(kg->cycles,
                                              p,
                                              &sd,
                                              sc,
                                              choice.p,
                                              base,
                                              pass,
                                              depth,
                                              &ray,
                                              &color,
                                              &label,
                                              &sampled_pdf,
                                              widen_scale))
          {
            /* The sampled bounce widened dD with the average roughness squared of the blurred
             * closures, as Cycles does (painterly_cycles_sampled_bounce, cycles_sampled.h). Only
             * dP moves to the hit here. */
            sampled_by_cycles = true;
            ray.dP = hit_dP;
            scratch[n++] = PainterlyPathVertex{VERTEX_TINT, e_term, 0.0, color};
          }
          else {
            /* pdf = 0 or eval = 0 (SPEC §4): the path ends with the hit's emission. */
            scratch[n++] = PainterlyPathVertex{VERTEX_END, e_term, 0.0, black};
            path_ends = true;
          }
        }
        else {
          painterly_mirror_bounce(N_lobe, &ray);
          painterly_bounce_differentials(&ray, hit_dP, lobe_roughness_squared, widen_scale);
          scratch[n++] = PainterlyPathVertex{VERTEX_TINT, e_term, 0.0, lobe.weight};
        }
        break;
      }
      case LOBE_GLASS: {
        /* bounce = cycles: a node glass or refraction closure of the cycles-sampled set (SPEC §4,
         * "Cycles-sampled lobes"), on a triangle or an analytic primitive, is sampled by Cycles'
         * own sampler on sd, with the cycles-mode draw. The sampler reads the closure's N as the
         * SVM left it, negated on a back face (SPEC §6, "Back faces"), and the closure's IOR as
         * the SVM stored it, inverted on a back face (kernel/svm/closure.h:760, :816), so lobe.ior
         * is not used. An analytic inside hit is a back face (shader_data.h), so it gets the same
         * convention as a triangle back face and Cycles' sampler does not reject it. Refraction
         * and reflection (a total internal reflection included) both continue the path, as
         * Cycles' sampler gives them. K is not advanced. Every other glass lobe keeps
         * painterly_glass_bounce, which takes the outward normal of an analytic primitive. */
        const bool cycles_sampled = p.bounce == BOUNCE_CYCLES && hit.closures != nullptr &&
                                    painterly_cycles_sampled(
                                        sd.closure[hit.closures[choice.index]].type);
        if (cycles_sampled) {
          const ccl_private ShaderClosure *sc = &sd.closure[hit.closures[choice.index]];
          const uint64_t base = painterly_bounce_base(
              p, kg->data->cam.width, kg->data->cam.height, row, col, pass);
          double3 color;
          int label = LABEL_NONE;
          if (painterly_cycles_sampled_bounce(kg->cycles,
                                              p,
                                              &sd,
                                              sc,
                                              choice.p,
                                              base,
                                              pass,
                                              depth,
                                              &ray,
                                              &color,
                                              &label,
                                              &sampled_pdf,
                                              widen_scale))
          {
            /* The sampled bounce widens dD with the average roughness squared of the blurred
             * closures, the same rule as every cycles-sampled bounce (cycles_sampled.h). The dP
             * moves to the hit. */
            sampled_by_cycles = true;
            ray.dP = hit_dP;
            scratch[n++] = PainterlyPathVertex{VERTEX_TINT, e_term, 0.0, color};
            /* The path state of the sampled ray (SPEC §6, "Path state"): a refraction is a
             * transmission, a reflection a mirror-type (singular or glossy) bounce, as Cycles'
             * label gives them. */
            path_kind = (label & LABEL_TRANSMIT) ? LOBE_GLASS : LOBE_MIRROR;
          }
          else {
            /* pdf = 0 or eval = 0 (SPEC §4): the path ends with the hit's emission. */
            scratch[n++] = PainterlyPathVertex{VERTEX_END, e_term, 0.0, black};
            path_ends = true;
          }
          break;
        }
        /* The glass lobe always gets the unflipped normal, as authored (SPEC §6, "Back faces").
         * A node closure that carries its own N gives that N as the node wrote it: the SVM does
         * not negate an authored Normal input on a back face, only the default N it starts from
         * (shader_data.h), and that default is the lobe's zero, the unflipped hit normal here. */
        double3 N_glass = triangle ? painterly_triangle_shading_normal(kg, isect, ray, false) : N;
        if (node_normal) {
          N_glass = lobe.normal;
        }
        if (painterly_glass_bounce(N_glass, lobe.ior, &ray)) {
          painterly_bounce_differentials(&ray, hit_dP, lobe_roughness_squared, widen_scale);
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
        /* Straight continuation: ray.d is unchanged (SPEC §6). The budget is checked before the
         * lobe is selected, so this vertex is always within it. */
        painterly_bounce_differentials(&ray, hit_dP, lobe_roughness_squared, widen_scale);
        scratch[n++] = PainterlyPathVertex{VERTEX_TINT, e_term, 0.0, lobe.weight};
        break;
      case LOBE_RAY_PORTAL: {
        /* Ray Portal (Cycles' integrate_surface_ray_portal, kernel/integrator/shade_surface.h:
         * 158-215): the ray restarts at the closure's position P along its direction D, which the
         * SVM stored normalised (bsdf_ray_portal_setup, kernel/closure/bsdf_ray_portal.h:22-47; a
         * zero direction is -wi there). The throughput is the lobe's weight (the closure's Color
         * over its selection probability). No K is drawn. The restart counts as a transparent
         * vertex in bounce = cycles (SPEC §6) and is a plain vertex in smallpaint mode. The
         * origin is the position itself, as Cycles sets it when the hit is not at P; the next
         * intersection rejects the surface it restarts on by the ray epsilon, as a transparent
         * continuation does. */
        if (hit.closures == nullptr) {
          /* Constant materials carry no portal lobe (material.h), so this is a fail-safe. */
          scratch[n++] = PainterlyPathVertex{VERTEX_END, e_term, 0.0, black};
          path_ends = true;
          break;
        }
        const ccl_private RayPortalClosure *portal =
            (const ccl_private RayPortalClosure *)&sd.closure[hit.closures[choice.index]];
        const double3 portal_P = make_double3(
            double(portal->P.x), double(portal->P.y), double(portal->P.z));
        const double3 portal_D = make_double3(
            double(portal->D.x), double(portal->D.y), double(portal->D.z));
        painterly_bounce_differentials(&ray, hit_dP, 0.0f, widen_scale);
        ray.o = portal_P;
        ray.d = portal_D;
        scratch[n++] = PainterlyPathVertex{VERTEX_TINT, e_term, 0.0, lobe.weight};
        break;
      }
      default:
        /* An unknown lobe kind (TQ.1 F6). The scene rejects these (T3.13), so this is a
         * fail-safe: the path ends here with the emission of the hit, as at total internal
         * reflection. */
        scratch[n++] = PainterlyPathVertex{VERTEX_END, e_term, 0.0, black};
        path_ends = true;
        break;
    }
    /* Cycles' min_ray_pdf (shade_surface.h:609-613, V1X-LIGHTPATHS): after a non-transparent
     * bounce it becomes the smaller of itself and the pdf Cycles gives the bounce direction under
     * the hit's closure mixture. A cycles-sampled lobe has its sampler's pdf. A diffuse lobe of a
     * node material has the bsdf_eval pdf of its closure, and a constant material Cycles' Lambert
     * pdf. A mirror or glass lobe drawn without a Cycles sampler is singular: 1e6 (no change). A
     * transparent lobe changes nothing. The direction is the one just drawn (ray.d). */
    if (cycles_bounce && !path_ends && lobe.kind != LOBE_TRANSPARENT &&
        lobe.kind != LOBE_RAY_PORTAL)
    {
      const int chosen = hit.closures != nullptr ? hit.closures[choice.index] : -1;
      const double3 wo_d = normalize(ray.d);
      const float3 wo = make_float3(float(wo_d.x), float(wo_d.y), float(wo_d.z));
      float pdf;
      if (sampled_by_cycles) {
        pdf = sampled_pdf;
      }
      else if (lobe.kind == LOBE_DIFFUSE) {
        pdf = painterly_diffuse_pdf(N_lobe, wo_d);
        if (chosen >= 0 && CLOSURE_IS_BSDF(sd.closure[chosen].type)) {
          pdf = painterly_closure_pdf(kg->cycles, &sd, &sd.closure[chosen], wo);
        }
      }
      else {
        pdf = PAINTERLY_SINGULAR_PDF;
      }
      const float pdf_mix = chosen >= 0 ? painterly_bounce_pdf(kg->cycles, &sd, chosen, pdf, wo) :
                                          pdf;
      if (pdf_mix < path.min_ray_pdf) {
        path.min_ray_pdf = pdf_mix;
      }
    }
    /* The state of the next hit's ray: the lobe that was sampled (SPEC §6, "Path state"). */
    painterly_path_state_next(&path, path_kind);
    if (path_ends) {
      break;
    }
    /* A non-transparent lobe leaves the camera path (SPEC §7): the rest of the walk has no clip. A
     * transparent lobe keeps the ray's origin and direction, so the path stays on it. */
    if (lobe.kind != LOBE_TRANSPARENT) {
      on_camera_path = false;
    }
    /* Count the vertex against its budget (SPEC §6): in cycles mode a transparent vertex, and a
     * Ray Portal restart (Cycles counts it in transparent_bounce, path_state.h:120-133), counts
     * only as a transparent bounce, and every other vertex as a non-transparent one. In smallpaint
     * mode every vertex counts in depth, the portal too: that mode has no transparent budget. */
    if (cycles_bounce && (lobe.kind == LOBE_TRANSPARENT || lobe.kind == LOBE_RAY_PORTAL)) {
      transparent_depth++;
    }
    else {
      depth++;
    }
  }

  if (probe != nullptr) {
    probe->min_ray_pdf = path.min_ray_pdf;
    probe->dD = ray.dD;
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
  double t_max = 0.0;
  const PainterlyRay ray = painterly_camera_generate_ray(kg, row, col, 0, false, &t_max);
  PainterlyIntersection isect;
  if (!painterly_scene_intersect(kg, ray, &isect, t_max)) {
    return PAINTERLY_OBJECT_ID_MISS;
  }
  if (isect.kind == HIT_TRIANGLE) {
    return kg->objects[isect.index].object_id;
  }
  return kg->analytic[isect.index].object_id;
}

CCL_NAMESPACE_END
