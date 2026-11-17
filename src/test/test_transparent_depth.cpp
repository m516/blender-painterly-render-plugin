/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

// Tests of the transparent budget (SPEC §6, "Termination and hits"; V1X-TRANSPDEPTH, ruling D5).
// In bounce = cycles a transparent vertex counts against transparent_max_depth and not against
// max_depth, and the walk returns 0 before intersecting once either budget is spent. In bounce =
// smallpaint every vertex counts against max_depth and transparent_max_depth is unused. The scene
// is a stack of N infinite planes at z = -(2 + k), k = 0 .. N-1 (the "sheets"), then an emitting
// plane at z = -(2 + N) (the "wall") whose diffuse lobe has weight 0, so a path that reaches the
// wall ends there with emission only. Each sheet is a single transparent lobe of weight 0.8, so
// the radiance of a path that reaches the wall is exactly 2 * 0.8^N (emission 1, emission_gain 2).
// Every comparison is exact (==).

#include <doctest/doctest.h>

#include <cstdint>
#include <vector>

#include "painterly/integrator/buffers.h"
#include "painterly/integrator/path_trace.h"
#include "painterly/kernel/closure/lobe.h"
#include "painterly/kernel/integrator/path.h"
#include "painterly/util/math_double3.h"
#include "painterly/util/thread_pool.h"
#include "smallpaint_scene_fixture.h"

CCL_NAMESPACE_BEGIN

namespace {

using Fixture = SmallpaintSceneFixture;

// The tint of one sheet (SPEC §6, transparent: straight continuation, tinted).
constexpr double SHEET_TINT = 0.8;
// The kind of a scratch vertex that no hit has written (not a VERTEX_* kind), so that a vertex the
// walk did not record is told apart from a recorded VERTEX_END.
constexpr int UNRECORDED = -1;
// The emission of the wall, before emission_gain.
constexpr double WALL_EMISSION = 1.0;
// The pixel of the image that the single-pixel checks read (any pixel works: every ray of the
// stack hits every plane).
constexpr int ROW = 16;
constexpr int COL = 16;
// The sheet and wall materials (indices into materials).
constexpr int SHEET_MATERIAL = 0;
constexpr int WALL_MATERIAL = 1;

// The plane stack of the header. `mixed` gives each sheet two lobes, transparent (weight 0.8) and
// diffuse (weight 1), so that the lobe chosen at each sheet depends on its PURPOSE_CLOSURE draw
// (the stacked-50/50 hazard of the card).
struct SheetStackScene : KernelSceneStorage {
  SheetStackScene(const KernelPainterlyData &base,
                  const int sheets,
                  const int bounce,
                  const int max_depth,
                  const int transparent_max_depth,
                  const bool mixed)
  {
    data = base;
    data.integrator.bounce = bounce;
    data.integrator.max_depth = max_depth;
    data.integrator.transparent_max_depth = transparent_max_depth;
    // The path ends at the wall (its emission term is the last vertex).
    data.integrator.continue_after_emitter = 0;

    KernelPainterlyLobe transparent{};
    transparent.kind = LOBE_TRANSPARENT;
    transparent.weight = make_double3(SHEET_TINT);
    KernelPainterlyLobe diffuse{};
    diffuse.kind = LOBE_DIFFUSE;
    diffuse.weight = make_double3(1.0);
    KernelPainterlyLobe absorber{};
    absorber.kind = LOBE_DIFFUSE;
    absorber.weight = make_double3(0.0);

    // Sheet material: one transparent lobe, or (mixed) transparent and diffuse of weight 1 each.
    KernelPainterlyMaterial sheet{};
    sheet.cycles_shader = -1;
    sheet.lobe_offset = 0;
    if (mixed) {
      lobes.push_back(transparent);
      lobes.push_back(diffuse);
      sheet.num_lobes = 2;
    }
    else {
      lobes.push_back(transparent);
      sheet.num_lobes = 1;
    }
    materials.push_back(sheet);

    // Wall material: an absorber lobe and the emission.
    KernelPainterlyMaterial wall{};
    wall.cycles_shader = -1;
    wall.lobe_offset = int(lobes.size());
    wall.num_lobes = 1;
    wall.emission = make_double3(WALL_EMISSION);
    lobes.push_back(absorber);
    materials.push_back(wall);

    for (int k = 0; k < sheets; k++) {
      add_plane(SHEET_MATERIAL, 2.0 + k);
    }
    add_plane(WALL_MATERIAL, 2.0 + sheets);

    // No triangles: no BVH.
    bind_globals(nullptr);
  }

