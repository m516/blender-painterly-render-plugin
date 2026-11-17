/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

// Tests of the incremental edits of painterly/scene/ (V1X-VIEWPORTEDITS, R10):
// set_object_transform and remove_object. A render after an edit must equal, bit for bit, a render
// of the scene built the way the edit leaves it (SPEC §3). The indices of the other objects must
// not move, and a removed index must not be reused. The scene is a small room of analytic walls
// and a ghost light, with two triangle objects that the tests move and remove. Every object takes
// an explicit object id, so the object-id buffers of two scenes built in different orders still
// agree.

#include <doctest/doctest.h>

#include <algorithm>
#include <atomic>
#include <cstdint>
#include <cstring>
#include <stdexcept>
#include <string>
#include <vector>

#include "painterly/integrator/buffers.h"
#include "painterly/integrator/path_trace.h"
#include "painterly/kernel/types.h"
#include "painterly/scene/device_scene.h"
#include "painterly/scene/scene.h"
#include "painterly/util/math_double3.h"
#include "painterly/util/thread_pool.h"

CCL_NAMESPACE_BEGIN

namespace {

/* The image: a small region, rendered in batches of one pass. */
constexpr int WIDTH = 16;
constexpr int HEIGHT = 16;
constexpr int PASSES = 2;
constexpr int BATCH = 1;
constexpr int THREADS = 2;

/* The object ids of the two triangle objects. Explicit, so a scene that lacks one object renders
 * the other with the same id. */
constexpr int OBJECT_A_ID = 100;
constexpr int OBJECT_B_ID = 101;
constexpr int OBJECT_C_ID = 102;

/* The 3x4 row-major affine of a pure translation (x, y, z), as add_object takes it. */
void translate(float out[12], const float x, const float y, const float z)
{
  const float m[12] = {1.0f, 0.0f, 0.0f, x, 0.0f, 1.0f, 0.0f, y, 0.0f, 0.0f, 1.0f, z};
  for (int i = 0; i < 12; i++) {
    out[i] = m[i];
  }
}

/* A material with one diffuse lobe of weight 1. */
KernelPainterlyLobe diffuse_lobe()
{
  KernelPainterlyLobe lobe{};
  lobe.kind = LOBE_DIFFUSE;
  lobe.weight = make_double3(1.0);
  return lobe;
}

/* The room: a wall material, a lamp, three walls and a ghost light, all with automatic object ids,
 * then the camera. Returns the wall material, which the triangle objects use. */
int build_room(PainterlyScene &scene)
{
  const int wall = scene.add_material({diffuse_lobe()}, make_double3(0.0));
  const int lamp = scene.add_material({diffuse_lobe()}, make_double3(30.0));
  scene.add_plane(make_double3(0.0, 0.0, 1.0), 6.0, wall, -1);
  scene.add_plane(make_double3(0.0, 1.0, 0.0), 3.0, wall, -1);
  scene.add_plane(make_double3(0.0, -1.0, 0.0), 3.0, wall, -1);
  scene.add_sphere(make_double3(0.0, 1.8, -3.0), 0.4, lamp, SPHERE_GHOST, -1, nullptr);
  scene.set_camera_smallpaint(WIDTH, HEIGHT);
  return wall;
}

/* A triangle mesh of one material: the object space triangle (-0.5,-0.5,0), (0.5,-0.5,0),
 * (0,0.5,0). */
int add_triangle(PainterlyScene &scene, const int material)
{
  const std::vector<float> vertices = {-0.5f, -0.5f, 0.0f, 0.5f, -0.5f, 0.0f, 0.0f, 0.5f, 0.0f};
  const std::vector<uint32_t> triangles = {0, 1, 2};
  const std::vector<int> tri_material = {material};
  return scene.add_mesh(vertices, triangles, tri_material, {}, {}, {});
}

/* The two objects' placements: A starts left of the centre, B to its right, both in front of the
 * camera; the moved A is on the right. */
void placement_a(float out[12])
{
  translate(out, -0.8f, 0.0f, -3.5f);
}
void placement_a_moved(float out[12])
{
  translate(out, 0.8f, 0.2f, -3.5f);
}
void placement_b(float out[12])
{
  translate(out, 0.3f, -0.6f, -3.0f);
}

/* Renders the scene directly, in batches of one pass (T3.14 order): the object ids, then the
 * passes. It is the reference of the session's buffers, as test_session.cpp's render_directly. */
PainterlyRenderBuffers render_directly(PainterlyScene &scene)
{
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  PainterlyThreadPool pool(THREADS);
  PainterlyRenderBuffers buffers;
  buffers.reset(ds.data.cam.width, ds.data.cam.height);
  /* PainterlyPathTrace keeps the address of the globals it is given, so they live in a local. */
  const PainterlyGlobalsCPU kg = ds.globals();
  PainterlyPathTrace trace(kg, buffers, pool);
  trace.render_object_id();
  const std::atomic<bool> never_cancelled{false};
  for (int pass_begin = 0; pass_begin < PASSES; pass_begin += BATCH) {
    const int pass_end = std::min(pass_begin + BATCH, PASSES);
    REQUIRE(trace.render_passes(pass_begin, pass_end, never_cancelled));
  }
  return buffers;
}

/* Checks that two buffer sets hold the same size and the same bits (memcmp: -0.0 and +0.0 differ).
 */
void check_buffers_equal(const PainterlyRenderBuffers &actual,
                         const PainterlyRenderBuffers &expected)
{
  CHECK(actual.width == expected.width);
  CHECK(actual.height == expected.height);
  CHECK(actual.passes_done == expected.passes_done);
  REQUIRE(actual.combined.size() == expected.combined.size());
  REQUIRE(actual.k_consumed.size() == expected.k_consumed.size());
  REQUIRE(actual.object_id.size() == expected.object_id.size());
  CHECK(std::memcmp(actual.combined.data(),
                    expected.combined.data(),
                    actual.combined.size() * sizeof(double)) == 0);
  CHECK(std::memcmp(actual.k_consumed.data(),
                    expected.k_consumed.data(),
                    actual.k_consumed.size() * sizeof(uint64_t)) == 0);
  CHECK(std::memcmp(actual.object_id.data(),
                    expected.object_id.data(),
                    actual.object_id.size() * sizeof(int32_t)) == 0);
}

/* True when the combined values of two buffer sets differ in at least one bit. */
bool combined_differs(const PainterlyRenderBuffers &a, const PainterlyRenderBuffers &b)
{
  return a.combined.size() != b.combined.size() ||
         std::memcmp(a.combined.data(), b.combined.data(), a.combined.size() * sizeof(double)) !=
             0;
}

/* True when some pixel of the object-id buffer names `object_id`. */
bool object_id_seen(const PainterlyRenderBuffers &buffers, const int object_id)
{
  return std::find(buffers.object_id.begin(), buffers.object_id.end(), object_id) !=
         buffers.object_id.end();
}

}  // namespace

