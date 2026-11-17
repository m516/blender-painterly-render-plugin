/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#pragma once

/* Primary rays for the three camera types (SPEC §7). Every function is a pure function of its
 * arguments: the ray of a pixel depends only on (row, col, pass) and the device scene, so lanes,
 * rows and passes can be evaluated in any order and on any thread.
 *
 * PAINTERLY_CAMERA_SMALLPAINT keeps smallpaint's camcr() expression for expression, so its rays
 * are bit-identical to the oracle (src/app/smallpaint_oracle.cpp). Never "simplify" that
 * arithmetic: a reordered product changes the last bit. */

#include <cmath>
#include <limits>

#include "kernel/util/differential.h"

#include "painterly/kernel/globals.h"
#include "painterly/kernel/sample/sampler.h"
#include "painterly/kernel/smallpaint.h"
#include "painterly/util/math_double3.h"

CCL_NAMESPACE_BEGIN

/* Centre of the raster pixel [i, i + 1) in raster coordinates. This is a mathematical definition,
 * not a tuning value: the ray goes through the middle of the pixel. */
constexpr double PAINTERLY_RASTER_PIXEL_CENTRE = 0.5;

/* Camera-space point Pc on the image plane for the raster point (raster_x, raster_y), SPEC §7:
 * p = raster_to_camera * (raster_x, raster_y, 0, 1), Pc = p.xyz / p.w. The z input is 0 and the w
 * input is 1, so their products are m[2] * 0 and m[3] * 1, which are written as the bare m[3]. */
ccl_device_inline double3 painterly_camera_raster_to_camera(const KernelPainterlyCamera &cam,
                                                            const double raster_x,
                                                            const double raster_y)
{
  const double *m = cam.raster_to_camera;
  const double px = m[0] * raster_x + m[1] * raster_y + m[3];
  const double py = m[4] * raster_x + m[5] * raster_y + m[7];
  const double pz = m[8] * raster_x + m[9] * raster_y + m[11];
  const double pw = m[12] * raster_x + m[13] * raster_y + m[15];
  return make_double3(px / pw, py / pw, pz / pw);
}

/* One axis of the jitter (SPEC §7): rng_signed(seed, purpose, 0, row, col, pass) * jitter, in the
 * units of `jitter`. The caller picks PURPOSE_JITTER_X or PURPOSE_JITTER_Y. */
ccl_device_inline double painterly_camera_jitter_axis(const uint seed,
                                                      const uint purpose,
                                                      const int row,
                                                      const int col,
                                                      const int pass,
                                                      const double jitter)
{
  return painterly_rng_signed(seed, purpose, 0, uint(row), uint(col), uint(pass)) * jitter;
}

/* smallpaint's camcr(x, y) with x = row and y = col (smallpaint_painterly.cpp:171-179), then the
 * image-plane jitter of smallpaint_painterly.cpp:291-292, and d = normalize(cam - o) with o = 0
 * (:289, :293). KernelPainterlyCamera::jitter holds the jitter in image-plane units.
 *
 * SPEC §7: when smallpaint_follows_object is 1 the normalised d_s is mapped to the camera object's
 * frame, d = R(camera_to_world) . M_s->cam . d_s, and the origin is the translation of
 * camera_to_world. M_s->cam is written as its permutation (SPEC §1: (x, y, z) -> (y, -x, z)), not
 * as a matrix product. The normalisation above is unchanged. */
ccl_device_inline PainterlyRay painterly_camera_smallpaint_ray(const KernelPainterlyData &data,
                                                               const int row,
                                                               const int col,
                                                               const int pass,
                                                               const bool jittered)
{
  const KernelPainterlyCamera &cam = data.cam;
  const double w = cam.width;
  const double h = cam.height;
  /* smallpaint_painterly.cpp:174-175. fovx and fovy are float, as in smallpaint, and the explicit
   * float(...) is smallpaint's implicit conversion. It rounds exactly as the implicit one does, so
   * the two values are unchanged. */
  const float fovx = float(SMALLPAINT_PI / 4);
  const float fovy = float((h / w) * fovx);
  const double x = row;
  const double y = col;
  /* smallpaint_painterly.cpp:176-178. tan is taken in double on the float-rounded angle (SPEC §7).
   * The -1.0 is the image plane z = -1: smallpaint's camera looks down -z. */
  double3 cam_point = make_double3(((2 * x - w) / w) * std::tan(double(fovx)),
                                   ((2 * y - h) / h) * std::tan(double(fovy)),
                                   -1.0);
  if (jittered) {
    const uint seed = data.integrator.seed;
    cam_point.x = cam_point.x +
                  painterly_camera_jitter_axis(seed, PURPOSE_JITTER_X, row, col, pass, cam.jitter);
    cam_point.y = cam_point.y +
                  painterly_camera_jitter_axis(seed, PURPOSE_JITTER_Y, row, col, pass, cam.jitter);
  }
  /* smallpaint's ray origin is Vec(0, 0, 0) (smallpaint_painterly.cpp:289). */
  const double3 origin = make_double3(0.0);
  const double3 direction = normalize(cam_point - origin);
  if (!cam.smallpaint_follows_object) {
    return PainterlyRay{origin, direction};
  }
  /* SPEC §1: M_s->cam maps (x_s, y_s, z_s) to (y_s, -x_s, z_s), applied as that permutation. */
  const double3 direction_cam = make_double3(direction.y, -direction.x, direction.z);
  return PainterlyRay{painterly_transform_translation_3x4(cam.camera_to_world),
                      painterly_transform_direction_3x4(cam.camera_to_world, direction_cam)};
}