  // The plane z = -d with normal (0, 0, 1): n.p + d = 0 for n = (0, 0, 1).
  void add_plane(const int material, const double d)
  {
    KernelPainterlyAnalytic prim{};
    prim.type = ANALYTIC_PLANE;
    prim.intersection = 0;
    prim.material = material;
    prim.object_id = int(analytic.size());
    prim.a = make_double3(0.0, 0.0, 1.0);
    prim.b = d;
    analytic.push_back(prim);
  }
};

// The radiance of a path that passes `sheets` sheets and reaches the wall: the wall's emission
// term 0.0 + 1 * 2 is the last vertex, and each sheet multiplies it by its tint, last sheet
// first (the backward evaluation of path.h), so the order of the products is fixed.
double3 expected_wall_radiance(const int sheets)
{
  double L = 0.0 + WALL_EMISSION * 2.0;
  for (int k = 0; k < sheets; k++) {
    L = L * SHEET_TINT;
  }
  return make_double3(L);
}

// Traces pixel (row, col) of pass 0 with a fresh K, and returns the radiance. The scratch holds
// max_depth + transparent_max_depth vertices, the size path_trace.cpp allocates (SPEC §6).
double3 trace(const SheetStackScene &scene,
              const int row,
              const int col,
              std::vector<PainterlyPathVertex> *scratch_out = nullptr)
{
  const KernelPainterlyIntegrator &p = scene.data.integrator;
  std::vector<PainterlyPathVertex> scratch(size_t(p.max_depth) + size_t(p.transparent_max_depth));
  for (PainterlyPathVertex &v : scratch) {
    v.kind = UNRECORDED;
  }
  uint64_t K = 0;
  const PainterlyPathResult result = painterly_trace_pixel(
      scene.kg(), row, col, 0, &K, scratch.data());
  if (scratch_out != nullptr) {
    *scratch_out = scratch;
  }
  return result.radiance;
}

// True when every pixel of the image has radiance `expected` (exact).
bool every_pixel_equals(const SheetStackScene &scene, const double3 expected)
{
  for (int row = 0; row < Fixture::HEIGHT; row++) {
    for (int col = 0; col < Fixture::WIDTH; col++) {
      const double3 L = trace(scene, row, col);
      if (L.x != expected.x || L.y != expected.y || L.z != expected.z) {
        return false;
      }
    }
  }
  return true;
}

}  // namespace

TEST_CASE("transparent depth: cycles counts transparent vertices apart from max_depth")
{
  Fixture fixture(CHAIN_IMAGE, 1);
  // Three sheets, max_depth 2, transparent budget 4: the wall is the fourth surface, and it is
  // intersected because 3 < 4. The wall is reached on every pixel (the positive control).
  const SheetStackScene reached(fixture.data, 3, BOUNCE_CYCLES, 2, 4, false);
  CHECK(every_pixel_equals(reached, expected_wall_radiance(3)));
  CHECK(expected_wall_radiance(3).x != 0.0);

  // The same stack with transparent budget 3: the third crossing uses the budget's last bounce,
  // and the wall is the next hit, which is not transparent, so it is intersected.
  const SheetStackScene exact(fixture.data, 3, BOUNCE_CYCLES, 2, 3, false);
  CHECK(every_pixel_equals(exact, expected_wall_radiance(3)));

  // max_depth 1 with three sheets: the transparent crossings do not use max_depth, so the wall
  // (the first non-transparent hit) is reached.
  const SheetStackScene depth_one(fixture.data, 3, BOUNCE_CYCLES, 1, 8, false);
  CHECK(every_pixel_equals(depth_one, expected_wall_radiance(3)));
}

