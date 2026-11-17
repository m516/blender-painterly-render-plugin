/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#pragma once

/* The ray-trace entry points of Cycles' SVM Raycast node (kernel/svm/raycast.h:40-135), built on
 * painterly's BVH (V1X-N31). Cycles' scene_intersect(), scene_intersect_local() and
 * shader_setup_from_ray() come from kernel/bvh/bvh.h and kernel/geom/shader_data.h, which the
 * vendored tree lacks. This header defines them over painterly's data: the Embree triangles
 * (painterly/bvh/embree.h), the analytic primitives (painterly/kernel/geom/analytic.h) and the
 * hit's ShaderData (painterly/kernel/svm/shader_data.h). The types are Cycles' own
 * (kernel/types.h: Ray, Intersection, LocalIntersection, RaySelfPrimitives). The entry points
 * reach painterly's globals through KernelGlobalsCPU::painterly
 * (src/cycles/shim/kernel/device/cpu/globals.h).
 *
 * Conventions of the Intersection record:
 * - A triangle hit has object = the painterly object index, prim = the global triangle index
 *   (mesh.tri_offset + triangle in mesh), and u, v as Embree's barycentrics. Its type is
 *   PRIMITIVE_TRIANGLE, the one Cycles' triangle hits have.
 * - An analytic hit has object = OBJECT_NONE (decision 6: no Cycles object), prim = the index of
 * the analytic primitive in the scene list, and type PRIMITIVE_NONE.
 *
 * Gaps, recorded in the card's table (probe nb31, sections (a)-(d)):
 * - The visibility argument of scene_intersect is ignored. painterly has no per-object visibility,
 *   so raycast.h's "all but shadow opaque" visibility passes every hit.
 * - scene_intersect_local returns at most one hit: the nearest of the local object. max_hits > 1
 *   and lcg_state are not implemented.
 * - Analytic primitives are not objects, so a local search never returns one (Cycles' sphere and
 *   plane are objects).
 * - The ray's differentials are zero (raycast.h gives its ray zero differentials too). A hit's
 *   ShaderData is built from the ray and the intersection as painterly_svm_shader_setup builds it,
 *   so P is ray.P + ray.D * t in double; the Intersection's float t limits the hit point to float.
 * - A Raycast from a shading point with no object (an analytic hit) returns no hit, as raycast.h
 *   checks sd->object first (raycast.h:35). */

#include <algorithm>
#include <cmath>
#include <limits>

#include "kernel/types.h"

#include "painterly/bvh/embree.h"
#include "painterly/kernel/bvh/bvh.h"
#include "painterly/kernel/geom/analytic.h"
#include "painterly/kernel/geom/triangle.h"
#include "painterly/kernel/globals.h"
#include "painterly/kernel/svm/shader_data.h"
#include "painterly/util/math_double3.h"

CCL_NAMESPACE_BEGIN

/* The hits that one search passes over before it gives up: a hit of another object in a local
 * search, or the ray's own primitive (Cycles' self exclusion, raycast.h:52-63). Each pass moves
 * the near limit past the hit. The bound is painterly's own choice, not a Cycles value: a search
 * that passes more hits than this returns a miss. */
inline constexpr int PAINTERLY_RAYTRACE_MAX_SKIPS = 64;

/* The painterly globals behind a Cycles globals object (KernelGlobalsCPU::painterly). Null for a
 * bare globals object, in which every ray-trace entry point misses. */
ccl_device_inline PainterlyGlobals painterly_raytrace_globals(KernelGlobals kg)
{
  return kg ? static_cast<PainterlyGlobals>(kg->painterly) : nullptr;
}

/* The painterly ray of a Cycles ray. Its differentials are zero, as raycast.h gives them. */
ccl_device_inline PainterlyRay painterly_raytrace_ray(const ccl_private Ray *ray)
{
  return PainterlyRay{make_double3(double(ray->P.x), double(ray->P.y), double(ray->P.z)),
                      make_double3(double(ray->D.x), double(ray->D.y), double(ray->D.z))};
}

/* Whether a triangle hit is the ray's own primitive (Cycles' RaySelfPrimitives, types.h:590).
 * An analytic hit is never the self primitive: a shading point with no object does not trace
 * (raycast.h:35). */
