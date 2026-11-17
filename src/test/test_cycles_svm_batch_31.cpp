/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* V1X-NODES batch 31: NODE_RAYCAST (kernel/svm/svm.h:575-580, kernel/svm/raycast.h:105-191), run
 * by the generated svm_eval_nodes() over a painterly device scene, so the vendored svm_raycast()
 * traces painterly's Embree BVH through painterly/kernel/bvh/raytrace_shim.h.
 *
 * The scene is the shim test's two unit right triangles facing +z (test_cycles_raytrace_shim.cpp):
 * object 0 at z = 2 and object 1 at z = 0, one mesh, so the triangle of either is global triangle
 * 0. The rays are axis-aligned and every coordinate is dyadic, so each expected output is exact:
 * the hit distance is the parametric t, a difference of z values over |D|; the hit position is the
 * start plus D times t (raycast.h:148); the hit normal is (0, 0, 1), or (0, 0, -1) for a back face
 * seen from below (Cycles negates N on a back face, kernel/geom/shader_data.h). On a miss, Hit
 * Distance is the Length and the position and normal are zero (raycast.h:119-125). Every
 * comparison is IEEE == (PainterlySvmTestProgram::check_equal). */

#include "cycles_svm_test_support.h"

#include <doctest/doctest.h>

#include "painterly/scene/device_scene.h"
#include "painterly/scene/scene.h"

#include <cstdint>
#include <vector>

CCL_NAMESPACE_BEGIN

namespace {

// One unit right triangle in the plane z = 0, facing +z (test_cycles_raytrace_shim.cpp).
const std::vector<float> TRIANGLE_VERTICES = {
    0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f};
const std::vector<uint32_t> TRIANGLE_INDICES = {0, 1, 2};
// Row-major 3x4 affine transforms (painterly/bvh/embree.h): the last column is the translation.
const float IDENTITY_3X4[12] = {
    1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f};
const float TRANSLATE_Z_2[12] = {
    1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f, 2.0f};

// Object 0: the triangle at z = 2; object 1: the triangle at z = 0.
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

SVMInputFloat c(const float x)
{
  return painterly_svm_input_constant(x);
}

SVMInputFloat3 c3(const float3 v)
{
  return painterly_svm_input_constant3(v.x, v.y, v.z);
}

// The output slots of every case: a float, a float, a float, then two float3.
constexpr SVMStackOffset IS_HIT = 1;
constexpr SVMStackOffset SELF_HIT = 2;
constexpr SVMStackOffset HIT_DISTANCE = 3;
constexpr SVMStackOffset HIT_POSITION = 4;
constexpr SVMStackOffset HIT_NORMAL = 7;

// The five outputs a Raycast must write.
struct Expected {
  float is_hit;
  float self_hit;
  float hit_distance;
  float3 hit_position;
  float3 hit_normal;
};

// Runs one NODE_RAYCAST of these inputs and the five checks, at a shading point of global triangle
// 0 of `object` at P, with the device scene's Cycles globals, and checks the fetch trace and that
// no check failed. `path` is the state that svm_eval_nodes() passes on: nullptr, as every SVM
// doctest passes, or a painterly path state, as painterly_svm_eval_surface passes
// (painterly/kernel/svm/raycast_state.h).
void run_raycast(const PainterlyDeviceScene &ds,
                 const int object,
                 const float3 P,
                 const float3 position,
                 const float3 direction,
                 const float length,
                 const bool only_local,
                 const Expected &expected,
                 const PainterlyPathState *path = nullptr)
{
  PainterlySvmTestProgram program;
  const int start = program.size();
  program.set_jump(0, start, start, start);
  program.add_node(NODE_RAYCAST,
                   SVMNodeRaycast{.position = c3(position),
                                  .direction = c3(direction),
                                  .distance = c(length),
                                  .bump_filter_width = 0.0f,
                                  .only_local = uint8_t(only_local ? 1 : 0),
                                  .num_attributes = 0,
                                  .is_hit_offset = IS_HIT,
                                  .is_self_hit_offset = SELF_HIT,
                                  .hit_distance_offset = HIT_DISTANCE,
                                  .hit_position_offset = HIT_POSITION,
                                  .hit_normal_offset = HIT_NORMAL});
  program.check_equal(IS_HIT, expected.is_hit, "is hit");
  program.check_equal(SELF_HIT, expected.self_hit, "self hit");
  program.check_equal(HIT_DISTANCE, expected.hit_distance, "hit distance");
  program.check_equal3(HIT_POSITION, expected.hit_position, "hit position");
  program.check_equal3(HIT_NORMAL, expected.hit_normal, "hit normal");
  program.add_node(NODE_END);

  KernelGlobalsCPU globals = ds.cycles_globals();
  globals.svm_nodes.data = program.words().data();
  globals.svm_nodes.width = program.size();
  ShaderData sd = painterly_svm_test_shader_data(globals, 0);
  sd.object = object;
  sd.prim = 0;
  sd.type = PRIMITIVE_TRIANGLE;
  sd.P = P;
  painterly_svm_trace() = PainterlySvmTrace{};
  const KernelGlobals kg = &globals;
  if (path != nullptr) {
    svm_eval_nodes<painterly_svm_test_node_feature_mask, SHADER_TYPE_SURFACE>(
        kg, path, &sd, nullptr, path->visibility, path->flag);
  }
  else {
    svm_eval_nodes<painterly_svm_test_node_feature_mask, SHADER_TYPE_SURFACE>(
        kg, nullptr, &sd, nullptr, PathRayVisibility(0), uint32_t(0));
  }
  const PainterlySvmTrace trace = painterly_svm_trace();
  CHECK(program.fetched_trace(trace.svm_nodes) == program.expected_trace(0));
  CHECK(program.failed_checks(trace.svm_nodes) == "");
}

}  // namespace