TEST_CASE(
    "painterly scene edit: set_object_transform renders as a scene built with the new transform")
{
  float placed_a[12], moved_a[12], placed_b[12];
  placement_a(placed_a);
  placement_a_moved(moved_a);
  placement_b(placed_b);

  /* The edited scene: A is built where it starts and moved after. */
  PainterlyScene edited;
  const int wall = build_room(edited);
  const int mesh = add_triangle(edited, wall);
  const int index_a = edited.add_object(mesh, placed_a, OBJECT_A_ID);
  const int index_b = edited.add_object(mesh, placed_b, OBJECT_B_ID);
  CHECK(index_a == 0);
  CHECK(index_b == 1);
  edited.set_object_transform(index_a, moved_a);

  /* The reference: A is built at the moved transform from the start. */
  PainterlyScene built;
  const int wall_built = build_room(built);
  const int mesh_built = add_triangle(built, wall_built);
  built.add_object(mesh_built, moved_a, OBJECT_A_ID);
  built.add_object(mesh_built, placed_b, OBJECT_B_ID);

  /* The move must be visible, or the equality below proves nothing. */
  PainterlyScene before;
  const int wall_before = build_room(before);
  const int mesh_before = add_triangle(before, wall_before);
  before.add_object(mesh_before, placed_a, OBJECT_A_ID);
  before.add_object(mesh_before, placed_b, OBJECT_B_ID);
  const PainterlyRenderBuffers rendered_before = render_directly(before);
  const PainterlyRenderBuffers rendered_edited = render_directly(edited);
  const PainterlyRenderBuffers rendered_built = render_directly(built);
  CHECK(combined_differs(rendered_before, rendered_built));
  check_buffers_equal(rendered_edited, rendered_built);
}

