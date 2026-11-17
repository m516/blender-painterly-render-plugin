/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

// Tests of the compact ray differentials (V1X-BUMP, Cycles' kernel/util/differential.h): the
// camera's dD and dP (painterly/kernel/camera/camera.h), the hit's dP (painterly_hit_dP, the
// transfer of shader_data.h), and the bounce's widening (painterly_widen_dD, path.h). The camera
// fixture is a 200 x 200 pinhole with raster_to_camera mapping raster (X, Y) to
// (X / 100 - 1, 1 - Y / 100, -1) and an identity camera_to_world, so every step of a pixel is
// known exactly: dx_cam = (2/200, 0, 0) = (0.01, 0, 0) and dy_cam = (0, -0.01, 0).
//
// Float32 tolerances. The differentials are float, as in Cycles. The one tolerance below is the
// error of a difference of two normalized vectors, which is the only inexact operation: each
// normalize has an error of at most one float32 ulp of a unit vector (2^-23 in each component),
// and the difference is about 5e-3 in magnitude, so the absolute error is below 4 * 2^-23 < 1e-6.
// Every other comparison is exact, because the same float operations run in the same order.

#include <doctest/doctest.h>

#include <cmath>
#include <cstring>
#include <memory>

#include "painterly/bvh/embree.h"
#include "painterly/kernel/camera/camera.h"
#include "painterly/kernel/integrator/path.h"
#include "painterly/kernel/svm/shader_data.h"

CCL_NAMESPACE_BEGIN

namespace {

// Side of the pinhole fixture, in raster pixels.
constexpr int DIFF_SIDE = 200;
// The float32 bound of the differential of the centre pixel (see the header comment).
constexpr double DIFF_FLOAT_ABS_BOUND = 1e-6;

KernelPainterlyData pinhole_data(const int type)
{
  // raster_to_camera: (X, Y, 0, 1) -> (X / 100 - 1, 1 - Y / 100, -1, 1), row-major 4x4.
  const double inv_half = 2.0 / DIFF_SIDE;
  const double raster_to_camera[4][4] = {
      {inv_half, 0.0, 0.0, -1.0},
      {0.0, -inv_half, 0.0, 1.0},
      {0.0, 0.0, 0.0, -1.0},
      {0.0, 0.0, 0.0, 1.0},
  };
  // Identity camera_to_world, row-major 3x4.
  const double camera_to_world[3][4] = {
      {1.0, 0.0, 0.0, 0.0},
      {0.0, 1.0, 0.0, 0.0},
      {0.0, 0.0, 1.0, 0.0},
  };
  KernelPainterlyData data{};
  data.cam.type = type;
  data.cam.width = DIFF_SIDE;
  data.cam.height = DIFF_SIDE;
  data.cam.jitter = 0.0;
  data.integrator.seed = 7;
  std::memcpy(data.cam.raster_to_camera, raster_to_camera, sizeof(raster_to_camera));
  std::memcpy(data.cam.camera_to_world, camera_to_world, sizeof(camera_to_world));
  return data;
}

double len3(const double x, const double y, const double z)
{
  return std::sqrt(x * x + y * y + z * z);
}

}  // namespace

TEST_CASE("perspective camera dD of the centre pixel equals the hand value")
{
  KernelPainterlyData data = pinhole_data(PAINTERLY_CAMERA_PERSPECTIVE);
  PainterlyGlobalsCPU kg;
  kg.data = &data;

  // Pixel (row, col) = (100, 100): its centre is raster (100.5, 100.5), so Pc = (0.005, -0.005,
  // -1) and, with the identity camera_to_world, Dcenter = Pc. The steps are dx = (0.01, 0, 0) and
  // dy = (0, -0.01, 0). dD.dx = normalize(Dc + dx) - normalize(Dc), and dD = 0.5 (|dD.dx| +
  // |dD.dy|), with the scale 1 of PAINTERLY_DIFFERENTIAL_SCALE (scene/camera.cpp:492).
  const double Dc[3] = {0.005, -0.005, -1.0};
  const double dx[3] = {2.0 / DIFF_SIDE, 0.0, 0.0};
  const double dy[3] = {0.0, -2.0 / DIFF_SIDE, 0.0};
  const double n = len3(Dc[0], Dc[1], Dc[2]);
  const double Dn[3] = {Dc[0] / n, Dc[1] / n, Dc[2] / n};
  const double m_x = len3(Dc[0] + dx[0], Dc[1] + dx[1], Dc[2] + dx[2]);
  const double m_y = len3(Dc[0] + dy[0], Dc[1] + dy[1], Dc[2] + dy[2]);
  const double ddx[3] = {
      (Dc[0] + dx[0]) / m_x - Dn[0], (Dc[1] + dx[1]) / m_x - Dn[1], (Dc[2] + dx[2]) / m_x - Dn[2]};
  const double ddy[3] = {
      (Dc[0] + dy[0]) / m_y - Dn[0], (Dc[1] + dy[1]) / m_y - Dn[1], (Dc[2] + dy[2]) / m_y - Dn[2]};
  const double expected = 0.5 * (len3(ddx[0], ddx[1], ddx[2]) + len3(ddy[0], ddy[1], ddy[2]));

  const PainterlyRay ray = painterly_camera_generate_ray(&kg, 100, 100, 0, false);
  CHECK(std::fabs(double(ray.dD) - expected) <= DIFF_FLOAT_ABS_BOUND);
  CHECK(ray.dD > 0.0f);
  CHECK(ray.dP == 0.0f);
}