/* Cycles' differential_scale (intern/cycles/scene/camera.cpp:492, 0.5 * (width / full_width +
 * height / full_height)). Painterly renders the full frame, so the two ratios are 1 and the scale
 * is exactly 1. */
constexpr float PAINTERLY_DIFFERENTIAL_SCALE = 1.0f;

/* Compact ray differentials of the primary ray of pixel (row, col) (Cycles kernel/camera/camera.h:
 * 100-121 for perspective, :150-166 for the stereo-free branch, :228 for orthographic). The steps
 * dx and dy are the camera-space change of one raster pixel, as Cycles' camera.cpp:291-304
 * computes them: transform_perspective of raster (1, 0) and (0, 1) minus the same at raster (0,
 * 0). They are taken at the unjittered pixel, so the differentials do not depend on `jitter`.
 *   Perspective: Dcenter = camera_to_world * Pcamera (unnormalized, at the pixel centre), and the
 *     direction differences dD.dx = normalize(Dcenter + dx) - normalize(Dcenter) (likewise dy)
 * give dD = 0.5 (|dD.dx| + |dD.dy|) * scale. dP = 0. Orthographic: the origin moves by the
 * world-space steps, dP = 0.5 (|dP.dx| + |dP.dy|) * scale, and the direction is constant, dD = 0.
 * The smallpaint camera has none, so it keeps the zero of PainterlyRay. */
ccl_device_inline void painterly_camera_set_differentials(const KernelPainterlyCamera &cam,
                                                          int row,
                                                          int col,
                                                          PainterlyRay *ray)
{
  if (cam.type != PAINTERLY_CAMERA_PERSPECTIVE && cam.type != PAINTERLY_CAMERA_ORTHOGRAPHIC) {
    return;
  }
  const double3 origin_raster = painterly_camera_raster_to_camera(cam, 0.0, 0.0);
  const double3 dx_cam = painterly_camera_raster_to_camera(cam, 1.0, 0.0) - origin_raster;
  const double3 dy_cam = painterly_camera_raster_to_camera(cam, 0.0, 1.0) - origin_raster;
  const double *camera_to_world = cam.camera_to_world;
  const float3 dx_world = make_float3(painterly_transform_direction_3x4(camera_to_world, dx_cam));
  const float3 dy_world = make_float3(painterly_transform_direction_3x4(camera_to_world, dy_cam));

  if (cam.type == PAINTERLY_CAMERA_PERSPECTIVE) {
    const double3 point_cam = painterly_camera_raster_to_camera(
        cam, col + PAINTERLY_RASTER_PIXEL_CENTRE, row + PAINTERLY_RASTER_PIXEL_CENTRE);
    const float3 Dcenter = make_float3(
        painterly_transform_direction_3x4(camera_to_world, point_cam));
    const float3 Dcenter_normalized = normalize(Dcenter);
    differential3 dD;
    dD.dx = normalize(Dcenter + dx_world) - Dcenter_normalized;
    dD.dy = normalize(Dcenter + dy_world) - Dcenter_normalized;
    ray->dP = 0.0f;
    ray->dD = differential_make_compact(dD) * PAINTERLY_DIFFERENTIAL_SCALE;
  }
  else {
    differential3 dP;
    dP.dx = dx_world;
    dP.dy = dy_world;
    ray->dP = differential_make_compact(dP) * PAINTERLY_DIFFERENTIAL_SCALE;
    ray->dD = 0.0f;
  }
}

/* The primary ray of pixel (row, col) for the perspective and orthographic cameras, without its
 * differentials (painterly_camera_set_differentials). The smallpaint camera is handled by
 * painterly_camera_generate_ray. If t_max is not null it receives the ray's parametric limit along
 * the unit direction (SPEC §7 clip, R8, see painterly_camera_generate_ray).
 */