TEST_CASE(
    "painterly scene edit: remove_object renders as a scene without the object and moves no index")
{
  float placed_a[12], placed_b[12], placed_c[12];
  placement_a(placed_a);
  placement_b(placed_b);
  translate(placed_c, 0.0f, 0.4f, -3.2f);

  PainterlyScene edited;
  const int wall = build_room(edited);
  const int mesh = add_triangle(edited, wall);
  const int index_a = edited.add_object(mesh, placed_a, OBJECT_A_ID);
  const int index_b = edited.add_object(mesh, placed_b, OBJECT_B_ID);
  edited.remove_object(index_a);
  /* A removed index is not reused: the next object takes the index after the largest so far. */
  const int index_c = edited.add_object(mesh, placed_c, OBJECT_C_ID);
  CHECK(index_a == 0);
  CHECK(index_b == 1);
  CHECK(index_c == 2);

  PainterlyScene built;
  const int wall_built = build_room(built);
  const int mesh_built = add_triangle(built, wall_built);
  built.add_object(mesh_built, placed_b, OBJECT_B_ID);
  built.add_object(mesh_built, placed_c, OBJECT_C_ID);

  const PainterlyRenderBuffers rendered_edited = render_directly(edited);
  const PainterlyRenderBuffers rendered_built = render_directly(built);
  /* The removed object is not intersected, so no pixel names its id (the object-id buffer). */
  CHECK_FALSE(object_id_seen(rendered_edited, OBJECT_A_ID));
  check_buffers_equal(rendered_edited, rendered_built);
}

TEST_CASE("painterly scene edit: the edits reject an unknown or a removed index")
{
  float placed[12];
  placement_a(placed);
  PainterlyScene scene;
  const int wall = build_room(scene);
  const int mesh = add_triangle(scene, wall);
  const int index = scene.add_object(mesh, placed, OBJECT_A_ID);

  CHECK_THROWS_AS(scene.set_object_transform(index + 1, placed), std::invalid_argument);
  CHECK_THROWS_AS(scene.set_object_transform(-1, placed), std::invalid_argument);
  CHECK_THROWS_AS(scene.remove_object(index + 1), std::invalid_argument);
  CHECK_THROWS_AS(scene.remove_object(-1), std::invalid_argument);

  scene.remove_object(index);
  /* An object removed twice, and an edit of a removed object, are both errors. */
  CHECK_THROWS_AS(scene.remove_object(index), std::invalid_argument);
  CHECK_THROWS_AS(scene.set_object_transform(index, placed), std::invalid_argument);
}

TEST_CASE(
    "painterly scene edit: a removed object is not validated and clear() forgets the removal")
{
  float placed[12];
  placement_a(placed);
  PainterlyScene scene;
  const int wall = build_room(scene);
  const int mesh = add_triangle(scene, wall);
  /* A zero-scaled transform: singular, so device_update would reject it with triangles. Removed
   * before the update, it is never read. */
  const float singular[12] = {
      0.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f};
  const int index = scene.add_object(mesh, singular, OBJECT_A_ID);
  scene.remove_object(index);
  PainterlyDeviceScene ds;
  CHECK_NOTHROW(scene.device_update(ds));

  /* clear() empties the object list, so the removal is forgotten and index 0 is free again. */
  scene.clear();
  const int wall_again = build_room(scene);
  const int mesh_again = add_triangle(scene, wall_again);
  const int again = scene.add_object(mesh_again, placed, OBJECT_A_ID);
  CHECK(again == 0);
  CHECK_NOTHROW(scene.set_object_transform(again, placed));
  CHECK_NOTHROW(scene.remove_object(again));
}

TEST_CASE("painterly scene edit: each edit takes the scene's lock once")
{
  float placed[12];
  placement_a(placed);
  PainterlyScene scene;
  const int wall = build_room(scene);
  const int mesh = add_triangle(scene, wall);
  const int index = scene.add_object(mesh, placed, OBJECT_A_ID);
  const size_t before_set = scene.lock_acquisitions();
  scene.set_object_transform(index, placed);
  CHECK(scene.lock_acquisitions() == before_set + 1);
  const size_t before_remove = scene.lock_acquisitions();
  scene.remove_object(index);
  CHECK(scene.lock_acquisitions() == before_remove + 1);
}

CCL_NAMESPACE_END
