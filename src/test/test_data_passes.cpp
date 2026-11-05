/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

// Tests of the data passes (V1X-PASSES, docs/tasks/V1X/PASSES-render-passes.md):
// painterly/kernel/film/data_passes.h, PainterlyRenderBuffers' data-pass vectors,
// PainterlyPathTrace::render_data_passes and PainterlySession::start's data_passes.
//
// - On the analytic reference scene of SPEC §9 (smallpaint camera), render_data_passes equals
//   painterly_primary_data_passes per pixel, rounded once to float32, for any thread count, and
//   the combined sums and k_consumed of a render are bit-identical with and without the data
//   passes.
// - On a plane z = 0 facing a perspective camera at z = 5, every pixel has depth 5, normal
// (0,0,1),
//   position on the plane, the material's diffuse weight and emission term, and its index.
// - A scene the camera misses everywhere leaves the miss values.
// Every comparison is exact (memcmp compares representations); no tolerance appears.

#include <doctest/doctest.h>

#include <atomic>
#include <cstdint>
#include <cstring>
#include <stdexcept>
#include <vector>

#include "painterly/integrator/buffers.h"
#include "painterly/integrator/path_trace.h"
#include "painterly/kernel/film/data_passes.h"
#include "painterly/kernel/types.h"
#include "painterly/scene/device_scene.h"
#include "painterly/scene/scene.h"
#include "painterly/session/session.h"
#include "painterly/util/math_double3.h"
#include "painterly/util/thread_pool.h"

CCL_NAMESPACE_BEGIN

