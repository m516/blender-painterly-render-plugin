/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

// Tests of the Raycast shim (painterly/kernel/bvh/raytrace_shim.h, V1X-N31): Cycles'
// scene_intersect, scene_intersect_local and shader_setup_from_ray over painterly's Embree BVH.
// The scenes are triangles with identity or integer-translation transforms, and the rays are
// axis-aligned, so every hit is known in closed form and every comparison is exact: the refined t
// is computed in binary64 from the corners (painterly/bvh/embree.cpp refine_triangle_t), and the
// normals are (0, 0, 1) with no rounding. No tolerance is used.

#include <doctest/doctest.h>

#include "painterly/kernel/bvh/raytrace_shim.h"
#include "painterly/kernel/svm/shader_data.h"
#include "painterly/scene/device_scene.h"
#include "painterly/scene/scene.h"
#include "painterly/util/math_double3.h"

#include <cstdint>
#include <vector>

CCL_NAMESPACE_BEGIN

namespace {

// One unit right triangle in the plane z = 0, facing +z (its geometric normal is (0, 0, 1)).
const std::vector<float> TRIANGLE_VERTICES = {
    0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f};
const std::vector<uint32_t> TRIANGLE_INDICES = {0, 1, 2};
// Row-major 3x4 affine transforms (painterly/bvh/embree.h): the last column is the translation.
const float IDENTITY_3X4[12] = {
    1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f};
const float TRANSLATE_Z_2[12] = {
    1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f, 2.0f};

// The plane at z = 0 (object 0) alone.
void build_single_plane(PainterlyDeviceScene &ds)
{
  PainterlyScene scene;
  KernelPainterlyLobe lobe{};
  lobe.kind = LOBE_DIFFUSE;
  lobe.weight = make_double3(1.0);
  const int material = scene.add_material({lobe}, make_double3(0.0));
  const int mesh = scene.add_mesh(TRIANGLE_VERTICES, TRIANGLE_INDICES, {material}, {}, {}, {});
  scene.add_object(mesh, IDENTITY_3X4, -1);
  scene.device_update(ds);
}

// A plane at z = 2 (object 0, the nearer one) in front of the plane at z = 0 (object 1).
void build_two_planes(PainterlyDeviceScene &ds)
{
  PainterlyScene scene;
  KernelPainterlyLobe lobe{};
  lobe.kind = LOBE_DIFFUSE;
  lobe.weight = make_double3(1.0);
  const int material = scene.add_material({lobe}, make_double3(0.0));
  const int mesh = scene.add_mesh(TRIANGLE_VERTICES, TRIANGLE_INDICES, {material}, {}, {}, {});
  scene.add_object(mesh, TRANSLATE_Z_2, -1);
  scene.add_object(mesh, IDENTITY_3X4, -1);
  scene.device_update(ds);
}

// A Cycles ray with no self primitive, from (x, y, z) along d, with tmin 0 and tmax 1000.
Ray make_ray(const float3 P, const float3 D)
{
  Ray ray{};
  ray.P = P;
  ray.D = D;
  ray.tmin = 0.0f;
  ray.tmax = 1000.0f;
  ray.self.object = OBJECT_NONE;
  ray.self.prim = PRIM_NONE;
  ray.self.light_object = OBJECT_NONE;
  ray.self.light_prim = PRIM_NONE;
  return ray;
}

// The ray from (0.25, 0.25, 8) straight down, which crosses z = 2 and z = 0 at (0.25, 0.25).
Ray down_ray()
{
  return make_ray(make_float3(0.25f, 0.25f, 8.0f), make_float3(0.0f, 0.0f, -1.0f));
}

}  // namespace

