/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#pragma once

/* The ShaderData of one painterly hit (M6b B3, BRIEF.md section 1, decision 6). Cycles builds it
 * in shader_setup_from_ray() (kernel/geom/shader_data.h:47-134, upstream only); painterly writes
 * the fields that the vendored node and closure code reads, and nothing else. The Cycles arrays
 * that the setup and the nodes read come through kg->cycles (painterly/kernel/globals.h). */

#include "kernel/globals.h"
#include "kernel/types.h"
#include "kernel/util/differential.h"

#include "painterly/kernel/geom/analytic.h"
#include "painterly/kernel/geom/triangle.h"
#include "painterly/kernel/globals.h"
#include "painterly/util/math_double3.h"

CCL_NAMESPACE_BEGIN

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
  sd->flag = cycles->shaders.fetch(cycles_shader & SHADER_MASK).flags;
  sd->lcg_state = 0;
  sd->num_closure = 0;
  sd->num_closure_left = cycles->data.max_closures;
  sd->closure_emission_background = zero_spectrum();
  sd->closure_transparent_extinction = zero_spectrum();

  /* Painterly has no ray differentials and no motion blur (decision 6). */
  sd->time = 0.0f;
  sd->ray_P = zero_float3();
  sd->ray_dP = 0.0f;
#ifdef __RAY_DIFFERENTIALS__
  sd->dP = 0.0f;
  sd->dI = 0.0f;
  sd->du = differential_zero();
  sd->dv = differential_zero();
#endif
#ifdef __DPDU__
  sd->dPdu = zero_float3();
  sd->dPdv = zero_float3();
#endif

  /* The hit point, the incoming direction (unit length) and the length of the ray (t * |d|). */
  const double3 P = ray.o + ray.d * isect.t;
  sd->P = make_float3(P);
  sd->wi = make_float3(normalize(ray.d) * -1.0);
  sd->ray_length = float(isect.t * len(ray.d));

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
    /* The authored normal, unflipped: SD_BACKFACING stays clear, so the glass lobe sees the IOR
     * Cycles inverts on back faces (collect.h:17-23, SPEC §6). */
    const double3 N = painterly_triangle_shading_normal(kg, isect, ray, false);
    sd->N = make_float3(N);
    sd->Ng = make_float3(N);
  }
  else {
    /* Decision 6: an analytic sphere or plane has no Cycles object or primitive. */
    sd->object = OBJECT_NONE;
    sd->prim = PRIM_NONE;
    sd->type = PRIMITIVE_NONE;
    sd->object_flag = 0;
    sd->u = 0.0f;
    sd->v = 0.0f;
    const double3 N = painterly_analytic_normal(kg->analytic[isect.index], P);
    sd->N = make_float3(N);
    sd->Ng = make_float3(N);
  }
}

CCL_NAMESPACE_END
