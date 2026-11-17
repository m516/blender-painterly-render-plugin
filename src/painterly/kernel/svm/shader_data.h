/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#pragma once

/* The ShaderData of one painterly hit (M6b B3, BRIEF.md section 1, decision 6). Cycles builds it
 * in shader_setup_from_ray() (kernel/geom/shader_data.h:47-134, upstream only); painterly writes
 * the fields that the vendored node and closure code reads, and nothing else. The Cycles arrays
 * that the setup and the nodes read come through kg->cycles (painterly/kernel/globals.h). */

#include <cstddef>
#include <cstring>

#include "kernel/globals.h"
#include "kernel/types.h"
#include "kernel/util/differential.h"

#include "painterly/bvh/embree.h"
#include "painterly/kernel/geom/analytic.h"
#include "painterly/kernel/geom/triangle.h"
#include "painterly/kernel/globals.h"
#include "painterly/util/math_double3.h"

CCL_NAMESPACE_BEGIN

/* CORE-5 (docs/audits/TQ.7.md; measured in docs/research/R2-render-performance.md): zeroes every
 * byte of `sd` before the closure array, which is what `*sd = ShaderData{}` does to those bytes,
 * and leaves the closure array alone. That array is 6144 of ShaderData's 6480 bytes
 * (MAX_CLOSURE 64, kernel/types.h:830, :1095), and zeroing it was most of a node-material hit's
 * cost on the Cornell box.
 *
 * The SVM reads only what it allocated: closure_alloc() writes the type and weight of slot
 * num_closure before returning it (kernel/closure/alloc.h:22-26), each closure setup writes its
 * own fields, closure_alloc_extra() hands out slots past num_closure + num_closure_left that its
 * caller fills (:36-53), and the one loop over existing closures stops at num_closure
 * (kernel/closure/bsdf_transparent.h:30-38). Upstream relies on the same rule: its CPU
 * ShaderData is a stack variable that shader_setup_from_ray() never clears
 * (kernel/geom/shader_data.h:47-134). painterly_svm_collect() reads closures below num_closure
 * and the Fresnel payloads they point to. num_closure and num_closure_left are in the zeroed
 * part, so a previous hit's closures are never counted. test_svm_path.cpp ("a poisoned closure
 * array changes no lobe") checks this on a poisoned ShaderData. */
ccl_device_inline void painterly_svm_shader_data_clear(ccl_private ShaderData *sd)
{
  const size_t header_bytes = size_t(reinterpret_cast<const char *>(sd->closure) -
                                     reinterpret_cast<const char *>(sd));
  std::memset(static_cast<void *>(sd), 0, header_bytes);
}

/* The compact dP of a hit, Cycles' differential_transfer_compact (kernel/util/differential.h:
 * ray_dP + ray_t * ray_dD) with ray_t the distance along the ray, as shader_setup_from_ray gives
 * it (ray_length = t * |d|). Used for the ShaderData of the hit and, by the path, for the origin
 * of the next ray, so a constant-material hit carries the same value. The ray is the one before
 * the hit (painterly_svm_shader_setup). */
ccl_device_inline float painterly_hit_dP(const PainterlyRay &ray,
                                         const PainterlyIntersection &isect)
{
  return differential_transfer_compact(
      ray.dP, make_float3(0.0f), ray.dD, float(isect.t * len(ray.d)));
}

/* The triangle derivatives of a hit, as Cycles' shader_setup_from_ray sets them for a triangle
 * (kernel/geom/shader_data.h:206-213): dPdu and dPdv are the object-space edges v1 - v0 and
 * v2 - v0 mapped to world space (painterly_embree_triangle_dPdudv). They are stored unflipped; the
 * caller negates them with N and Ng inside the back-face block
 * (kernel/geom/shader_data.h:116-126). Returns false when the BVH cannot give them, and the caller
 * then skips the du/dv step. */
ccl_device_inline bool painterly_triangle_dPdudv(PainterlyGlobals kg,
                                                 const PainterlyIntersection &isect,
                                                 ccl_private ShaderData *sd)
{
  double3 dPdu;
  double3 dPdv;
  if (!painterly_embree_triangle_dPdudv(kg->bvh, isect.index, isect.prim, &dPdu, &dPdv)) {
    return false;
  }
#ifdef __DPDU__
  sd->dPdu = make_float3(dPdu);
  sd->dPdv = make_float3(dPdv);
#endif
  return true;
}

/* du and dv are the barycentric differentials of the compact dP (differential_dudv_compact,
 * kernel/util/differential.h:158-167) with Ng as the tangent frame. Run after the back-face flip,
 * as Cycles does (kernel/geom/shader_data.h:128-132). The SVM's attribute, texture coordinate and
 * geometry nodes read them, so a Bump height evaluated at the offset points gets its offsets here.
 */
ccl_device_inline void painterly_triangle_dudv(ccl_private ShaderData *sd)
{
#if defined(__RAY_DIFFERENTIALS__) && defined(__DPDU__)
  differential_dudv_compact(&sd->du, &sd->dv, sd->dPdu, sd->dPdv, sd->dP, sd->Ng);
#endif
}

/* The ShaderData of one painterly hit, as surface_shader_eval() expects it before svm_eval_nodes()
 * (kernel/svm/collect.h:11-23): the shader and its flags, no closure yet, Cycles' closure budget,
 * no random number, no emission. The hit point, the incoming direction and the length of the ray
 * follow. For a triangle hit, object and prim are the global Cycles indices (object = the
 * painterly object index; prim = mesh.tri_offset + isect.prim, the index every corner attribute
 * uses), and the barycentrics are Embree's, which are Cycles' unchanged (painterly/bvh/embree.h,
 * kernel/geom/ triangle.h:23-27). For an analytic hit there is no Cycles object or primitive
 * (decision 6). */
