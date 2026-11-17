/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* The Cycles camera that PainterlyCamera::device_update_cycles fills for the Texture Coordinate
 * node (M8-FIX-CAMZ). Blender's camera looks along -z and Cycles' along +z: the camera transform
 * is matrix_world * scale(1, 1, -1) (intern/cycles/blender/camera.cpp:393), so a point in front of
 * the camera has a positive z in Cycles' camera space. The Window output is Cycles' ndc, which
 * maps the viewplane to [0, 1] with the origin at the bottom-left (scene/camera.cpp:236-244), so
 * Window = (x / width, y / height) for the raster point (x, y) with the origin at the bottom-left.
 *
 * Both cameras below use the 4 x 4 raster-to-camera matrix of test_svm_shader_data.cpp
 * (x, y) -> (x / 2 - 1, 1 - y / 2, -1) in Painterly's raster (origin at the top-left), so a
 * raster point is (x_c, 4 - y_c) in Painterly's, and every expected value below is derived by
 * hand: perspective: the pixel of the camera point (1, 2, 4) is the raster point (2.5, 3) of the
 *     bottom-left origin, because (x / 2 - 1) / (-z) = 1 / 4 and 2 / 4 fix the ray, and
 *     Window = (2.5 / 4, 3 / 4) = (0.625, 0.75).
 *   orthographic: the camera point (0.5, 0.5, z) is the raster point (3, 3) for every z, so
 *     Window = (0.75, 0.75) at every depth. */

#include <doctest/doctest.h>

#include "painterly/scene/device_scene.h"
#include "painterly/scene/scene.h"
#include "util/transform.h"

CCL_NAMESPACE_BEGIN

namespace {

const double RASTER_TO_CAMERA_4X4[16] = {
    0.5, 0.0, 0.0, -1.0, 0.0, -0.5, 0.0, 1.0, 0.0, 0.0, 0.0, -1.0, 0.0, 0.0, 0.0, 1.0};
const double IDENTITY_CAMERA_TO_WORLD[12] = {
    1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0};

// The Cycles camera of a 4 x 4 scene: the perspective one when `perspective`, else the
// orthographic.
KernelCamera cycles_camera(const bool perspective, PainterlyDeviceScene &ds)
{
  PainterlyScene scene;
  if (perspective) {
    scene.set_camera_perspective(
        4, 4, RASTER_TO_CAMERA_4X4, IDENTITY_CAMERA_TO_WORLD, PainterlyCameraFit::FIT_HORIZONTAL);
  }
  else {
    scene.set_camera_orthographic(
        4, 4, RASTER_TO_CAMERA_4X4, IDENTITY_CAMERA_TO_WORLD, PainterlyCameraFit::FIT_HORIZONTAL);
  }
  scene.device_update(ds);
  return ds.cycles_globals().data.cam;
}

}  // namespace

TEST_CASE("cycles camera: a point in front of a perspective camera has a positive z")
{
  PainterlyDeviceScene ds;
  const KernelCamera cam = cycles_camera(true, ds);
  CHECK(cam.type == CAMERA_PERSPECTIVE);
  /* The world point (1, 2, -4) is in front of the Blender camera (its z is -4). In Cycles' camera
   * space it is (1, 2, 4): the camera transform flips z (camera.cpp:393). */
  const float3 in_camera = transform_point(&cam.worldtocamera, make_float3(1.0f, 2.0f, -4.0f));
  CHECK(in_camera.x == 1.0f);
  CHECK(in_camera.y == 2.0f);
  CHECK(in_camera.z == 4.0f);
  CHECK(cam.cameratoworld.z.z == -1.0f);
  CHECK(cam.worldtocamera.z.z == -1.0f);
}

TEST_CASE("cycles camera: the Window of a perspective camera is the bottom-left ndc of the ray")
{
  PainterlyDeviceScene ds;
  const KernelCamera cam = cycles_camera(true, ds);
  /* (1, 2, -4) and (2, 4, -8) lie on one ray through the camera centre, so one pixel. */
  const float3 window = transform_perspective(&cam.worldtondc, make_float3(1.0f, 2.0f, -4.0f));
  CHECK(window.x == 0.625f);
  CHECK(window.y == 0.75f);
  CHECK(window.z == 0.0f);
  const float3 same_ray = transform_perspective(&cam.worldtondc, make_float3(2.0f, 4.0f, -8.0f));
  CHECK(same_ray.x == window.x);
  CHECK(same_ray.y == window.y);
  /* rastertocamera takes the bottom-left raster: (2.5, 3) is the camera ray (0.25, 0.5, 1). */
  const float3 ray = transform_perspective(&cam.rastertocamera, make_float3(2.5f, 3.0f, 0.0f));
  CHECK(ray.x == 0.25f);
  CHECK(ray.y == 0.5f);
  CHECK(ray.z == 1.0f);
}

TEST_CASE("cycles camera: the Window of an orthographic camera does not depend on depth")
{
  PainterlyDeviceScene ds;
  const KernelCamera cam = cycles_camera(false, ds);
  CHECK(cam.type == CAMERA_ORTHOGRAPHIC);
  /* The camera point (0.5, 0.5, z) is the raster point (3, 3) at every depth, so Window = (0.75,
   * 0.75): no depth divide (an orthographic projection keeps w = 1). */
  for (const float depth : {1.0f, 4.0f, 100.0f}) {
    const float3 window = transform_perspective(&cam.worldtondc, make_float3(0.5f, 0.5f, depth));
    CHECK(window.x == 0.75f);
    CHECK(window.y == 0.75f);
    CHECK(window.z == 0.0f);
  }
  /* In front (positive z) in Cycles' camera space, so the world point (0.5, 0.5, -4) maps to it.
   */
  const float3 in_camera = transform_point(&cam.worldtocamera, make_float3(0.5f, 0.5f, -4.0f));
  CHECK(in_camera.z == 4.0f);
  /* rastertocamera of the raster point (3, 3) is the camera point (0.5, 0.5, 1). */
  const float3 point = transform_perspective(&cam.rastertocamera, make_float3(3.0f, 3.0f, 0.0f));
  CHECK(point.x == 0.5f);
  CHECK(point.y == 0.5f);
  CHECK(point.z == 1.0f);
}

CCL_NAMESPACE_END