ccl_device_inline PainterlyRay painterly_camera_generate_ray_unset(
    PainterlyGlobals kg, int row, int col, int pass, bool jittered, double *t_max)
{
  const KernelPainterlyData &data = *kg->data;
  const KernelPainterlyCamera &cam = data.cam;

  /* Raster point (col + 0.5 + jx, row + 0.5 + jy). jx and jy are in raster pixels (SPEC §7), and
   * are zero when the ray is not jittered. */
  double jx = 0.0;
  double jy = 0.0;
  if (jittered) {
    const uint seed = data.integrator.seed;
    jx = painterly_camera_jitter_axis(seed, PURPOSE_JITTER_X, row, col, pass, cam.jitter);
    jy = painterly_camera_jitter_axis(seed, PURPOSE_JITTER_Y, row, col, pass, cam.jitter);
  }
  const double raster_x = col + PAINTERLY_RASTER_PIXEL_CENTRE + jx;
  const double raster_y = row + PAINTERLY_RASTER_PIXEL_CENTRE + jy;
  const double3 point_cam = painterly_camera_raster_to_camera(cam, raster_x, raster_y);

  /* camera_to_world is a row-major 3x4 affine [R | t] (types.h): R rotates camera-space
   * directions to world space, and t is the world position of the camera origin. */
  const double *camera_to_world = cam.camera_to_world;
  if (cam.type == PAINTERLY_CAMERA_PERSPECTIVE) {
    /* Pinhole at the camera origin: the ray leaves the origin along normalize(R * normalize(Pc)).
     * The outer normalize keeps the direction unit length when camera_to_world carries a scale. */
    const double3 dir_cam = normalize(point_cam);
    const double3 origin_world = painterly_transform_translation_3x4(camera_to_world);
    const double3 dir_world = normalize(
        painterly_transform_direction_3x4(camera_to_world, dir_cam));
    /* Cycles' camera.h:166-170: the near plane is at distance clip_start * z_inv along the ray,
     * z_inv = 1 / |normalize(Pc).z| (the camera looks down -Z here, +Z in Cycles; the magnitude
     * is what matters). The branch keeps o bit for bit when clip_start is 0 (no -0.0 from o + 0).
     */
    const double z_inv = 1.0 / std::fabs(dir_cam.z);
    double3 origin = origin_world;
    if (cam.clip_start > 0.0) {
      origin = origin_world + dir_world * (cam.clip_start * z_inv);
    }
    if (t_max != nullptr) {
      *t_max = (cam.clip_end - cam.clip_start) * z_inv;
    }
    return PainterlyRay{origin, dir_world};
  }

  /* Orthographic (PAINTERLY_CAMERA_ORTHOGRAPHIC): the ray starts at (Pc.x, Pc.y, -clip_start) on
   * the near plane and points along the camera's forward axis -Z (SPEC §1, Cycles'
   * camera.h:204-207). `0.0 - clip_start` is +0.0 for clip_start = 0, so the origin is
   * bit-identical to the unclipped one. */
  const double3 origin_cam = make_double3(point_cam.x, point_cam.y, 0.0 - cam.clip_start);
  const double3 forward_cam = make_double3(0.0, 0.0, -1.0);
  if (t_max != nullptr) {
    *t_max = cam.clip_end - cam.clip_start;
  }
  return PainterlyRay{painterly_transform_direction_3x4(camera_to_world, origin_cam) +
                          painterly_transform_translation_3x4(camera_to_world),
                      normalize(painterly_transform_direction_3x4(camera_to_world, forward_cam))};
}

/* Primary ray for pixel (row, col) of `pass` (SPEC §7). jittered = false gives the unjittered ray
 * that the object_id buffer uses (painterly_primary_object_id). Directions are unit length.
 *
 * SPEC §7 clip (R8): a perspective or orthographic ray starts on the near plane clip_start and
 * ends at clip_end. If t_max is not null it receives the ray's parametric limit along the unit
 * direction, measured from the (moved) origin: (clip_end - clip_start) * z_inv for perspective and
 * clip_end - clip_start for orthographic (z_inv = 1). The smallpaint camera has no clip, so its
 * limit is +infinity. The limit applies to the camera path: the camera ray and its transparent
 * continuations, which keep the camera's origin-relative distance (integrator/path.h). A
 * non-transparent bounce has no limit.
 *
 * The perspective and orthographic rays carry their compact differentials (painterly_camera_set_
 * differentials). */
ccl_device_inline PainterlyRay painterly_camera_generate_ray(
    PainterlyGlobals kg, int row, int col, int pass, bool jittered, double *t_max = nullptr)
{
  const KernelPainterlyData &data = *kg->data;
  const KernelPainterlyCamera &cam = data.cam;
  if (t_max != nullptr) {
    *t_max = std::numeric_limits<double>::infinity();
  }
  if (cam.type == PAINTERLY_CAMERA_SMALLPAINT) {
    return painterly_camera_smallpaint_ray(data, row, col, pass, jittered);
  }
  PainterlyRay ray = painterly_camera_generate_ray_unset(kg, row, col, pass, jittered, t_max);
  painterly_camera_set_differentials(cam, row, col, &ray);
  return ray;
}

CCL_NAMESPACE_END