namespace {

/* The reference image: 32 x 32 pixels, the size of test_session.cpp's. */
constexpr int WIDTH = 32;
constexpr int HEIGHT = 32;
/* Thread counts: any count gives the same bits (SPEC §3). */
constexpr int THREAD_COUNTS[] = {1, 3};
/* The beauty comparison renders this many passes. */
constexpr int PASSES = 3;
/* SPEC §9 values, as test_session.cpp writes them. */
constexpr double LIGHT_EMISSION = 120.0;
constexpr double GLASS_IOR = 1.5;
constexpr int MAX_DEPTH = 20;

/* The plane scene: a perspective camera at (0, 0, CAMERA_Z) looking down -Z with the identity
 * rotation, and the plane z = 0. The plane fills the frame, so every pixel hits it. */
constexpr int PLANE_SIZE = 8;
constexpr double CAMERA_Z = 5.0;
/* The image-plane half extent at camera z = -1: a 90-degree field of view, any value works. */
constexpr double HALF_EXTENT = 1.0;

KernelPainterlyLobe lobe(const int kind, const double3 weight, const double ior)
{
  KernelPainterlyLobe l{};
  l.kind = kind;
  l.weight = weight;
  l.ior = ior;
  return l;
}

/* SPEC §9 through the PainterlyScene API (as test_session.cpp's build_reference_scene). */
void build_reference_scene(PainterlyScene &scene)
{
  const double3 white = make_double3(1.0);
  const double3 black = make_double3(0.0);
  const int mirror = scene.add_material({lobe(LOBE_MIRROR, white, 0.0)}, black);
  const int glass = scene.add_material({lobe(LOBE_GLASS, white, GLASS_IOR)}, black);
  const int blue = scene.add_material({lobe(LOBE_DIFFUSE, make_double3(4.0, 4.0, 12.0), 0.0)},
                                      black);
  const int grey = scene.add_material({lobe(LOBE_DIFFUSE, make_double3(6.0), 0.0)}, black);
  const int red = scene.add_material({lobe(LOBE_DIFFUSE, make_double3(10.0, 2.0, 2.0), 0.0)},
                                     black);
  const int green = scene.add_material({lobe(LOBE_DIFFUSE, make_double3(2.0, 10.0, 2.0), 0.0)},
                                       black);
  const int light = scene.add_material({lobe(LOBE_DIFFUSE, black, 0.0)},
                                       make_double3(LIGHT_EMISSION));
  scene.add_sphere(make_double3(1.45, -0.75, -4.4), 1.05, mirror, SPHERE_GHOST, -1, nullptr);
  scene.add_sphere(make_double3(2.05, 2.0, -3.7), 0.5, glass, SPHERE_GHOST, -1, nullptr);
  scene.add_sphere(make_double3(1.95, -1.75, -3.1), 0.6, blue, SPHERE_GHOST, -1, nullptr);
  scene.add_plane(make_double3(-1.0, 0.0, 0.0), 2.5, grey, -1);
  scene.add_plane(make_double3(0.0, 0.0, 1.0), 5.5, grey, -1);
  scene.add_plane(make_double3(0.0, 1.0, 0.0), 2.75, red, -1);
  scene.add_plane(make_double3(0.0, -1.0, 0.0), 2.75, green, -1);
  scene.add_plane(make_double3(1.0, 0.0, 0.0), 3.0, grey, -1);
  scene.add_plane(make_double3(0.0, 0.0, -1.0), 0.5, grey, -1);
  scene.add_sphere(make_double3(-1.9, 0.0, -3.0), 0.5, light, SPHERE_GHOST, -1, nullptr);
  scene.set_camera_smallpaint(WIDTH, HEIGHT);
  scene.integrator.set_chain(CHAIN_ROW);
  scene.integrator.set_max_depth(MAX_DEPTH);
}

/* The perspective camera of the plane scene: raster (x, y) maps to the camera-space point
 * ((2x/W - 1) * HALF_EXTENT, (1 - 2y/H) * HALF_EXTENT, -1), and the camera sits at (0, 0, z). */
void set_plane_camera(PainterlyScene &scene, const double camera_z)
{
  const double s = 2.0 * HALF_EXTENT / PLANE_SIZE;
  const double raster_to_camera[16] = {s,
                                       0.0,
                                       0.0,
                                       -HALF_EXTENT,
                                       0.0,
                                       -s,
                                       0.0,
                                       HALF_EXTENT,
                                       0.0,
                                       0.0,
                                       0.0,
                                       -1.0,
                                       0.0,
                                       0.0,
                                       0.0,
                                       1.0};
  const double camera_to_world[12] = {
      1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, camera_z};
  scene.set_camera_perspective(PLANE_SIZE,
                               PLANE_SIZE,
                               raster_to_camera,
                               camera_to_world,
                               PainterlyCameraFit::FIT_HORIZONTAL);
}

template<typename T> bool same_bits(const std::vector<T> &a, const std::vector<T> &b)
{
  return a.size() == b.size() && std::memcmp(a.data(), b.data(), a.size() * sizeof(T)) == 0;
}

/* Renders `passes` passes of the device scene directly, with the given data passes. */
PainterlyRenderBuffers render(const PainterlyDeviceScene &ds,
                              const int threads,
                              const uint32_t data_passes,
                              const int passes)
{
  const PainterlyGlobalsCPU kg = ds.globals();
  PainterlyThreadPool pool(threads);
  PainterlyRenderBuffers buffers;
  buffers.reset(ds.data.cam.width, ds.data.cam.height, data_passes);
  PainterlyPathTrace trace(kg, buffers, pool);
  trace.render_object_id();
  trace.render_data_passes();
  const std::atomic<bool> cancel{false};
  if (passes > 0) {
    REQUIRE(trace.render_passes(0, passes, cancel));
  }
  return buffers;
}

void check_rgb(const std::vector<float> &values, const size_t pixel, const double3 v)
{
  CHECK(values[3 * pixel + 0] == float(v.x));
  CHECK(values[3 * pixel + 1] == float(v.y));
  CHECK(values[3 * pixel + 2] == float(v.z));
}

}  // namespace