ccl_device_inline bool painterly_raytrace_is_self(PainterlyGlobals pg,
                                                  const PainterlyIntersection &hit,
                                                  const ccl_private Ray *ray)
{
  if (hit.kind != HIT_TRIANGLE || ray->self.object == OBJECT_NONE) {
    return false;
  }
  const KernelPainterlyMesh &mesh = pg->meshes[pg->objects[hit.index].mesh];
  return hit.index == ray->self.object && mesh.tri_offset + hit.prim == ray->self.prim;
}

/* The nearest hit of the ray with tmin <= t <= tmax that the search accepts. With object < 0 the
 * search covers the whole scene: the triangles through the BVH, then the analytic primitives, with
 * painterly_scene_intersect's tie rule (a triangle beats an analytic primitive at equal t). With
 * object >= 0 it covers the triangles of that object only, and no analytic primitive. The ray's
 * self primitive is never accepted. A hit that is not accepted moves the near limit past itself:
 * the near limit is a binary32 value, and each pass raises it by at least one binary32 step, the
 * same step painterly_embree_intersect_closest takes past a self hit (embree.cpp). */
ccl_device_inline bool painterly_raytrace_search(PainterlyGlobals pg,
                                                 const PainterlyRay &ray,
                                                 const ccl_private Ray *cray,
                                                 const int object,
                                                 PainterlyIntersection *isect)
{
  *isect = PainterlyIntersection{};
  const double tmax = double(cray->tmax);
  double near = double(cray->tmin);
  for (int pass = 0; pass <= PAINTERLY_RAYTRACE_MAX_SKIPS; pass++) {
    PainterlyIntersection hit;
    bool found = pg->bvh != nullptr &&
                 painterly_embree_intersect_closest(pg->bvh, ray, near, tmax, &hit);
    if (object < 0) {
      for (int i = 0; i < pg->num_analytic; i++) {
        const double t = painterly_analytic_intersect(pg->analytic[i], ray, near);
        if (t > near && t <= tmax && (!found || t < hit.t)) {
          hit = PainterlyIntersection{};
          hit.t = t;
          hit.kind = HIT_ANALYTIC;
          hit.index = i;
          found = true;
        }
      }
    }
    if (!found) {
      return false;
    }

    const bool accepted = hit.kind == HIT_ANALYTIC || ((object < 0 || hit.index == object) &&
                                                       !painterly_raytrace_is_self(pg, hit, cray));
    if (accepted) {
      *isect = hit;
      return true;
    }
    /* Skip it: the next near limit is the binary32 step above the hit, and never below the current
     * limit, so the limit strictly rises. */
    const float previous = float(near);
    const float reported = std::max(float(hit.t), previous);
    near = double(std::nextafter(reported, std::numeric_limits<float>::infinity()));
  }
  return false;
}

/* The world geometric normal of a triangle hit, unnormalized, as
 * painterly_embree_intersect_closest reports it (embree.h: the world Ng, the normal matrix
 * applied, the baked division by det). cross(dPdu, dPdv) = det(A) A^-T (v1 - v0) x (v2 - v0), and
 * the normal matrix of the object is A^-T with det(A^-T) = 1 / det(A), so Ng = cross(dPdu, dPdv) *
 * det(A^-T). */
ccl_device_inline double3 painterly_raytrace_triangle_ng(PainterlyGlobals pg,
                                                         const int object,
                                                         const int prim)
{
  double3 dPdu, dPdv;
  if (pg->bvh == nullptr || !painterly_embree_triangle_dPdudv(pg->bvh, object, prim, &dPdu, &dPdv))
  {
    return make_double3(0.0, 0.0, 0.0);
  }
  const double *m = pg->objects[object].normal_to_world;
  const double det = m[0] * (m[4] * m[8] - m[5] * m[7]) - m[1] * (m[3] * m[8] - m[5] * m[6]) +
                     m[2] * (m[3] * m[7] - m[4] * m[6]);
  return cross(dPdu, dPdv) * det;
}

/* The painterly hit of a Cycles Intersection (the inverse of painterly_raytrace_store). */
ccl_device_inline PainterlyIntersection
painterly_raytrace_hit(PainterlyGlobals pg, const ccl_private Intersection *isect)
{
  PainterlyIntersection hit;
  hit.t = double(isect->t);
  if (isect->object != OBJECT_NONE) {
    const KernelPainterlyMesh &mesh = pg->meshes[pg->objects[isect->object].mesh];
    hit.kind = HIT_TRIANGLE;
    hit.index = isect->object;
    hit.prim = isect->prim - mesh.tri_offset;
    hit.u = isect->u;
    hit.v = isect->v;
    hit.Ng = painterly_raytrace_triangle_ng(pg, hit.index, hit.prim);
  }
  else {
    hit.kind = HIT_ANALYTIC;
    hit.index = isect->prim;
  }
  return hit;
}