TEST_CASE("the Raycast shim: a plane in front gives t, object and normal, and a miss is a miss")
{
  PainterlyDeviceScene ds;
  build_single_plane(ds);
  const KernelGlobalsCPU &globals = ds.cycles_globals();
  const KernelGlobals kg = &globals;

  Ray ray = down_ray();
  Intersection isect{};
  REQUIRE(scene_intersect(kg, &ray, PATH_RAY_VISIBILITY_ALL, &isect));
  CHECK(isect.t == 8.0f);
  CHECK(isect.object == 0);
  CHECK(isect.prim == 0);
  CHECK(isect.type == PRIMITIVE_TRIANGLE);

  // shader_setup_from_ray gives the hit's ShaderData: its object, its ray length (t |D| = 8) and
  // its shading normal, the geometric normal (0, 0, 1) of the flat triangle.
  ShaderData hit_sd = {};
  shader_setup_from_ray(kg, &hit_sd, &ray, &isect);
  CHECK(hit_sd.object == 0);
  CHECK(hit_sd.ray_length == 8.0f);
  CHECK(hit_sd.N.x == 0.0f);
  CHECK(hit_sd.N.y == 0.0f);
  CHECK(hit_sd.N.z == 1.0f);

  // Upward from the same point, the plane is behind the ray: a miss.
  Ray up = make_ray(make_float3(0.25f, 0.25f, 8.0f), make_float3(0.0f, 0.0f, 1.0f));
  Intersection missed{};
  CHECK_FALSE(scene_intersect(kg, &up, PATH_RAY_VISIBILITY_ALL, &missed));

  // A direction of length 2, which raycast.h does not normalize: t is parametric, 4, and the hit's
  // ray_length is that t, as Cycles' shader_setup_from_ray sets it (kernel/geom/shader_data.h:59),
  // not t |D| = 8.
  Ray twice = make_ray(make_float3(0.25f, 0.25f, 8.0f), make_float3(0.0f, 0.0f, -2.0f));
  Intersection twice_isect{};
  REQUIRE(scene_intersect(kg, &twice, PATH_RAY_VISIBILITY_ALL, &twice_isect));
  CHECK(twice_isect.t == 4.0f);
  ShaderData twice_sd = {};
  shader_setup_from_ray(kg, &twice_sd, &twice, &twice_isect);
  CHECK(twice_sd.ray_length == 4.0f);
}

TEST_CASE("the Raycast shim: the nearest hit of the scene, then the nearest hit of one object")
{
  PainterlyDeviceScene ds;
  build_two_planes(ds);
  const KernelGlobalsCPU &globals = ds.cycles_globals();
  const KernelGlobals kg = &globals;

  // The whole scene returns the nearer plane, object 0 at z = 2: t = 6.
  Ray ray = down_ray();
  Intersection isect{};
  REQUIRE(scene_intersect(kg, &ray, PATH_RAY_VISIBILITY_ALL, &isect));
  CHECK(isect.t == 6.0f);
  CHECK(isect.object == 0);

  // A local search for the farther object passes over the nearer plane's hit and returns object 1
  // at z = 0: t = 8, with its normal (0, 0, 1) in the local hit.
  LocalIntersection local{};
  REQUIRE(scene_intersect_local(kg, &ray, &local, 1, nullptr, 1));
  CHECK(local.num_hits == 1);
  CHECK(local.hits[0].t == 8.0f);
  CHECK(local.hits[0].object == 1);
  CHECK(local.Ng[0].x == 0.0f);
  CHECK(local.Ng[0].y == 0.0f);
  CHECK(local.Ng[0].z == 1.0f);

  // A local search for the nearer object returns its own hit at t = 6.
  LocalIntersection near_local{};
  REQUIRE(scene_intersect_local(kg, &ray, &near_local, 0, nullptr, 1));
  CHECK(near_local.hits[0].t == 6.0f);
  CHECK(near_local.hits[0].object == 0);

  // An object with no hit along the ray: every hit is passed over, and the search misses.
  LocalIntersection none{};
  none.num_hits = 5;
  CHECK_FALSE(scene_intersect_local(kg, &ray, &none, 7, nullptr, 1));
  CHECK(none.num_hits == 0);
}

TEST_CASE("the Raycast shim: the ray's own primitive is passed over")
{
  PainterlyDeviceScene ds;
  build_two_planes(ds);
  const KernelGlobalsCPU &globals = ds.cycles_globals();
  const KernelGlobals kg = &globals;

  // The ray starts on object 0's triangle (global prim 0), so that hit at t = 6 is excluded and
  // the plane at z = 0 is the hit: object 1, t = 8.
  Ray ray = down_ray();
  ray.self.object = 0;
  ray.self.prim = 0;
  Intersection isect{};
  REQUIRE(scene_intersect(kg, &ray, PATH_RAY_VISIBILITY_ALL, &isect));
  CHECK(isect.t == 8.0f);
  CHECK(isect.object == 1);
}

CCL_NAMESPACE_END
