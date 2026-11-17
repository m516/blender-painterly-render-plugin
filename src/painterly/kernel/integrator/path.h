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

/* One painterly path for pixel (row, col) of `pass`, continuing the sequence counter *K (SPEC §2,
 * §6). scratch holds at least max_depth + transparent_max_depth vertices: a path records at most
 * max_depth + transparent_max_depth vertices in all, because its VERTEX_END is recorded only while
 * depth < max_depth (SPEC §6, "Termination and hits"). Smallpaint mode records at most max_depth
 * non-transparent ones. Returns the radiance and the number of K draws consumed, which equals
 * the number of VERTEX_DIFFUSE vertices recorded. */
ccl_device PainterlyPathResult painterly_trace_pixel(
    PainterlyGlobals kg, int row, int col, int pass, uint64_t *K, PainterlyPathVertex *scratch)
{
  const KernelPainterlyIntegrator &p = kg->data->integrator;
  const uint64_t K_start = *K;
  /* No radiance: the color of a VERTEX_END vertex and the start of the backward evaluation. The
   * name differs from util/simd.h:90's namespace-scope global, which -Wshadow would report. */
  const double3 black = make_double3(0.0);
  double camera_t_max = 0.0;
  PainterlyRay ray = painterly_camera_generate_ray(kg, row, col, pass, true, &camera_t_max);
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

  /* Forward walk. depth >= max_depth returns 0 before intersecting (SPEC §6;
   * smallpaint_painterly.cpp:190). depth counts the non-transparent bounces. In bounce = cycles,
   * a transparent vertex counts only in transparent_depth, against transparent_max_depth. A
   * transparent continuation that would exceed that budget ends the path at its hit, after the
   * hit's emission, and the walk does not intersect again (SPEC §6). In bounce = smallpaint every
   * vertex counts in depth, and transparent_depth stays 0. */
  const bool cycles_bounce = p.bounce == BOUNCE_CYCLES;
  int depth = 0;
  int transparent_depth = 0;
  for (;;) {
    if (depth >= p.max_depth) {
      break;
    }
    PainterlyIntersection isect;
    /* SPEC §7 clip: only the camera ray is limited to clip_end; later bounces have no limit. */
    const double t_max = depth == 0 ? camera_t_max : std::numeric_limits<double>::infinity();
    if (!painterly_scene_intersect(kg, ray, &isect, t_max)) {
      /* A miss: the background, scaled by emission_gain (SPEC §6). */
      const double3 background = painterly_background_radiance(kg, ray.d, &sd, &path);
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
    const PainterlyHitMaterial hit = painterly_hit_material(kg, ray, isect, mat, &sd, &svm, &path);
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

    /* The closure hash takes the vertex index: depth + transparent_depth (SPEC §2, §6). In
     * smallpaint mode transparent_depth is 0, so it is depth. */
    const KernelPainterlyLobe lobe = painterly_select_lobe(
        kg, hit.lobes, hit.num_lobes, row, col, pass, depth + transparent_depth);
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
          cost = painterly_cycles_bounce(p, N, K, base, pass, depth, &ray);
        }
        else {
          cost = painterly_diffuse_bounce(p, N, K, row, col, pass, depth, &ray);
        }
        scratch[n++] = PainterlyPathVertex{VERTEX_DIFFUSE, e_term, cost, lobe.weight};
        break;
      }
      case LOBE_MIRROR:
        painterly_mirror_bounce(N, &ray);
        scratch[n++] = PainterlyPathVertex{VERTEX_TINT, e_term, 0.0, lobe.weight};
        break;
      case LOBE_GLASS: {
        /* The glass lobe always gets the unflipped normal (SPEC §6). */
        const double3 N_glass = triangle ?
                                    painterly_triangle_shading_normal(kg, isect, ray, false) :
                                    N;
        if (painterly_glass_bounce(N_glass, lobe.ior, &ray)) {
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
        if (cycles_bounce && transparent_depth >= p.transparent_max_depth) {
          /* This continuation would be transparent bounce transparent_max_depth + 1: the path
           * ends at this hit with its emission, and the ray is not continued (SPEC §6). */
          scratch[n++] = PainterlyPathVertex{VERTEX_END, e_term, 0.0, black};
          path_ends = true;
          break;
        }
        /* Straight continuation: ray.d is unchanged (SPEC §6). */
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
    /* The state of the next hit's ray: the lobe that was sampled (SPEC §6, "Path state"). */
    painterly_path_state_next(&path, lobe.kind);
    if (path_ends) {
      break;
    }
    /* Count the vertex against its budget (SPEC §6): in cycles mode a transparent vertex counts
     * only as a transparent bounce, and every other vertex as a non-transparent one. */
    if (cycles_bounce && lobe.kind == LOBE_TRANSPARENT) {
      transparent_depth++;
    }
    else {
      depth++;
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
