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
 * (:289, :293). KernelPainterlyCamera::jitter holds the jitter in image-plane units. */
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
  return PainterlyRay{origin, normalize(cam_point - origin)};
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
 */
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

CCL_NAMESPACE_END