TEST_CASE("cycles svm batch 31: NODE_RAYCAST has a case")
{
  CHECK(painterly_svm_has_case[NODE_RAYCAST]);
}

TEST_CASE("cycles svm batch 31: NODE_RAYCAST hits the plane below")
{
  PainterlyDeviceScene ds;
  build_two_planes(ds);
  const float3 on_upper = make_float3(0.25f, 0.25f, 2.0f);
  const float3 down = make_float3(0.0f, 0.0f, -1.0f);
  /* From object 0's own point (Position is sd->P, so the ray skips object 0's triangle,
   * raycast.h:52-63) straight down: object 1 at z = 0, t = 2. Self Hit is 0: another object
   * (raycast.h:146). */
  run_raycast(ds,
              0,
              on_upper,
              on_upper,
              down,
              5.0f,
              false,
              {1.0f, 0.0f, 2.0f, make_float3(0.25f, 0.25f, 0.0f), make_float3(0.0f, 0.0f, 1.0f)});
}

TEST_CASE("cycles svm batch 31: NODE_RAYCAST only_local keeps the shading point's own object")
{
  PainterlyDeviceScene ds;
  build_two_planes(ds);
  const float3 on_upper = make_float3(0.25f, 0.25f, 2.0f);
  const float3 down = make_float3(0.0f, 0.0f, -1.0f);
  const float3 zero = make_float3(0.0f, 0.0f, 0.0f);
  /* only_local (raycast.h:70-77): object 1's hit belongs to another object, and object 0's own
   * triangle is the ray's self primitive, so the ray misses. */
  run_raycast(ds, 0, on_upper, on_upper, down, 5.0f, true, {0.0f, 0.0f, 5.0f, zero, zero});
  /* From above object 0 (Position is not sd->P, so nothing is skipped), only_local: object 0
   * itself at t = 1, a self hit. */
  run_raycast(ds,
              0,
              on_upper,
              make_float3(0.25f, 0.25f, 3.0f),
              down,
              5.0f,
              true,
              {1.0f, 1.0f, 1.0f, on_upper, make_float3(0.0f, 0.0f, 1.0f)});
}

TEST_CASE("cycles svm batch 31: NODE_RAYCAST stops at its Length")
{
  PainterlyDeviceScene ds;
  build_two_planes(ds);
  const float3 on_upper = make_float3(0.25f, 0.25f, 2.0f);
  const float3 zero = make_float3(0.0f, 0.0f, 0.0f);
  /* Length 1.5 is the ray's tmax (raycast.h:60), and the plane below is at t = 2: a miss. */
  run_raycast(ds,
              0,
              on_upper,
              on_upper,
              make_float3(0.0f, 0.0f, -1.0f),
              1.5f,
              false,
              {0.0f, 0.0f, 1.5f, zero, zero});
}

TEST_CASE("cycles svm batch 31: NODE_RAYCAST misses with nothing in the way, and sees a back face")
{
  PainterlyDeviceScene ds;
  build_two_planes(ds);
  const float3 on_upper = make_float3(0.25f, 0.25f, 2.0f);
  const float3 on_lower = make_float3(0.25f, 0.25f, 0.0f);
  const float3 up = make_float3(0.0f, 0.0f, 1.0f);
  const float3 zero = make_float3(0.0f, 0.0f, 0.0f);
  /* Up from object 0: nothing above. */
  run_raycast(ds, 0, on_upper, on_upper, up, 5.0f, false, {0.0f, 0.0f, 5.0f, zero, zero});
  /* Up from object 1: object 0 from below at t = 2, a back face, whose normal faces the ray. */
  run_raycast(ds,
              1,
              on_lower,
              on_lower,
              up,
              5.0f,
              false,
              {1.0f, 0.0f, 2.0f, on_upper, make_float3(0.0f, 0.0f, -1.0f)});
}

TEST_CASE("cycles svm batch 31: NODE_RAYCAST Hit Distance is t along an unnormalized Direction")
{
  PainterlyDeviceScene ds;
  build_two_planes(ds);
  const float3 on_upper = make_float3(0.25f, 0.25f, 2.0f);
  /* Direction (0, 0, -2): t = 1 reaches z = 0. Hit Distance is t, hit_sd.ray_length as Cycles
   * sets it (kernel/geom/shader_data.h:59), not t |D| = 2, and Hit Position is Position plus
   * Direction times t (raycast.h:147-148). */
  run_raycast(ds,
              0,
              on_upper,
              on_upper,
              make_float3(0.0f, 0.0f, -2.0f),
              5.0f,
              false,
              {1.0f, 0.0f, 1.0f, make_float3(0.25f, 0.25f, 0.0f), make_float3(0.0f, 0.0f, 1.0f)});
}

TEST_CASE("cycles svm batch 31: NODE_RAYCAST under a camera ray's path state")
{
  PainterlyDeviceScene ds;
  build_two_planes(ds);
  const float3 on_upper = make_float3(0.25f, 0.25f, 2.0f);
  /* painterly_svm_eval_surface passes a `const PainterlyPathState *` (svm_eval.cpp), which
   * reaches Cycles' svm_raycast() through painterly/kernel/svm/raycast_state.h: the same hit as
   * with no state. */
  const PainterlyPathState camera = painterly_path_state_camera();
  run_raycast(ds,
              0,
              on_upper,
              on_upper,
              make_float3(0.0f, 0.0f, -1.0f),
              5.0f,
              false,
              {1.0f, 0.0f, 2.0f, make_float3(0.25f, 0.25f, 0.0f), make_float3(0.0f, 0.0f, 1.0f)},
              &camera);
}

CCL_NAMESPACE_END