TEST_CASE(
    "transparent depth: cycles ends the path at the transparent continuation past the budget")
{
  Fixture fixture(CHAIN_IMAGE, 1);
  // Four sheets and budget 3: the fourth sheet is intersected, and its continuation would be the
  // fourth transparent bounce, so the path ends at that sheet. Its emission is 0, so the radiance
  // is 0, and the scratch records the sheet's VERTEX_END as the fourth vertex (not before the
  // intersection, where nothing is recorded).
  const SheetStackScene four_blocked(fixture.data, 4, BOUNCE_CYCLES, 1, 3, false);
  CHECK(every_pixel_equals(four_blocked, make_double3(0.0)));
  std::vector<PainterlyPathVertex> four_scratch;
  CHECK(trace(four_blocked, ROW, COL, &four_scratch).x == 0.0);
  CHECK(four_scratch[0].kind == int(VERTEX_TINT));
  CHECK(four_scratch[1].kind == int(VERTEX_TINT));
  CHECK(four_scratch[2].kind == int(VERTEX_TINT));
  CHECK(four_scratch[3].kind == int(VERTEX_END));

  // Seven sheets and the default budget 8: the wall is the eighth surface, reached.
  const SheetStackScene seven(fixture.data, 7, BOUNCE_CYCLES, 1, 8, false);
  CHECK(every_pixel_equals(seven, expected_wall_radiance(7)));

  // Eight sheets and the default budget 8: all eight crossings are within the budget, so the wall
  // is reached.
  const SheetStackScene eight(fixture.data, 8, BOUNCE_CYCLES, 1, 8, false);
  CHECK(every_pixel_equals(eight, expected_wall_radiance(8)));

  // Nine sheets and the default budget 8: the ninth sheet's continuation is the ninth transparent
  // bounce, so the path ends there. The eight transparent vertices and that VERTEX_END fill the
  // scratch exactly (max_depth 1 + transparent_max_depth 8 = 9).
  const SheetStackScene nine(fixture.data, 9, BOUNCE_CYCLES, 1, 8, false);
  CHECK(every_pixel_equals(nine, make_double3(0.0)));
  std::vector<PainterlyPathVertex> nine_scratch;
  CHECK(trace(nine, ROW, COL, &nine_scratch).x == 0.0);
  for (int i = 0; i < 8; i++) {
    CHECK(nine_scratch[size_t(i)].kind == int(VERTEX_TINT));
  }
  CHECK(nine_scratch[8].kind == int(VERTEX_END));
}

TEST_CASE(
    "transparent depth: a zero transparent budget still shades an opaque wall in front of the "
    "camera")
{
  Fixture fixture(CHAIN_IMAGE, 1);
  // No sheets: the wall is the first hit. The budget is not spent by any transparent bounce, so
  // the walk intersects the wall and adds its emission, 0.0 + 1 * 2 = 2 (SPEC §6).
  const SheetStackScene wall_only(fixture.data, 0, BOUNCE_CYCLES, 1, 0, false);
  CHECK(every_pixel_equals(wall_only, expected_wall_radiance(0)));
  CHECK(expected_wall_radiance(0).x == 2.0);
}

TEST_CASE(
    "transparent depth: a zero transparent budget ends the path at a sheet in front of the wall")
{
  Fixture fixture(CHAIN_IMAGE, 1);
  // One sheet and budget 0: the sheet is intersected, and its continuation would be the first
  // transparent bounce, which exceeds the budget. The path ends at the sheet with the sheet's
  // emission (0), so the wall behind it contributes nothing.
  const SheetStackScene one_sheet(fixture.data, 1, BOUNCE_CYCLES, 4, 0, false);
  CHECK(every_pixel_equals(one_sheet, make_double3(0.0)));
  std::vector<PainterlyPathVertex> scratch;
  CHECK(trace(one_sheet, ROW, COL, &scratch).x == 0.0);
  CHECK(scratch[0].kind == int(VERTEX_END));
  CHECK(scratch[1].kind == UNRECORDED);
}