/* Writes a painterly hit as a Cycles Intersection (the layout is in the header comment). */
ccl_device_inline void painterly_raytrace_store(PainterlyGlobals pg,
                                                const PainterlyIntersection &hit,
                                                ccl_private Intersection *isect)
{
  isect->t = float(hit.t);
  if (hit.kind == HIT_TRIANGLE) {
    const KernelPainterlyMesh &mesh = pg->meshes[pg->objects[hit.index].mesh];
    isect->u = hit.u;
    isect->v = hit.v;
    isect->prim = mesh.tri_offset + hit.prim;
    isect->object = hit.index;
    isect->type = PRIMITIVE_TRIANGLE;
  }
  else {
    isect->u = 0.0f;
    isect->v = 0.0f;
    isect->prim = hit.index;
    isect->object = OBJECT_NONE;
    isect->type = PRIMITIVE_NONE;
  }
}

/* Cycles' scene_intersect (kernel/bvh/bvh.h): the nearest hit of the whole scene in [tmin, tmax]
 * of the ray, except the ray's self primitive. The visibility argument is ignored (header
 * comment). */
ccl_device_inline bool scene_intersect(KernelGlobals kg,
                                       const ccl_private Ray *ray,
                                       const uint visibility,
                                       ccl_private Intersection *isect)
{
  (void)visibility;
  PainterlyGlobals pg = painterly_raytrace_globals(kg);
  PainterlyIntersection hit;
  if (!pg || !painterly_raytrace_search(pg, painterly_raytrace_ray(ray), ray, -1, &hit)) {
    return false;
  }
  painterly_raytrace_store(pg, hit, isect);
  return true;
}

/* Cycles' scene_intersect_local (kernel/bvh/bvh.h): the nearest hit of one object in [tmin, tmax]
 * of the ray, except the ray's self primitive. It returns at most one hit (header comment). */
ccl_device_inline bool scene_intersect_local(KernelGlobals kg,
                                             const ccl_private Ray *ray,
                                             ccl_private LocalIntersection *local_isect,
                                             const int local_object,
                                             ccl_private uint *lcg_state,
                                             const int max_hits)
{
  (void)lcg_state;
  local_isect->num_hits = 0;
  PainterlyGlobals pg = painterly_raytrace_globals(kg);
  PainterlyIntersection hit;
  if (!pg || max_hits < 1 ||
      !painterly_raytrace_search(pg, painterly_raytrace_ray(ray), ray, local_object, &hit))
  {
    return false;
  }
  painterly_raytrace_store(pg, hit, &local_isect->hits[0]);
  local_isect->Ng[0] = make_float3(hit.Ng);
  local_isect->num_hits = 1;
  return true;
}

/* Cycles' shader_setup_from_ray (kernel/geom/shader_data.h): the ShaderData of the hit, built with
 * painterly_svm_shader_setup from the hit's material. The ray is the one that made the hit. */
ccl_device_inline void shader_setup_from_ray(KernelGlobals kg,
                                             ccl_private ShaderData *sd,
                                             const ccl_private Ray *ray,
                                             const ccl_private Intersection *isect)
{
  PainterlyGlobals pg = painterly_raytrace_globals(kg);
  const PainterlyRay painterly_ray = painterly_raytrace_ray(ray);
  const PainterlyIntersection hit = painterly_raytrace_hit(pg, isect);
  const int material_index = hit.kind == HIT_TRIANGLE ? painterly_triangle_material(pg, hit) :
                                                        pg->analytic[hit.index].material;
  painterly_svm_shader_data_clear(sd);
  painterly_svm_shader_setup(
      pg, painterly_ray, hit, pg->materials[material_index].cycles_shader, sd);
  /* Cycles' shader_setup_from_ray sets ray_length to the intersection's t
   * (kernel/geom/shader_data.h:59), parametric along a direction that raycast.h does not normalize
   * (raycast.h:56-61), so the Raycast's Hit Distance is t. painterly_svm_shader_setup gives t |D|
   * (painterly/kernel/svm/shader_data.h), which differs when |D| != 1. */
  sd->ray_length = isect->t;
}

CCL_NAMESPACE_END