TEST_CASE("perspective dD is independent of jitter")
{
  KernelPainterlyData data = pinhole_data(PAINTERLY_CAMERA_PERSPECTIVE);
  data.cam.jitter = 0.25;
  PainterlyGlobalsCPU kg;
  kg.data = &data;
  for (int row = 0; row < DIFF_SIDE; row += 37) {
    for (int col = 0; col < DIFF_SIDE; col += 41) {
      const PainterlyRay plain = painterly_camera_generate_ray(&kg, row, col, 3, false);
      const PainterlyRay jittered = painterly_camera_generate_ray(&kg, row, col, 3, true);
      // Both rays take the differentials of the unjittered pixel: the same float operations, so
      // the values are bitwise equal.
      CHECK(plain.dD == jittered.dD);
      CHECK(plain.dP == jittered.dP);
    }
  }
}

TEST_CASE("orthographic camera dP is the average of the pixel steps, dD is zero")
{
  KernelPainterlyData data = pinhole_data(PAINTERLY_CAMERA_ORTHOGRAPHIC);
  PainterlyGlobalsCPU kg;
  kg.data = &data;
  const PainterlyRay ray = painterly_camera_generate_ray(&kg, 10, 20, 0, false);
  // |dx| = |dy| = 2/200 in camera space, and the identity rotation keeps them; the compact form is
  // 0.5 (|dP.dx| + |dP.dy|) = 0.01 exactly, since the sum doubles one float value.
  CHECK(ray.dP == float(2.0 / DIFF_SIDE));
  CHECK(ray.dD == 0.0f);
}

TEST_CASE("smallpaint camera has zero differentials")
{
  KernelPainterlyData data = pinhole_data(PAINTERLY_CAMERA_SMALLPAINT);
  PainterlyGlobalsCPU kg;
  kg.data = &data;
  const PainterlyRay ray = painterly_camera_generate_ray(&kg, 5, 6, 1, true);
  CHECK(ray.dP == 0.0f);
  CHECK(ray.dD == 0.0f);
}

TEST_CASE("the hit's dP is ray dP + t * dD, the Cycles transfer")
{
  // A fronto-parallel plane at distance 5.5 along a unit ray: dP = 0 + 5.5 * dD, the same float
  // operations as differential_transfer_compact, so equality is exact.
  PainterlyRay ray{make_double3(0.0, 0.0, 0.0), make_double3(0.0, 0.0, -1.0)};
  ray.dD = 0.0125f;
  PainterlyIntersection isect;
  isect.t = 5.5;
  CHECK(painterly_hit_dP(ray, isect) == 5.5f * 0.0125f);

  // A nonzero origin spread adds to it.
  ray.dP = 0.25f;
  CHECK(painterly_hit_dP(ray, isect) == 0.25f + 5.5f * 0.0125f);
}

TEST_CASE("bsdf_widen_dD: roughness 0 keeps dD, roughness squared 0.25 widens to 0.5")
{
  // Cycles' bsdf_widen_dD (kernel/closure/bsdf.h:77-87) with differential_widen_scale 1.
  CHECK(painterly_widen_dD(0.125f, 0.0f) == 0.125f);
  CHECK(painterly_widen_dD(0.125f, -0.0f) == 0.125f);
  // sqrt(0.25) is exactly 0.5 in float32, so the widened value is exact.
  CHECK(painterly_widen_dD(0.125f, 0.25f) == 0.5f);
  // A wider incoming dD is kept.
  CHECK(painterly_widen_dD(0.75f, 0.25f) == 0.75f);
  CHECK(PAINTERLY_DIFFERENTIAL_WIDEN_SCALE == 1.0f);
}

CCL_NAMESPACE_END

CCL_NAMESPACE_BEGIN

// The triangle derivatives of shader_setup (Cycles' triangle_dPdudv,
// kernel/geom/triangle.h:244-260, mapped by object_dir_transform). A triangle (0,0,0), (1,0,0),
// (0,1,0) under object_to_world = 2 I: dPdu = 2 (v1 - v0) = (2, 0, 0) and dPdv = 2 (v2 - v0) = (0,
// 2, 0) exactly, since every product is a power of two. A translation must not move them (a
// direction, no translation part).
TEST_CASE("triangle dPdu and dPdv are the scaled edges, with no translation")
{
  const float vertices[9] = {0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f};
  const uint32_t triangles[3] = {0, 1, 2};
  PainterlyEmbreeMeshInput mesh{vertices, 3, triangles, 1};
  const float object_to_world[12] = {
      2.0f, 0.0f, 0.0f, 7.0f, 0.0f, 2.0f, 0.0f, -3.0f, 0.0f, 0.0f, 2.0f, 5.0f};
  PainterlyEmbreeObjectInput object{0, object_to_world};
  std::unique_ptr<PainterlyEmbreeScene, void (*)(PainterlyEmbreeScene *)> scene(
      painterly_embree_scene_create(&mesh, 1, &object, 1), painterly_embree_scene_free);

  double3 dPdu;
  double3 dPdv;
  REQUIRE(painterly_embree_triangle_dPdudv(scene.get(), 0, 0, &dPdu, &dPdv));
  CHECK(dPdu.x == 2.0);
  CHECK(dPdu.y == 0.0);
  CHECK(dPdu.z == 0.0);
  CHECK(dPdv.x == 0.0);
  CHECK(dPdv.y == 2.0);
  CHECK(dPdv.z == 0.0);

  // A prim or object that names no triangle gives false and zero derivatives.
  REQUIRE_FALSE(painterly_embree_triangle_dPdudv(scene.get(), 0, 1, &dPdu, &dPdv));
  CHECK(dPdu.x == 0.0);
  CHECK(dPdv.y == 0.0);
}

CCL_NAMESPACE_END