TEST_CASE("data passes: reset sizes only the flagged vectors and rejects unknown flags")
{
  PainterlyRenderBuffers buffers;
  buffers.reset(4, 3);
  CHECK(buffers.data_passes == 0);
  CHECK(buffers.depth.empty());
  CHECK(buffers.position.empty());
  CHECK(buffers.normal.empty());
  CHECK(buffers.diffuse_color.empty());
  CHECK(buffers.emission.empty());
  CHECK(buffers.material_index.empty());

  buffers.reset(4, 3, DATA_PASS_DEPTH | DATA_PASS_NORMAL | DATA_PASS_MATERIAL_INDEX);
  CHECK(buffers.depth.size() == 12);
  CHECK(buffers.normal.size() == 36);
  CHECK(buffers.position.empty());
  CHECK(buffers.material_index.size() == 12);
  for (const int32_t index : buffers.material_index) {
    CHECK(index == PAINTERLY_MATERIAL_INDEX_MISS);
  }

  buffers.reset(4, 3, DATA_PASS_ALL);
  CHECK(buffers.position.size() == 36);
  CHECK(buffers.diffuse_color.size() == 36);
  CHECK(buffers.emission.size() == 36);

  CHECK_THROWS_AS(buffers.reset(4, 3, DATA_PASS_ALL + 1u), std::invalid_argument);
}

TEST_CASE("data passes: render_data_passes is painterly_primary_data_passes per pixel")
{
  PainterlyScene scene;
  build_reference_scene(scene);
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const PainterlyGlobalsCPU kg = ds.globals();

  for (const int threads : THREAD_COUNTS) {
    INFO("threads=", threads);
    const PainterlyRenderBuffers buffers = render(ds, threads, DATA_PASS_ALL, 0);
    int mismatches = 0;
    for (int row = 0; row < HEIGHT; row++) {
      for (int col = 0; col < WIDTH; col++) {
        const size_t p = size_t(row) * WIDTH + size_t(col);
        const PainterlyDataPassSample s = painterly_primary_data_passes(&kg, row, col);
        const auto rgb_equal = [&](const std::vector<float> &v, const double3 x) {
          return v[3 * p] == float(x.x) && v[3 * p + 1] == float(x.y) &&
                 v[3 * p + 2] == float(x.z);
        };
        if (buffers.depth[p] != float(s.depth) || !rgb_equal(buffers.position, s.position) ||
            !rgb_equal(buffers.normal, s.normal) ||
            !rgb_equal(buffers.diffuse_color, s.diffuse_color) ||
            !rgb_equal(buffers.emission, s.emission) ||
            buffers.material_index[p] != s.material_index)
        {
          mismatches++;
        }
        /* The reference scene is closed (SPEC §9): every pixel hits, at a positive depth. */
        if (!(s.depth > 0.0) || s.material_index < 0) {
          mismatches++;
        }
      }
    }
    CHECK(mismatches == 0);
    CHECK(buffers.passes_done == 0);
  }
}

TEST_CASE("data passes: the combined sums and k_consumed do not change")
{
  PainterlyScene scene;
  build_reference_scene(scene);
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const PainterlyRenderBuffers without = render(ds, 2, 0, PASSES);
  const PainterlyRenderBuffers with = render(ds, 2, DATA_PASS_ALL, PASSES);
  CHECK(same_bits(without.combined, with.combined));
  CHECK(same_bits(without.k_consumed, with.k_consumed));
  CHECK(same_bits(without.object_id, with.object_id));
  CHECK(with.passes_done == PASSES);
}