TEST_CASE(
    "transparent depth: smallpaint counts every vertex against max_depth and ignores the budget")
{
  Fixture fixture(CHAIN_IMAGE, 1);
  // Three sheets with max_depth 2: the sheets use both depths, so the walk stops before the wall,
  // whatever transparent_max_depth is.
  const SheetStackScene short_depth(fixture.data, 3, BOUNCE_SMALLPAINT, 2, 8, false);
  CHECK(every_pixel_equals(short_depth, make_double3(0.0)));

  // With max_depth 4 the wall is reached, and the value does not depend on transparent_max_depth:
  // 0 and 8 give the same radiance on every pixel.
  const SheetStackScene budget_zero(fixture.data, 3, BOUNCE_SMALLPAINT, 4, 0, false);
  const SheetStackScene budget_eight(fixture.data, 3, BOUNCE_SMALLPAINT, 4, 8, false);
  CHECK(every_pixel_equals(budget_zero, expected_wall_radiance(3)));
  CHECK(every_pixel_equals(budget_eight, expected_wall_radiance(3)));
}

TEST_CASE(
    "transparent depth: the closure hash of a stacked 50/50 sheet takes depth + transparent_depth")
{
  // Each sheet has a transparent lobe (weight 0.8) and a diffuse lobe (weight 1), so the lobe
  // chosen at a sheet depends on its PURPOSE_CLOSURE draw. A path that crosses the first sheet
  // reaches the second at depth 0 with transparent_depth 1, so the second choice must be the one
  // painterly_select_lobe makes at vertex index 1. A hash that took the non-transparent depth
  // alone would draw at index 0 again and repeat the first choice (the stacked-50/50 hazard).
  Fixture fixture(CHAIN_IMAGE, 1);
  const SheetStackScene mixed(fixture.data, 3, BOUNCE_CYCLES, 20, 8, true);
  // Every sheet uses SHEET_MATERIAL, whose two lobes are lobes 0 and 1 (SheetStackScene).
  const KernelPainterlyLobe *sheet_lobes = mixed.kg()->lobes;
  constexpr int SHEET_NUM_LOBES = 2;
  // The pass that trace() renders.
  constexpr int TRACED_PASS = 0;

  int crossed_first = 0;
  int second_differs = 0;
  for (int row = 0; row < Fixture::HEIGHT; row++) {
    for (int col = 0; col < Fixture::WIDTH; col++) {
      const int first = painterly_select_lobe(
                            mixed.kg(), sheet_lobes, SHEET_NUM_LOBES, row, col, TRACED_PASS, 0)
                            .kind;
      if (first != LOBE_TRANSPARENT) {
        continue;
      }
      const int second = painterly_select_lobe(
                             mixed.kg(), sheet_lobes, SHEET_NUM_LOBES, row, col, TRACED_PASS, 1)
                             .kind;
      std::vector<PainterlyPathVertex> scratch;
      trace(mixed, row, col, &scratch);
      CHECK(scratch[0].kind == int(VERTEX_TINT));
      const int expected = second == LOBE_TRANSPARENT ? int(VERTEX_TINT) : int(VERTEX_DIFFUSE);
      CHECK(scratch[1].kind == expected);
      crossed_first++;
      if (second != first) {
        second_differs++;
      }
    }
  }
  // Non-degeneracy, not a tolerance: the checks above tell the two hashes apart only on paths
  // whose draws at vertex indices 0 and 1 choose different lobes, so such paths must exist.
  REQUIRE(crossed_first > 0);
  REQUIRE(second_differs > 0);
}

TEST_CASE(
    "transparent depth: PainterlyPathTrace sizes the scratch max_depth + transparent_max_depth")
{
  // path_trace.cpp allocates the scratch that painterly_trace_pixel fills (SPEC §6). In bounce =
  // cycles a path records up to max_depth + transparent_max_depth vertices: here, with max_depth 1
  // and budget 8, eight transparent vertices and the VERTEX_END at the ninth sheet, which is more
  // than max_depth holds.
  Fixture fixture(CHAIN_IMAGE, 1);
  const SheetStackScene scene(fixture.data, 9, BOUNCE_CYCLES, 1, 8, false);
  // Two workers, so that more than one scratch exists.
  PainterlyThreadPool pool(2);
  PainterlyRenderBuffers buffers;
  buffers.reset(Fixture::WIDTH, Fixture::HEIGHT);
  const PainterlyPathTrace path_trace(scene.globals, buffers, pool);
  // max_depth 1 + transparent_max_depth 8.
  CHECK(path_trace.scratch_vertices() == size_t(1 + 8));
}

CCL_NAMESPACE_END