ccl_device void painterly_svm_shader_setup(PainterlyGlobals kg,
                                           const PainterlyRay &ray,
                                           const PainterlyIntersection &isect,
                                           const int cycles_shader,
                                           ccl_private ShaderData *sd)
{
  const KernelGlobals cycles = kg->cycles;

  /* surface_shader_eval()'s preparation (kernel/svm/collect.h:11-23). */
  sd->shader = cycles_shader;
  /* A constant material has no shader (cycles_shader < 0). A ray-trace hit on one still needs its
   * geometry and normal (V1X-N31, raycast.h:149), so it takes no shader flags. */
  sd->flag = cycles_shader >= 0 ? cycles->shaders.fetch(cycles_shader & SHADER_MASK).flags : 0;
  sd->lcg_state = 0;
  sd->num_closure = 0;
  sd->num_closure_left = cycles->data.max_closures;
  sd->closure_emission_background = zero_spectrum();
  sd->closure_transparent_extinction = zero_spectrum();

  /* No motion blur (decision 6). The differentials dP and dI are set below from the ray; du and dv
   * stay zero: painterly has no UV derivatives yet. */
  sd->time = 0.0f;
  sd->ray_P = zero_float3();
  sd->ray_dP = 0.0f;
#ifdef __RAY_DIFFERENTIALS__
  sd->du = differential_zero();
  sd->dv = differential_zero();
#endif
#ifdef __DPDU__
  sd->dPdu = zero_float3();
  sd->dPdv = zero_float3();
#endif

  /* The hit point, the incoming direction (unit length) and the length of the ray (t * |d|). The
   * smallpaint path keeps the binary64 point; the SVM's P is the one Cycles computes from (u, v)
   * (triangle_point_from_uv), for a triangle hit with a scene (B3 card, experiment 017 step 3). */
  const double3 P = ray.o + ray.d * isect.t;
  sd->P = make_float3(P);
  sd->wi = make_float3(normalize(ray.d) * -1.0);
  sd->ray_length = float(isect.t * len(ray.d));
#ifdef __RAY_DIFFERENTIALS__
  /* Cycles' shader_setup_from_ray (kernel/geom/shader_data.h): the hit's compact dP and the
   * incoming dI (differential_incoming_compact). */
  sd->dP = painterly_hit_dP(ray, isect);
  sd->dI = differential_incoming_compact(ray.dD);
#endif

  if (isect.kind == HIT_TRIANGLE) {
    const KernelPainterlyMesh &mesh = kg->meshes[kg->objects[isect.index].mesh];
    sd->object = isect.index;
    /* Global triangle index: every corner attribute is addressed with it (triangle.h:309-314), and
     * the attribute map stores the offset corrected for it (upstream
     * geometry_attributes.cpp:417-421). */
    sd->prim = mesh.tri_offset + isect.prim;
    sd->type = PRIMITIVE_TRIANGLE;
    sd->object_flag = cycles->object_flag.fetch(sd->object);
    sd->u = isect.u;
    sd->v = isect.v;
    float3 P_uv;
    if (kg->bvh && painterly_embree_triangle_point_from_uv(
                       kg->bvh, isect.index, isect.prim, isect.u, isect.v, &P_uv))
    {
      sd->P = P_uv;
    }
    /* The SVM sees Cycles' back-face convention (SPEC §6, "Back faces"): N is the authored shading
     * normal, unflipped, and Ng the geometric normal (BVH, world space). Cycles tests the
     * geometric normal against wi and then negates both (kernel/geom/shader_data.h:116-121). A
     * smooth mesh's shading normal can disagree with Ng near a silhouette, so Ng is not N here. */
    const double3 N = painterly_triangle_shading_normal(kg, isect, ray, false);
    sd->N = make_float3(N);
    sd->Ng = make_float3(normalize(isect.Ng));
    const bool has_dPdudv = painterly_triangle_dPdudv(kg, isect, sd);
    if (dot(sd->Ng, sd->wi) < 0.0f) {
      sd->flag |= SD_BACKFACING;
      sd->Ng = -sd->Ng;
      sd->N = -sd->N;
#ifdef __DPDU__
      sd->dPdu = -sd->dPdu;
      sd->dPdv = -sd->dPdv;
#endif
    }
    if (has_dPdudv) {
      painterly_triangle_dudv(sd);
    }
  }
  else {
    /* Decision 6: an analytic sphere or plane has no Cycles object or primitive. */
    sd->object = OBJECT_NONE;
    sd->prim = PRIM_NONE;
    sd->type = PRIMITIVE_NONE;
    sd->object_flag = 0;
    sd->u = 0.0f;
    sd->v = 0.0f;
    /* The outward normal of the primitive (SPEC §6, "Back faces"). A ray inside the sphere hits
     * its back face, so the same convention as the triangle branch above applies: dot(Ng, wi) < 0
     * sets SD_BACKFACING and negates N and Ng (kernel/geom/shader_data.h:116-121). The SVM then
     * inverts a glass closure's IOR, the collector undoes it (collect.h), and Ng faces wi, so
     * Cycles' valid-reflection correction (bsdf_util.h:399-409, which asserts dot(wi, Ng) >= 0)
     * holds as it does for a triangle back face. */
    const double3 N = painterly_analytic_normal(kg->analytic[isect.index], P);
    sd->N = make_float3(N);
    sd->Ng = make_float3(N);
    if (dot(sd->Ng, sd->wi) < 0.0f) {
      sd->flag |= SD_BACKFACING;
      sd->Ng = -sd->Ng;
      sd->N = -sd->N;
    }
  }
}

CCL_NAMESPACE_END