TEST_CASE("data passes: a plane facing a perspective camera")
{
  PainterlyScene scene;
  const double3 weight = make_double3(0.25, 0.5, 0.75);
  const double3 emission = make_double3(1.0, 2.0, 3.0);
  /* Material 0 is unused, so the plane's index is 1, not the default 0. */
  scene.add_material({lobe(LOBE_MIRROR, make_double3(1.0), 0.0)}, make_double3(0.0));
  const int material = scene.add_material(
      {lobe(LOBE_DIFFUSE, weight, 0.0), lobe(LOBE_MIRROR, make_double3(1.0), 0.0)}, emission);
  scene.add_plane(make_double3(0.0, 0.0, 1.0), 0.0, material, -1);
  set_plane_camera(scene, CAMERA_Z);
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const double gain = ds.data.integrator.emission_gain;

  const PainterlyRenderBuffers buffers = render(ds, 2, DATA_PASS_ALL, 0);
  for (int row = 0; row < PLANE_SIZE; row++) {
    for (int col = 0; col < PLANE_SIZE; col++) {
      INFO("row=", row, " col=", col);
      const size_t p = size_t(row) * PLANE_SIZE + size_t(col);
      /* depth = 5 - P.z, where P.z = 5 + t * d.z is 0 up to a few float64 roundings of values
       * below 2^3, i.e. |P.z| < 2^-48; float32 has a half-ulp of 2^-22 at 5, so the stored depth
       * is exactly 5.0f, and the stored P.z rounds to a float32 of magnitude below 2^-48. */
      CHECK(buffers.depth[p] == float(CAMERA_Z));
      CHECK(buffers.normal[3 * p + 0] == 0.0f);
      CHECK(buffers.normal[3 * p + 1] == 0.0f);
      CHECK(buffers.normal[3 * p + 2] == 1.0f);
      CHECK(buffers.material_index[p] == material);
      check_rgb(buffers.diffuse_color, p, weight);
      check_rgb(
          buffers.emission, p, make_double3(0.0 + 1.0 * gain, 0.0 + 2.0 * gain, 0.0 + 3.0 * gain));
      /* The pixel centre's ray through camera-space (x, y, -1) reaches z = 0 at 5 * (x, y). */
      const double x = ((col + 0.5) * 2.0 / PLANE_SIZE - 1.0) * HALF_EXTENT * CAMERA_Z;
      const double y = (1.0 - (row + 0.5) * 2.0 / PLANE_SIZE) * HALF_EXTENT * CAMERA_Z;
      CHECK(buffers.position[3 * p + 0] == float(x));
      CHECK(buffers.position[3 * p + 1] == float(y));
    }
  }
}

TEST_CASE("data passes: a miss keeps the miss values")
{
  PainterlyScene scene;
  const int material = scene.add_material({lobe(LOBE_DIFFUSE, make_double3(0.5), 0.0)},
                                          make_double3(0.0));
  /* The plane z = 0 lies behind a camera at z = -5 that looks down -Z. */
  scene.add_plane(make_double3(0.0, 0.0, 1.0), 0.0, material, -1);
  set_plane_camera(scene, -CAMERA_Z);
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const PainterlyRenderBuffers buffers = render(ds, 1, DATA_PASS_ALL, 0);
  for (size_t p = 0; p < size_t(PLANE_SIZE * PLANE_SIZE); p++) {
    CHECK(buffers.depth[p] == 0.0f);
    CHECK(buffers.material_index[p] == PAINTERLY_MATERIAL_INDEX_MISS);
    check_rgb(buffers.normal, p, make_double3(0.0));
    check_rgb(buffers.position, p, make_double3(0.0));
    check_rgb(buffers.emission, p, make_double3(0.0));
  }
}

TEST_CASE("data passes: the session computes the requested data passes")
{
  PainterlyScene scene;
  build_reference_scene(scene);
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const PainterlyRenderBuffers expected = render(ds, 2, DATA_PASS_DEPTH | DATA_PASS_NORMAL, 2);

  PainterlySession session(scene, 2);
  CHECK_THROWS_AS(session.start(2, 1, DATA_PASS_ALL + 1u), std::invalid_argument);
  session.start(2, 1, DATA_PASS_DEPTH | DATA_PASS_NORMAL);
  REQUIRE(session.wait(-1.0));
  const PainterlyRenderBuffers got = session.buffers_copy();
  CHECK(got.data_passes == (DATA_PASS_DEPTH | DATA_PASS_NORMAL));
  CHECK(same_bits(got.depth, expected.depth));
  CHECK(same_bits(got.normal, expected.normal));
  CHECK(got.position.empty());
  CHECK(same_bits(got.combined, expected.combined));
}

CCL_NAMESPACE_END
