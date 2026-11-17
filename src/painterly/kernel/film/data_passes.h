/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#pragma once

/* The data passes of one pixel (V1X-PASSES, docs/tasks/V1X/PASSES-render-passes.md): Depth,
 * Position, Normal, Diffuse Color, Emission and Material Index, the counterparts of Cycles'
 * film_write_data_passes (kernel/film/data_passes.h:53-127) and of its directly visible emission
 * (kernel/film/light_passes.h:429-432). They are taken from the unjittered primary hit, the ray of
 * the object_id buffer (painterly_primary_object_id), so they never depend on the pass or on K and
 * never touch the combined sums. The function is a pure function of its arguments. */

#include <cstdint>

#include "painterly/kernel/integrator/path.h"

CCL_NAMESPACE_BEGIN

/* The material index of a miss: core material indices are >= 0. */
constexpr int32_t PAINTERLY_MATERIAL_INDEX_MISS = -1;

/* The data passes of one pixel. A miss leaves every value 0 and material_index
 * PAINTERLY_MATERIAL_INDEX_MISS; a depth of 0 is how Cycles' depth buffer marks a miss too
 * (kernel/film/read.h:116). */
struct PainterlyDataPassSample {
  /* Cycles' camera_z_depth (kernel/camera/camera.h:549-558): the distance along the camera's
   * forward axis for perspective and orthographic cameras, and the distance to the ray origin for
   * the smallpaint camera (Cycles' branch for the other camera types). */
  double depth;
  double3 position;      /* World-space hit point P. */
  double3 normal;        /* The shading normal painterly_trace_pixel uses at depth 0 (SPEC §6). */
  double3 diffuse_color; /* Sum of the weights of the hit's LOBE_DIFFUSE lobes. */
  /* 0.0 + E * emission_gain per channel, with the spot falloff applied: the emission term a
   * directly seen hit gives the combined sums (painterly_trace_pixel, SPEC §6). */
  double3 emission;
  int32_t material_index; /* Core material index of the hit. */
};

/* The data passes of pixel (row, col), from its unjittered primary ray. Each value is computed
 * with the same calls, in the same order, as painterly_trace_pixel's depth 0, so the normal and
 * emission are exactly the ones the beauty path sees on that ray. */
ccl_device PainterlyDataPassSample painterly_primary_data_passes(PainterlyGlobals kg,
                                                                 int row,
                                                                 int col)
{
  const KernelPainterlyIntegrator &p = kg->data->integrator;
  const KernelPainterlyCamera &cam = kg->data->cam;
  const double3 no_value = make_double3(0.0);
  PainterlyDataPassSample sample{
      0.0, no_value, no_value, no_value, no_value, PAINTERLY_MATERIAL_INDEX_MISS};

  /* The unjittered ray does not depend on the pass, so pass 0 is used (as for object_id). */
  double t_max = 0.0;
  const PainterlyRay ray = painterly_camera_generate_ray(kg, row, col, 0, false, &t_max);
  PainterlyIntersection isect;
  if (!painterly_scene_intersect(kg, ray, &isect, t_max)) {
    return sample;
  }

  const bool triangle = isect.kind == HIT_TRIANGLE;
  const KernelPainterlyAnalytic *prim = triangle ? nullptr : &kg->analytic[isect.index];
  const double3 P = ray.o + ray.d * isect.t;
  const double3 N = triangle ?
                        painterly_triangle_shading_normal(kg, isect, ray, p.two_sided != 0) :
                        painterly_analytic_normal(*prim, P);
  const int material_index = triangle ? painterly_triangle_material(kg, isect) : prim->material;
  const KernelPainterlyMaterial &mat = kg->materials[material_index];
  ShaderData sd;
  PainterlySvmMaterial svm;
  /* The first hit of a camera ray, so its node graph sees the camera's path state (R2). */
  const PainterlyPathState camera = painterly_path_state_camera();
  const PainterlyHitMaterial hit = painterly_hit_material(kg, ray, isect, mat, &sd, &svm, &camera);

  double3 E = hit.emission;
  if (prim != nullptr && prim->spot.enabled) {
    E = E * painterly_spot_attenuation(prim->spot, N);
  }

  double3 diffuse_color = no_value;
  for (int i = 0; i < hit.num_lobes; i++) {
    if (hit.lobes[i].kind == LOBE_DIFFUSE) {
      diffuse_color = diffuse_color + hit.lobes[i].weight;
    }
  }

  if (cam.type == PAINTERLY_CAMERA_SMALLPAINT) {
    sample.depth = len(P - ray.o);
  }
  else {
    /* camera_to_world = [R | t] is rigid (the add-on divides the scale out), and the camera looks
     * along -Z (types.h), so the camera-space depth is the projection on R * (0, 0, -1). */
    const double3 forward = normalize(
        painterly_transform_direction_3x4(cam.camera_to_world, make_double3(0.0, 0.0, -1.0)));
    sample.depth = dot(P - painterly_transform_translation_3x4(cam.camera_to_world), forward);
  }
  sample.position = P;
  sample.normal = N;
  sample.diffuse_color = diffuse_color;
  sample.emission = painterly_emission_term(E, p.emission_gain);
  sample.material_index = material_index;
  return sample;
}

CCL_NAMESPACE_END
