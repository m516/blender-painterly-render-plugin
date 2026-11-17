/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

// Tests of painterly/kernel/integrator/path.h (T3.11) and of the helpers it calls: lobe selection
// (closure/lobe.h), the background (light/background.h), the spot falloff (light/spot.h) and the
// triangle normal (geom/triangle.h). The scene is the smallpaint reference of SPEC §9
// (smallpaint_scene_fixture.h), except the glass slab, which is a closed box built by hand. Every
// comparison is exact (==) or a count of pixels with an expected value, so no tolerance appears.
// The bit-parity with smallpaint_oracle is tested end to end in T3.16, not here.

#include <doctest/doctest.h>

#include <cmath>
#include <cstdint>
#include <limits>
#include <memory>
#include <vector>

#include "painterly/bvh/embree.h"
#include "painterly/kernel/bvh/bvh.h"
#include "painterly/kernel/closure/lobe.h"
#include "painterly/kernel/integrator/path.h"
#include "painterly/kernel/light/background.h"
#include "painterly/kernel/light/spot.h"
#include "painterly/util/math_double3.h"
#include "smallpaint_scene_fixture.h"

CCL_NAMESPACE_BEGIN

namespace {

using Fixture = SmallpaintSceneFixture;

// The image chain (SPEC §3) has no lane length. The fixture still needs one of at least 1.
constexpr int IMAGE_LANE_LENGTH = 1;
// Consecutive pixels of the image chain that the first test walks (T3.11 card).
constexpr int CHAIN_TEST_PIXELS = 100;
// The light is object 9 and analytic primitive 9 (SPEC §9), and both are the same index.
constexpr int LIGHT = Fixture::LIGHT_OBJECT_ID;
// Half-angle of the spot cone of the spot test, in radians. This is a scene parameter, not a tuned
// value. At this width the light's visible disc has pixels inside the cone and pixels outside it.
constexpr double SPOT_HALF_ANGLE = 0.3;
// Half-angle of the sun disk of the background test, in radians. A scene parameter.
constexpr double SUN_HALF_ANGLE = 0.1;

// The primary hit of pixel (row, col) of `pass`, along the jittered ray that the path uses (SPEC
// §7).
struct PrimaryHit {
  PainterlyRay ray;
  PainterlyIntersection isect;
  bool hit;
};

PrimaryHit primary_hit(const PainterlyGlobals kg, int row, int col, int pass)
{
  PrimaryHit h{};
  h.ray = painterly_camera_generate_ray(kg, row, col, pass, true);
  h.hit = painterly_scene_intersect(kg, h.ray, &h.isect);
  return h;
}

// The analytic primitive that a primary hit lies on, or -1.
int analytic_index(const PrimaryHit &h)
{
  if (h.hit && h.isect.kind == HIT_ANALYTIC) {
    return h.isect.index;
  }
  return -1;
}

// Marks every entry as VERTEX_END, so that the entries after a path's last vertex are not counted
// as diffuse. The path writes its vertices from index 0, so the entries it did not write keep this
// kind.
void clear_scratch(std::vector<PainterlyPathVertex> &scratch)
{
  for (PainterlyPathVertex &v : scratch) {
    v.kind = VERTEX_END;
  }
}

int count_kind(const std::vector<PainterlyPathVertex> &scratch, int kind)
{
  int count = 0;
  for (const PainterlyPathVertex &v : scratch) {
    if (v.kind == kind) {
      count++;
    }
  }
  return count;
}

// The pixel of index i in the image chain walk: row-major, one pass (SPEC §3).
int row_of(int i)
{
  return i / Fixture::WIDTH;
}

int col_of(int i)
{
  return i % Fixture::WIDTH;
}

// A glass box and an emitter behind it, for the two_sided test. The box is the cube [-1, 1] x
// [-1, 1] x [-3, -2] (a slab in front of the camera, which looks down -z). Each of its six faces
// has four vertices of its own, and every vertex carries the face's outward normal as its corner
// normal. The shading normal of a hit is therefore outward whatever the winding of the triangles
// (SPEC §6). The emitter is a square at z = -6 facing the camera, and it absorbs the path
// (continue_after_emitter = 0). Its material has a zero diffuse lobe, so it is not reflective.
struct GlassSlabScene : KernelSceneStorage {
  // Half side of the emitter square (object space). A scene parameter.
  static constexpr float EMITTER_HALF_SIZE = 1.5f;
  // The emitter's material emission, as the light of SPEC §9.
  static constexpr double EMITTER_EMISSION = Fixture::LIGHT_EMISSION;

  std::unique_ptr<PainterlyEmbreeScene, void (*)(PainterlyEmbreeScene *)> bvh{
      nullptr, painterly_embree_scene_free};

  GlassSlabScene(const KernelPainterlyData &base, const int two_sided)
  {
    data = base;
    data.integrator.two_sided = two_sided;
    data.integrator.continue_after_emitter = 0;

    // Corners of the six faces, four per face (x, y, z), in the order of the quad that the
    // triangles below split: corners 0-1-2 and 0-2-3.
    const float faces[6][12] = {
        {-1, -1, -2, 1, -1, -2, 1, 1, -2, -1, 1, -2},    // +z, the front face, towards the camera
        {-1, -1, -3, -1, 1, -3, 1, 1, -3, 1, -1, -3},    // -z, the back face
        {1, -1, -3, 1, 1, -3, 1, 1, -2, 1, -1, -2},      // +x
        {-1, -1, -3, -1, -1, -2, -1, 1, -2, -1, 1, -3},  // -x
        {-1, 1, -3, -1, 1, -2, 1, 1, -2, 1, 1, -3},      // +y
        {-1, -1, -3, 1, -1, -3, 1, -1, -2, -1, -1, -2},  // -y
    };
    // Outward normal of each face, in the same order.
    const float face_normals[6][3] = {
        {0, 0, 1}, {0, 0, -1}, {1, 0, 0}, {-1, 0, 0}, {0, 1, 0}, {0, -1, 0}};
    const uint32_t quad_triangles[6] = {0, 1, 2, 0, 2, 3};

    std::vector<float> slab_vertices;
    std::vector<float> slab_normals;
    std::vector<uint32_t> slab_triangles;
    for (int f = 0; f < 6; f++) {
      const uint32_t first = uint32_t(4 * f);
      for (int c = 0; c < 4; c++) {
        for (int k = 0; k < 3; k++) {
          slab_vertices.push_back(faces[f][3 * c + k]);
          slab_normals.push_back(face_normals[f][k]);
        }
      }
      for (const uint32_t index : quad_triangles) {
        slab_triangles.push_back(first + index);
      }
    }

    // The emitter: a square at z = -6, facing the camera, with flat shading.
    const float h = EMITTER_HALF_SIZE;
    const float emitter_vertices[12] = {-h, -h, -6, h, -h, -6, h, h, -6, -h, h, -6};
    const uint32_t emitter_triangles[6] = {0, 1, 2, 0, 2, 3};

    // Per triangle: the corner normals of the slab (zero for the emitter, which does not use
    // them). The vertices go to Embree only (painterly/kernel/globals.h).
    const int slab_count = int(slab_triangles.size() / 3);
    const int emitter_count = int(sizeof(emitter_triangles) / sizeof(emitter_triangles[0]) / 3);
    for (int t = 0; t < slab_count; t++) {
      for (int k = 0; k < 3; k++) {
        const uint32_t v = slab_triangles[3 * t + k];
        for (int i = 0; i < 3; i++) {
          tri_corner_normals.push_back(slab_normals[3 * v + i]);
        }
      }
      tri_material.push_back(0);
    }
    for (int t = 0; t < emitter_count; t++) {
      for (int i = 0; i < PAINTERLY_TRIANGLE_CORNERS * PAINTERLY_POINT_FLOATS; i++) {
        tri_corner_normals.push_back(0.0f);
      }
      tri_material.push_back(1);
    }

    // Glass lobe with the reference IOR (material 0), and a zero-albedo emitter (material 1).
    KernelPainterlyLobe glass{};
    glass.kind = LOBE_GLASS;
    glass.weight = make_double3(1.0);
    glass.ior = Fixture::GLASS_IOR;
    lobes.push_back(glass);
    KernelPainterlyLobe absorber{};
    absorber.kind = LOBE_DIFFUSE;
    absorber.weight = make_double3(0.0);
    lobes.push_back(absorber);

    KernelPainterlyMaterial glass_material{};
    glass_material.lobe_offset = 0;
    glass_material.num_lobes = 1;
    glass_material.cycles_shader = -1;
    materials.push_back(glass_material);
    KernelPainterlyMaterial emitter_material{};
    emitter_material.lobe_offset = 1;
    emitter_material.num_lobes = 1;
    emitter_material.emission = make_double3(EMITTER_EMISSION);
    emitter_material.cycles_shader = -1;
    materials.push_back(emitter_material);

    // Two objects with the identity transform: object 0 is the slab, object 1 the emitter.
    const float identity[12] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0};
    for (int o = 0; o < 2; o++) {
      KernelPainterlyObject object{};
      painterly_normal_matrix(identity, object.normal_to_world);
      object.mesh = o;
      object.object_id = o;
      objects.push_back(object);
    }
    KernelPainterlyMesh slab_mesh{};
    slab_mesh.tri_offset = 0;
    slab_mesh.num_tris = slab_count;
    slab_mesh.has_corner_normals = 1;
    meshes.push_back(slab_mesh);
    KernelPainterlyMesh emitter_mesh{};
    emitter_mesh.tri_offset = slab_count;
    emitter_mesh.num_tris = emitter_count;
    emitter_mesh.has_corner_normals = 0;
    meshes.push_back(emitter_mesh);

    // Embree copies the geometry. The scene keeps no pointer into these vectors.
    const PainterlyEmbreeMeshInput mesh_inputs[2] = {
        {slab_vertices.data(),
         slab_vertices.size() / 3,
         slab_triangles.data(),
         size_t(slab_count)},
        {emitter_vertices, 4, emitter_triangles, size_t(emitter_count)}};
    const PainterlyEmbreeObjectInput object_inputs[2] = {{0, identity}, {1, identity}};
    bvh.reset(painterly_embree_scene_create(mesh_inputs, 2, object_inputs, 2));

    // No analytic primitives and no suns: their arrays stay empty, so globals gets null for them.
    bind_globals(bvh.get());
  }
};

}  // namespace

TEST_CASE("painterly path: 100 consecutive pixels of the image chain give finite radiance")
{
  Fixture fixture(CHAIN_IMAGE, IMAGE_LANE_LENGTH);
  std::vector<PainterlyPathVertex> scratch(painterly_scratch_vertices(fixture.data.integrator));
  uint64_t K = painterly_chain_start(fixture.data.integrator, 0, 0, 0);

  for (int i = 0; i < CHAIN_TEST_PIXELS; i++) {
    const PainterlyPathResult result = painterly_trace_pixel(
        fixture.kg(), row_of(i), col_of(i), 0, &K, scratch.data());
    CHECK(std::isfinite(result.radiance.x));
    CHECK(std::isfinite(result.radiance.y));
    CHECK(std::isfinite(result.radiance.z));
  }
}

TEST_CASE("painterly path: K advances by the number of diffuse vertices")
{
  Fixture fixture(CHAIN_IMAGE, IMAGE_LANE_LENGTH);
  std::vector<PainterlyPathVertex> scratch(painterly_scratch_vertices(fixture.data.integrator));
  uint64_t K = painterly_chain_start(fixture.data.integrator, 0, 0, 0);

  uint64_t diffuse_total = 0;
  for (int i = 0; i < CHAIN_TEST_PIXELS; i++) {
    clear_scratch(scratch);
    const uint64_t K_before = K;
    const PainterlyPathResult result = painterly_trace_pixel(
        fixture.kg(), row_of(i), col_of(i), 0, &K, scratch.data());
    const uint64_t diffuse = uint64_t(count_kind(scratch, VERTEX_DIFFUSE));
    CHECK(K - K_before == diffuse);
    CHECK(result.k_consumed == diffuse);
    diffuse_total += diffuse;
  }
  // The walk must include diffuse bounces, or the equality above holds trivially.
  CHECK(diffuse_total > 0);
}

TEST_CASE(
    "painterly path: max_depth = 1 gives emission * gain on light primary hits and 0 elsewhere")
{
  Fixture fixture(CHAIN_IMAGE, IMAGE_LANE_LENGTH);
  fixture.data.integrator.max_depth = 1;
  const PainterlyGlobals kg = fixture.kg();
  std::vector<PainterlyPathVertex> scratch(painterly_scratch_vertices(fixture.data.integrator));
  const double expected = Fixture::LIGHT_EMISSION * fixture.data.integrator.emission_gain;

  int light_pixels = 0;
  for (int row = 0; row < Fixture::HEIGHT; row++) {
    for (int col = 0; col < Fixture::WIDTH; col++) {
      uint64_t K = 0;
      const PainterlyPathResult result = painterly_trace_pixel(
          kg, row, col, 0, &K, scratch.data());
      if (analytic_index(primary_hit(kg, row, col, 0)) == LIGHT) {
        light_pixels++;
        CHECK(result.radiance.x == expected);
        CHECK(result.radiance.y == expected);
        CHECK(result.radiance.z == expected);
      }
      else {
        CHECK(result.radiance.x == 0.0);
        CHECK(result.radiance.y == 0.0);
        CHECK(result.radiance.z == 0.0);
      }
    }
  }
  REQUIRE(light_pixels > 0);
}

TEST_CASE(
    "painterly path: a spot ghost sphere emits on its axis, not outside its cone, and is "
    "unchanged when disabled")
{
  Fixture fixture(CHAIN_IMAGE, IMAGE_LANE_LENGTH);
  fixture.data.integrator.max_depth = 1;
  const PainterlyGlobals kg = fixture.kg();
  std::vector<PainterlyPathVertex> scratch(painterly_scratch_vertices(fixture.data.integrator));
  const double expected = Fixture::LIGHT_EMISSION * fixture.data.integrator.emission_gain;

  // The axis points from the light's centre to the camera at the origin. The cone has a hard edge
  // (blend = 0), so a light pixel is lit iff its normal lies inside the cone (SPEC §5).
  const double3 axis = normalize(make_double3(0.0) - fixture.analytic[LIGHT].a);
  const double cos_half = std::cos(SPOT_HALF_ANGLE);
  fixture.analytic[LIGHT].spot = KernelPainterlySpotProfile{1, axis, cos_half, 0.0};

  int light_pixels = 0;
  bool outside_seen = false;
  double best_cos = -std::numeric_limits<double>::infinity();
  double radiance_on_axis = 0.0;
  for (int row = 0; row < Fixture::HEIGHT; row++) {
    for (int col = 0; col < Fixture::WIDTH; col++) {
      const PrimaryHit h = primary_hit(kg, row, col, 0);
      if (analytic_index(h) != LIGHT) {
        continue;
      }
      // The normal at the hit point, from the true centre (SPEC §5).
      const double3 P = h.ray.o + h.ray.d * h.isect.t;
      const double cos_angle = dot(painterly_analytic_normal(fixture.analytic[LIGHT], P), axis);

      uint64_t K = 0;
      const PainterlyPathResult result = painterly_trace_pixel(
          kg, row, col, 0, &K, scratch.data());
      const double want = (cos_angle > cos_half) ? expected : 0.0;
      CHECK(result.radiance.x == want);
      CHECK(result.radiance.y == want);
      CHECK(result.radiance.z == want);

      light_pixels++;
      outside_seen = outside_seen || (cos_angle <= cos_half);
      if (cos_angle > best_cos) {
        best_cos = cos_angle;
        radiance_on_axis = result.radiance.x;
      }
    }
  }
  REQUIRE(light_pixels > 0);
  // The light pixel nearest the axis is on the axis: it emits emission * gain exactly.
  CHECK(radiance_on_axis == expected);
  // Some light pixel lies outside the cone, and it gives 0.
  CHECK(outside_seen);

  // A disabled spot is ignored: every light pixel emits emission * gain.
  fixture.analytic[LIGHT].spot.enabled = 0;
  for (int row = 0; row < Fixture::HEIGHT; row++) {
    for (int col = 0; col < Fixture::WIDTH; col++) {
      if (analytic_index(primary_hit(kg, row, col, 0)) != LIGHT) {
        continue;
      }
      uint64_t K = 0;
      const PainterlyPathResult result = painterly_trace_pixel(
          kg, row, col, 0, &K, scratch.data());
      CHECK(result.radiance.x == expected);
      CHECK(result.radiance.y == expected);
      CHECK(result.radiance.z == expected);
    }
  }
}

TEST_CASE("painterly spot attenuation: cone edge, blend region, hard edge and disabled spot")
{
  KernelPainterlySpotProfile spot{1, make_double3(0.0, 0.0, 1.0), 0.5, 0.5};
  // f = (0.625 - 0.5) / ((1 - 0.5) * 0.5) = 0.5, and 3 * 0.25 - 2 * 0.25 * 0.5 = 0.5: all of these
  // are exact in binary.
  CHECK(painterly_spot_attenuation(spot, make_double3(0.0, 0.0, 0.625)) == 0.5);
  // f = 2 is clamped to 1.
  CHECK(painterly_spot_attenuation(spot, make_double3(0.0, 0.0, 1.0)) == 1.0);
  // f = 0 at the cone edge.
  CHECK(painterly_spot_attenuation(spot, make_double3(0.0, 0.0, 0.5)) == 0.0);
  // f < 0 outside the cone.
  CHECK(painterly_spot_attenuation(spot, make_double3(0.0, 0.0, -1.0)) == 0.0);

  // blend = 0 is a hard edge: 1 iff dot > cos_half_angle.
  spot.blend = 0.0;
  CHECK(painterly_spot_attenuation(spot, make_double3(0.0, 0.0, 0.625)) == 1.0);
  CHECK(painterly_spot_attenuation(spot, make_double3(0.0, 0.0, 0.5)) == 0.0);

  // A disabled spot is isotropic.
  spot.enabled = 0;
  CHECK(painterly_spot_attenuation(spot, make_double3(0.0, 0.0, -1.0)) == 1.0);
}

TEST_CASE("painterly path: two_sided does not change the exit of a glass slab (SPEC §6)")
{
  const Fixture reference(CHAIN_IMAGE, IMAGE_LANE_LENGTH);
  const GlassSlabScene one_sided(reference.data, 0);
  const GlassSlabScene two_sided(reference.data, 1);
  REQUIRE(one_sided.bvh != nullptr);
  REQUIRE(two_sided.bvh != nullptr);

  // The emitter's emission times the gain: a path that exits towards it gives this value.
  const double expected = GlassSlabScene::EMITTER_EMISSION *
                          reference.data.integrator.emission_gain;
  std::vector<PainterlyPathVertex> scratch(painterly_scratch_vertices(reference.data.integrator));
  int reached_emitter = 0;
  int exits_elsewhere = 0;
  for (int row = 0; row < Fixture::HEIGHT; row++) {
    for (int col = 0; col < Fixture::WIDTH; col++) {
      uint64_t K_one = 0;
      uint64_t K_two = 0;
      const PainterlyPathResult a = painterly_trace_pixel(
          one_sided.kg(), row, col, 0, &K_one, scratch.data());
      const PainterlyPathResult b = painterly_trace_pixel(
          two_sided.kg(), row, col, 0, &K_two, scratch.data());
      // Exact equality: the glass lobe ignores two_sided, so the exit is the same bit for bit.
      CHECK(a.radiance.x == b.radiance.x);
      CHECK(a.radiance.y == b.radiance.y);
      CHECK(a.radiance.z == b.radiance.z);
      CHECK((a.radiance.x == 0.0 || a.radiance.x == expected));
      if (a.radiance.x == expected) {
        reached_emitter++;
      }
      else {
        exits_elsewhere++;
      }
    }
  }
  // Both outcomes occur, so the equality above is not trivial.
  CHECK(reached_emitter > 0);
  CHECK(exits_elsewhere > 0);
}

// A mirror plane at z = -0.5 and an emitter plane at z = 5.5, behind the camera and facing it. The
// camera is a pinhole at the origin looking down -z, so every camera ray hits the mirror (unit
// direction, distance 0.5 * z_inv), and the mirror reflects it back along +z towards the emitter,
// which is 6.0 further on. No camera ray can see the emitter, so only a bounce reaches it. The
// camera clip is (clip_start, clip_end), and the scene is the fixture's chain, with no jitter.
struct MirrorBounceScene : SmallpaintSceneFixture {
  static constexpr double MIRROR_Z = -0.5;
  static constexpr double EMITTER_Z = 5.5;

  MirrorBounceScene(const double clip_start, const double clip_end)
      : SmallpaintSceneFixture(CHAIN_IMAGE, IMAGE_LANE_LENGTH)
  {
    analytic.clear();
    materials.clear();
    lobes.clear();
    const double3 white = make_double3(1.0);
    const double3 black = make_double3(0.0);
    const int mirror = add_material(LOBE_MIRROR, white, 0.0, black);
    const int emitter = add_material(
        LOBE_DIFFUSE, black, 0.0, make_double3(Fixture::LIGHT_EMISSION));
    // n.p + d = 0: the mirror is z = MIRROR_Z with normal +z, the emitter z = EMITTER_Z with
    // normal -z.
    add_plane(mirror, make_double3(0.0, 0.0, 1.0), -MIRROR_Z);
    add_plane(emitter, make_double3(0.0, 0.0, -1.0), EMITTER_Z);

    // A pinhole with the test_camera.cpp matrix for 32 px: camera point (X / 16 - 1, 1 - Y / 16,
    // -1) for raster point (X, Y).
    data.cam.type = PAINTERLY_CAMERA_PERSPECTIVE;
    data.cam.jitter = 0.0;
    const double raster_to_camera[16] = {1.0 / 16.0,
                                         0.0,
                                         0.0,
                                         -1.0,
                                         0.0,
                                         -1.0 / 16.0,
                                         0.0,
                                         1.0,
                                         0.0,
                                         0.0,
                                         0.0,
                                         -1.0,
                                         0.0,
                                         0.0,
                                         0.0,
                                         1.0};
    for (int i = 0; i < 16; i++) {
      data.cam.raster_to_camera[i] = raster_to_camera[i];
    }
    const double camera_to_world[12] = {
        1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0};
    for (int i = 0; i < 12; i++) {
      data.cam.camera_to_world[i] = camera_to_world[i];
    }
    data.cam.clip_start = clip_start;
    data.cam.clip_end = clip_end;

    data.background.radiance = make_double3(1.0, 2.0, 3.0);
    bind_globals(nullptr);
  }
};

TEST_CASE(
    "the camera clip limits only the first intersection: a bounce past clip_end still hits (R8)")
{
  const MirrorBounceScene unclipped(0.0, 1.0e30);
  const MirrorBounceScene clip_end_one(0.0, 1.0);
  const MirrorBounceScene clip_end_quarter(0.0, 0.25);
  // The same scene with no analytic primitives: every ray misses, which gives the background only.
  MirrorBounceScene miss(0.0, 1.0e30);
  miss.globals.num_analytic = 0;

  std::vector<PainterlyPathVertex> scratch(painterly_scratch_vertices(unclipped.data.integrator));
  uint64_t K = 0;
  const PainterlyPathResult background = painterly_trace_pixel(
      miss.kg(), 0, 0, 0, &K, scratch.data());
  // The emitter's emission times the gain: a path that bounces to the emitter gives this value.
  const double emitted = Fixture::LIGHT_EMISSION * Fixture::EMISSION_GAIN;

  int reached = 0;
  for (int row = 0; row < Fixture::HEIGHT; row++) {
    for (int col = 0; col < Fixture::WIDTH; col++) {
      uint64_t K_full = 0;
      uint64_t K_one = 0;
      uint64_t K_quarter = 0;
      const PainterlyPathResult full = painterly_trace_pixel(
          unclipped.kg(), row, col, 0, &K_full, scratch.data());
      const PainterlyPathResult one = painterly_trace_pixel(
          clip_end_one.kg(), row, col, 0, &K_one, scratch.data());
      const PainterlyPathResult quarter = painterly_trace_pixel(
          clip_end_quarter.kg(), row, col, 0, &K_quarter, scratch.data());
      // clip_end = 1 limits the camera ray, which hits the mirror at distance 0.5 * z_inv < 1, so
      // the bounce is not limited: the pixel is bit for bit the unclipped one.
      CHECK(one.radiance.x == full.radiance.x);
      CHECK(one.radiance.y == full.radiance.y);
      CHECK(one.radiance.z == full.radiance.z);
      // clip_end = 0.25 is shorter than the mirror distance, so the camera ray misses: background.
      CHECK(quarter.radiance.x == background.radiance.x);
      CHECK(quarter.radiance.y == background.radiance.y);
      CHECK(quarter.radiance.z == background.radiance.z);
      if (full.radiance.x == emitted) {
        reached++;
      }
    }
  }
  // The far emitter was reached by the bounce, so the equality above is not trivial.
  CHECK(reached > 0);
  CHECK(background.radiance.x == 2.0);
}

// A transparent sheet at depth sheet_depth and an emitter at depth emitter_depth, both planes
// facing the camera, which is the 32 px pinhole of MirrorBounceScene with clip (0, clip_end). A
// plane at depth D is z = -D, so along any unit camera ray the distance to it is D / |dz| = D *
// z_inv, and the camera clip (0, clip_end) limits the depth to clip_end. The bounce mode is a
// parameter (both modes take the same camera path clip, SPEC §7), continue_after_emitter = 0,
// transparent_max_depth = 4. Every pixel's camera ray crosses the sheet.
struct SheetClipScene : SmallpaintSceneFixture {
  SheetClipScene(const double sheet_depth,
                 const double emitter_depth,
                 const double clip_end,
                 const int bounce)
      : SmallpaintSceneFixture(CHAIN_IMAGE, IMAGE_LANE_LENGTH)
  {
    analytic.clear();
    materials.clear();
    lobes.clear();
    const double3 white = make_double3(1.0);
    const double3 black = make_double3(0.0);
    const int sheet = add_material(LOBE_TRANSPARENT, white, 0.0, black);
    const int emitter = add_material(
        LOBE_DIFFUSE, black, 0.0, make_double3(Fixture::LIGHT_EMISSION));
    // n.p + d = 0 with n = (0, 0, 1) and d = D is the plane z = -D.
    add_plane(sheet, make_double3(0.0, 0.0, 1.0), sheet_depth);
    add_plane(emitter, make_double3(0.0, 0.0, 1.0), emitter_depth);

    data.cam.type = PAINTERLY_CAMERA_PERSPECTIVE;
    data.cam.jitter = 0.0;
    const double raster_to_camera[16] = {1.0 / 16.0,
                                         0.0,
                                         0.0,
                                         -1.0,
                                         0.0,
                                         -1.0 / 16.0,
                                         0.0,
                                         1.0,
                                         0.0,
                                         0.0,
                                         0.0,
                                         -1.0,
                                         0.0,
                                         0.0,
                                         0.0,
                                         1.0};
    for (int i = 0; i < 16; i++) {
      data.cam.raster_to_camera[i] = raster_to_camera[i];
    }
    const double camera_to_world[12] = {
        1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0};
    for (int i = 0; i < 12; i++) {
      data.cam.camera_to_world[i] = camera_to_world[i];
    }
    data.cam.clip_start = 0.0;
    data.cam.clip_end = clip_end;

    data.integrator.bounce = bounce;
    data.integrator.transparent_max_depth = 4;
    data.integrator.continue_after_emitter = 0;
    data.background.radiance = make_double3(1.0, 2.0, 3.0);
    bind_globals(nullptr);
  }
};

TEST_CASE(
    "painterly camera clip through a transparent sheet: the clip is measured from the camera "
    "(Cycles, shade_surface.h:573-576), so an emitter past clip_end is not seen (R8)")
{
  // Both bounce modes: in smallpaint the sheet counts against max_depth, so depth 1 at the
  // emitter, and the camera path is tracked by a flag, not by depth (SPEC §7).
  for (const int bounce : {BOUNCE_CYCLES, BOUNCE_SMALLPAINT}) {
    // Sheet at depth 1, emitter at depth 2, clip_end 1.5. The sheet is inside the clip, the
    // emitter is outside it (2 > 1.5), and the emitter is 1 past the sheet (1 < 1.5). A
    // per-segment clip would see the emitter, so this fails if the clip restarts at each
    // transparent continuation.
    const SheetClipScene sheet(1.0, 2.0, 1.5, bounce);
    // The same camera with no analytic primitives: every ray misses, which gives the background.
    SheetClipScene miss(1.0, 2.0, 1.5, bounce);
    miss.globals.num_analytic = 0;

    std::vector<PainterlyPathVertex> scratch(painterly_scratch_vertices(sheet.data.integrator));
    uint64_t K = 0;
    const PainterlyPathResult background = painterly_trace_pixel(
        miss.kg(), 0, 0, 0, &K, scratch.data());
    // A miss gives background * emission_gain (SPEC §6): (1, 2, 3) * 2.
    CHECK(background.radiance.x == 1.0 * Fixture::EMISSION_GAIN);
    CHECK(background.radiance.y == 2.0 * Fixture::EMISSION_GAIN);
    CHECK(background.radiance.z == 3.0 * Fixture::EMISSION_GAIN);

    for (int row = 0; row < Fixture::HEIGHT; row++) {
      for (int col = 0; col < Fixture::WIDTH; col++) {
        uint64_t K_sheet = 0;
        const PainterlyPathResult r = painterly_trace_pixel(
            sheet.kg(), row, col, 0, &K_sheet, scratch.data());
        CHECK(r.radiance.x == background.radiance.x);
        CHECK(r.radiance.y == background.radiance.y);
        CHECK(r.radiance.z == background.radiance.z);
      }
    }
  }
}

TEST_CASE(
    "painterly camera clip through a transparent sheet: an emitter inside clip_end behind the "
    "sheet is seen (R8)")
{
  // Both bounce modes. Sheet at depth 1, emitter at depth 1.2, clip_end 1.5: the emitter is inside
  // the clip.
  const double emitted = Fixture::LIGHT_EMISSION * Fixture::EMISSION_GAIN;
  for (const int bounce : {BOUNCE_CYCLES, BOUNCE_SMALLPAINT}) {
    const SheetClipScene seen(1.0, 1.2, 1.5, bounce);

    std::vector<PainterlyPathVertex> scratch(painterly_scratch_vertices(seen.data.integrator));
    int reached = 0;
    for (int row = 0; row < Fixture::HEIGHT; row++) {
      for (int col = 0; col < Fixture::WIDTH; col++) {
        uint64_t K_seen = 0;
        const PainterlyPathResult r = painterly_trace_pixel(
            seen.kg(), row, col, 0, &K_seen, scratch.data());
        // The sheet passes its lobe weight (1) times the emitter's emission, unchanged.
        CHECK(r.radiance.x == emitted);
        CHECK(r.radiance.y == emitted);
        CHECK(r.radiance.z == emitted);
        if (r.radiance.x == emitted) {
          reached++;
        }
      }
    }
    // Every pixel crosses the sheet and reaches the emitter, so the equality above is not trivial.
    CHECK(reached == Fixture::WIDTH * Fixture::HEIGHT);
  }
}

TEST_CASE(
    "painterly background: a miss gives background * gain, plus each sun whose disk holds the "
    "direction")
{
  Fixture fixture(CHAIN_IMAGE, IMAGE_LANE_LENGTH);
  fixture.globals.num_analytic = 0;  // Every ray misses.
  fixture.data.background.radiance = make_double3(1.0, 2.0, 3.0);
  const PainterlyGlobals kg = fixture.kg();
  std::vector<PainterlyPathVertex> scratch(painterly_scratch_vertices(fixture.data.integrator));
  ShaderData sd{};

  // No suns: a miss gives 0.0 + background * gain (SPEC §6), so (2, 4, 6).
  for (int row = 0; row < Fixture::HEIGHT; row++) {
    for (int col = 0; col < Fixture::WIDTH; col++) {
      uint64_t K = 0;
      const PainterlyPathResult result = painterly_trace_pixel(
          kg, row, col, 0, &K, scratch.data());
      CHECK(result.radiance.x == 2.0);
      CHECK(result.radiance.y == 4.0);
      CHECK(result.radiance.z == 6.0);
    }
  }

  // One sun whose disk is centred on -z. Its radiance adds to the background in sun order.
  fixture.suns.push_back(KernelPainterlySun{
      make_double3(0.0, 0.0, -1.0), std::cos(SUN_HALF_ANGLE), make_double3(10.0, 20.0, 30.0)});
  fixture.globals.suns = fixture.suns.data();
  fixture.data.background.num_suns = 1;
  const double3 inside = painterly_background_radiance(kg, make_double3(0.0, 0.0, -1.0), &sd);
  CHECK(inside.x == 11.0);
  CHECK(inside.y == 22.0);
  CHECK(inside.z == 33.0);
  // Outside the disk, only the background remains.
  const double3 outside = painterly_background_radiance(kg, make_double3(1.0, 0.0, 0.0), &sd);
  CHECK(outside.x == 1.0);
  CHECK(outside.y == 2.0);
  CHECK(outside.z == 3.0);
}

TEST_CASE("painterly primary object id: the object of the unjittered primary hit, or -1 on a miss")
{
  Fixture fixture(CHAIN_IMAGE, IMAGE_LANE_LENGTH);
  const PainterlyGlobals kg = fixture.kg();

  // The reference scene is closed, so every primary ray hits an object (SPEC §9).
  int light_pixels = 0;
  for (int row = 0; row < Fixture::HEIGHT; row++) {
    for (int col = 0; col < Fixture::WIDTH; col++) {
      const int id = painterly_primary_object_id(kg, row, col);
      CHECK(id >= 0);
      CHECK(id <= LIGHT);
      if (id == LIGHT) {
        light_pixels++;
      }
    }
  }
  CHECK(light_pixels > 0);

  // An empty scene is missed by every ray.
  fixture.globals.num_analytic = 0;
  CHECK(painterly_primary_object_id(kg, Fixture::HEIGHT / 2, Fixture::WIDTH / 2) ==
        PAINTERLY_OBJECT_ID_MISS);
}

TEST_CASE("painterly lobe selection: one lobe is unchanged, a zero-luminance lobe is never chosen")
{
  Fixture fixture(CHAIN_IMAGE, IMAGE_LANE_LENGTH);
  // Lobes 0 (one lobe), 1-2 (a zero-luminance diffuse and a unit mirror) and 3-4 (two equal
  // lobes). Each material points at its own lobes.
  std::vector<KernelPainterlyLobe> lobes(5);
  lobes[0] = KernelPainterlyLobe{LOBE_MIRROR, make_double3(0.5, 0.25, 0.125), 0.0};
  lobes[1] = KernelPainterlyLobe{LOBE_DIFFUSE, make_double3(0.0), 0.0};
  lobes[2] = KernelPainterlyLobe{LOBE_MIRROR, make_double3(1.0), 0.0};
  lobes[3] = KernelPainterlyLobe{LOBE_MIRROR, make_double3(1.0), 0.0};
  lobes[4] = KernelPainterlyLobe{LOBE_DIFFUSE, make_double3(1.0), 0.0};
  const KernelPainterlyMaterial single{0, 1, make_double3(0.0), -1};
  const KernelPainterlyMaterial zero_and_mirror{1, 2, make_double3(0.0), -1};
  const KernelPainterlyMaterial equal_pair{3, 2, make_double3(0.0), -1};

  PainterlyGlobalsCPU kg = fixture.globals;
  kg.lobes = lobes.data();

  bool mirror_seen = false;
  bool diffuse_seen = false;
  for (int row = 0; row < Fixture::HEIGHT; row++) {
    for (int col = 0; col < Fixture::WIDTH; col++) {
      // One lobe: returned unchanged, with no draw (p = 1).
      const KernelPainterlyLobe a = painterly_select_lobe(
          &kg, lobes.data() + single.lobe_offset, single.num_lobes, row, col, 0, 0);
      CHECK(a.kind == LOBE_MIRROR);
      CHECK(a.weight.x == 0.5);
      CHECK(a.weight.y == 0.25);
      CHECK(a.weight.z == 0.125);

      // The zero-luminance lobe is never chosen, and the chosen lobe has p = 1, so its weight is
      // unchanged.
      const KernelPainterlyLobe b = painterly_select_lobe(&kg,
                                                          lobes.data() +
                                                              zero_and_mirror.lobe_offset,
                                                          zero_and_mirror.num_lobes,
                                                          row,
                                                          col,
                                                          0,
                                                          0);
      CHECK(b.kind == LOBE_MIRROR);
      CHECK(b.weight.x == 1.0);
      CHECK(b.weight.y == 1.0);
      CHECK(b.weight.z == 1.0);

      // Two equal lobes: p = 1/2 for each, so the weight doubles. Both kinds occur over pixels.
      const KernelPainterlyLobe c = painterly_select_lobe(
          &kg, lobes.data() + equal_pair.lobe_offset, equal_pair.num_lobes, row, col, 0, 0);
      CHECK(c.weight.x == 2.0);
      CHECK(c.weight.y == 2.0);
      CHECK(c.weight.z == 2.0);
      mirror_seen = mirror_seen || (c.kind == LOBE_MIRROR);
      diffuse_seen = diffuse_seen || (c.kind == LOBE_DIFFUSE);
    }
  }
  CHECK(mirror_seen);
  CHECK(diffuse_seen);
}

TEST_CASE(
    "painterly triangle normal: corner normals map through a mirrored, scaled, sheared object")
{
  // object_to_world = [A | t] with A = [[0, 2, 0], [1, 0, 0.5], [0, 0, 4]] and t = (1, -2, 3)
  // (TQ.1 F21). A swaps x and y, which mirrors (det A = -8), scales by 2 and 4, and shears z into
  // y. Its normal matrix (A^-1)^T = cofactor(A) / det A is [[0, 0.5, 0], [1, 0, 0],
  // [-0.125, 0, 0.25]]. It is not symmetric, so a transposed matrix gives another normal, and
  // painterly_normal_matrix forms it exactly: every cofactor is a small integer, and its quotient
  // by -8 is dyadic.
  // Triangle 1 has the corner normals n0 = (1, 0, 0), n1 = (0, 1, 0) and n2 = (0, 0, 1). The hit
  // has u = 0.25 and v = 0.125, so n = 0.625 n0 + 0.25 n1 + 0.125 n2 = (0.625, 0.25, 0.125) in
  // object space. Its components differ, so swapped weights give another normal. In world space
  // (A^-1)^T n = (0.125, 0.625, -0.046875). Every product and sum of this derivation is exact in
  // binary64, so the shading normal is normalize() of that vector, bit for bit. Triangle 0 has
  // the corner normal (0, 0, 1) at every corner, so a lookup that ignored the hit's triangle would
  // give normalize((0, 0, 0.25)).
  const float object_to_world[12] = {
      0.0f, 2.0f, 0.0f, 1.0f, 1.0f, 0.0f, 0.5f, -2.0f, 0.0f, 0.0f, 4.0f, 3.0f};
  KernelPainterlyObject object{};
  painterly_normal_matrix(object_to_world, object.normal_to_world);
  object.mesh = 0;
  object.object_id = 0;
  KernelPainterlyMesh mesh{};
  mesh.tri_offset = 0;
  mesh.num_tris = 2;
  mesh.has_corner_normals = 1;
  // n0, n1 and n2 of triangle 0, then of triangle 1.
  const std::vector<float> corner_normals = {0, 0, 1, 0, 0, 1, 0, 0, 1, 1, 0, 0, 0, 1, 0, 0, 0, 1};
  PainterlyGlobalsCPU globals{};
  globals.objects = &object;
  globals.num_objects = 1;
  globals.meshes = &mesh;
  globals.num_meshes = 1;
  globals.tri_corner_normals = corner_normals.data();

  PainterlyIntersection isect;
  isect.kind = HIT_TRIANGLE;
  isect.index = 0;
  isect.prim = 1;
  isect.u = 0.25f;
  isect.v = 0.125f;
  // two_sided = false: the normal is not flipped, so the ray does not enter the result.
  const PainterlyRay ray{make_double3(0.0, 0.0, 0.0), make_double3(0.0, 0.0, -1.0)};
  const double3 shading_normal = painterly_triangle_shading_normal(&globals, isect, ray, false);
  const double3 expected = normalize(make_double3(0.125, 0.625, -0.046875));
  CHECK(shading_normal.x == expected.x);
  CHECK(shading_normal.y == expected.y);
  CHECK(shading_normal.z == expected.z);
}

// Reference of smallpaint's selection (bounce = smallpaint, SPEC §6) as it was on main: the
// Rec.709 luma of each lobe, the same summation order, and the same uniform choice on a zero
// total. The production code must equal it bit for bit.
static KernelPainterlyLobe reference_luma_select(const PainterlyGlobalsCPU &kg,
                                                 const std::vector<KernelPainterlyLobe> &lobes,
                                                 int row,
                                                 int col,
                                                 int pass,
                                                 int depth)
{
  const int num_lobes = int(lobes.size());
  if (num_lobes == 1) {
    return lobes[0];
  }
  double total = 0.0;
  for (int k = 0; k < num_lobes; k++) {
    total = total + painterly_luminance(lobes[k].weight);
  }
  const double u = painterly_rng_unit(
      kg.data->integrator.seed, PURPOSE_CLOSURE, uint(depth), uint(row), uint(col), uint(pass));
  KernelPainterlyLobe chosen;
  double p;
  if (total == 0.0) {
    chosen = lobes[int(u * num_lobes)];
    p = 1.0 / num_lobes;
  }
  else {
    const double x = u * total;
    int k = num_lobes - 1;
    double cumulative = 0.0;
    for (int i = 0; i < num_lobes; i++) {
      cumulative = cumulative + painterly_luminance(lobes[i].weight);
      if (x < cumulative) {
        k = i;
        break;
      }
    }
    chosen = lobes[k];
    p = painterly_luminance(chosen.weight) / total;
  }
  chosen.weight = chosen.weight / p;
  return chosen;
}

TEST_CASE("painterly lobe selection, bounce = smallpaint: bit-identical to the luma rule of main")
{
  Fixture fixture(CHAIN_IMAGE, IMAGE_LANE_LENGTH);
  // Three lobe sets whose luma and channel means order the lobes differently: a saturated red and
  // a saturated green (luma 0.2126 and 0.7152), a grey and a dark bluish lobe, and a set with a
  // negative channel.
  const std::vector<std::vector<KernelPainterlyLobe>> sets = {
      {KernelPainterlyLobe{LOBE_DIFFUSE, make_double3(1.0, 0.0, 0.0), 0.0},
       KernelPainterlyLobe{LOBE_MIRROR, make_double3(0.0, 1.0, 0.0), 0.0}},
      {KernelPainterlyLobe{LOBE_DIFFUSE, make_double3(0.5), 0.0},
       KernelPainterlyLobe{LOBE_MIRROR, make_double3(0.1, 0.1, 0.4), 0.0},
       KernelPainterlyLobe{LOBE_DIFFUSE, make_double3(0.0), 0.0}},
      {KernelPainterlyLobe{LOBE_MIRROR, make_double3(-1.0, 1.0, 0.5), 0.0},
       KernelPainterlyLobe{LOBE_DIFFUSE, make_double3(0.3, -0.2, 0.9), 0.0}},
  };
  for (const std::vector<KernelPainterlyLobe> &set : sets) {
    std::vector<KernelPainterlyLobe> lobes = set;
    PainterlyGlobalsCPU kg = fixture.globals;
    kg.lobes = lobes.data();
    KernelPainterlyData data = *fixture.globals.data;
    data.integrator.bounce = BOUNCE_SMALLPAINT;
    kg.data = &data;
    for (int row = 0; row < Fixture::HEIGHT; row++) {
      for (int col = 0; col < Fixture::WIDTH; col++) {
        for (int depth = 0; depth < 2; depth++) {
          const KernelPainterlyLobe got = painterly_select_lobe(
              &kg, lobes.data(), int(lobes.size()), row, col, 0, depth);
          const KernelPainterlyLobe want = reference_luma_select(kg, lobes, row, col, 0, depth);
          CHECK(got.kind == want.kind);
          CHECK(got.weight.x == want.weight.x);
          CHECK(got.weight.y == want.weight.y);
          CHECK(got.weight.z == want.weight.z);
        }
      }
    }
  }
}

TEST_CASE("painterly lobe selection, bounce = cycles: channel-mean weights (SPEC §6, R5)")
{
  Fixture fixture(CHAIN_IMAGE, IMAGE_LANE_LENGTH);
  KernelPainterlyData data = *fixture.globals.data;
  data.integrator.bounce = BOUNCE_CYCLES;
  PainterlyGlobalsCPU kg = fixture.globals;
  kg.data = &data;

  // Two unit lobes, red and green. Their channel means are 1/3 each, so p = 0.5 each and the
  // weight doubles. Their luma (0.2126 and 0.7152) would give other probabilities and weights.
  std::vector<KernelPainterlyLobe> red_green = {
      KernelPainterlyLobe{LOBE_DIFFUSE, make_double3(1.0, 0.0, 0.0), 0.0},
      KernelPainterlyLobe{LOBE_MIRROR, make_double3(0.0, 1.0, 0.0), 0.0}};
  // Three equal lobes: p = 1/3 each, so the weight triples.
  std::vector<KernelPainterlyLobe> three_equal(
      3, KernelPainterlyLobe{LOBE_DIFFUSE, make_double3(1.0), 0.0});
  // A negative channel is clamped in the selection only. Lobe 0 has s = (0 + 1 + 1) / 3 = 2/3,
  // lobe 1 has s = 1/3, so p_0 = 2/3 and p_1 = 1/3; its returned weight keeps the negative value.
  std::vector<KernelPainterlyLobe> negative = {
      KernelPainterlyLobe{LOBE_MIRROR, make_double3(-1.0, 1.0, 1.0), 0.0},
      KernelPainterlyLobe{LOBE_DIFFUSE, make_double3(1.0, 0.0, 0.0), 0.0}};
  // Every channel <= 0 in every lobe: the total is 0, so the choice is uniform, with p = 1/2.
  std::vector<KernelPainterlyLobe> all_negative = {
      KernelPainterlyLobe{LOBE_MIRROR, make_double3(-1.0, -1.0, -1.0), 0.0},
      KernelPainterlyLobe{LOBE_DIFFUSE, make_double3(0.0, -2.0, 0.0), 0.0}};
  // One lobe: returned unchanged, with no draw.
  std::vector<KernelPainterlyLobe> single = {
      KernelPainterlyLobe{LOBE_MIRROR, make_double3(0.5, 0.25, 0.125), 0.0}};

  bool red_seen = false;
  bool green_seen = false;
  bool negative_mirror_seen = false;
  bool negative_diffuse_seen = false;
  bool uniform_mirror_seen = false;
  bool uniform_diffuse_seen = false;
  for (int row = 0; row < Fixture::HEIGHT; row++) {
    for (int col = 0; col < Fixture::WIDTH; col++) {
      const KernelPainterlyLobe a = painterly_select_lobe(
          &kg, red_green.data(), int(red_green.size()), row, col, 0, 0);
      CHECK(a.weight.x + a.weight.y + a.weight.z == doctest::Approx(2.0).epsilon(1e-12));
      CHECK((a.weight.x == doctest::Approx(2.0).epsilon(1e-12) ||
             a.weight.y == doctest::Approx(2.0).epsilon(1e-12)));
      red_seen = red_seen || (a.weight.x > 0.0);
      green_seen = green_seen || (a.weight.y > 0.0);

      const KernelPainterlyLobe b = painterly_select_lobe(
          &kg, three_equal.data(), int(three_equal.size()), row, col, 0, 0);
      CHECK(b.weight.x == doctest::Approx(3.0).epsilon(1e-12));
      CHECK(b.weight.y == doctest::Approx(3.0).epsilon(1e-12));
      CHECK(b.weight.z == doctest::Approx(3.0).epsilon(1e-12));

      const KernelPainterlyLobe c = painterly_select_lobe(
          &kg, negative.data(), int(negative.size()), row, col, 0, 0);
      if (c.kind == LOBE_MIRROR) {
        // Chosen with p = 2/3: the weight is (-1, 1, 1) / (2/3), the negative channel kept.
        CHECK(c.weight.x == doctest::Approx(-1.5).epsilon(1e-12));
        CHECK(c.weight.y == doctest::Approx(1.5).epsilon(1e-12));
        CHECK(c.weight.z == doctest::Approx(1.5).epsilon(1e-12));
        negative_mirror_seen = true;
      }
      else {
        // Chosen with p = 1/3: the weight is (1, 0, 0) * 3.
        CHECK(c.weight.x == doctest::Approx(3.0).epsilon(1e-12));
        CHECK(c.weight.y == 0.0);
        CHECK(c.weight.z == 0.0);
        negative_diffuse_seen = true;
      }

      const KernelPainterlyLobe d = painterly_select_lobe(
          &kg, all_negative.data(), int(all_negative.size()), row, col, 0, 0);
      // Uniform choice, p = 1/2: the weight doubles.
      if (d.kind == LOBE_MIRROR) {
        CHECK(d.weight.x == doctest::Approx(-2.0).epsilon(1e-12));
        uniform_mirror_seen = true;
      }
      else {
        CHECK(d.weight.y == doctest::Approx(-4.0).epsilon(1e-12));
        uniform_diffuse_seen = true;
      }

      const KernelPainterlyLobe e = painterly_select_lobe(
          &kg, single.data(), int(single.size()), row, col, 0, 0);
      CHECK(e.kind == LOBE_MIRROR);
      CHECK(e.weight.x == 0.5);
      CHECK(e.weight.y == 0.25);
      CHECK(e.weight.z == 0.125);
    }
  }
  CHECK(red_seen);
  CHECK(green_seen);
  CHECK(negative_mirror_seen);
  CHECK(negative_diffuse_seen);
  CHECK(uniform_mirror_seen);
  CHECK(uniform_diffuse_seen);
}

TEST_CASE(
    "painterly lobe choice, bounce = cycles: the index and p_k with w_k / p_k as the weight "
    "(V1X-GLOSSY)")
{
  Fixture fixture(CHAIN_IMAGE, IMAGE_LANE_LENGTH);
  KernelPainterlyData data = *fixture.globals.data;
  data.integrator.bounce = BOUNCE_CYCLES;
  PainterlyGlobalsCPU kg = fixture.globals;
  kg.data = &data;

  // Two lobes of channel mean 1/2 each: s = 1/2 for both, so p = 1/2 for each (exact in float64).
  // The weight of the chosen lobe is then w_k / p_k = 2 w_k, and p_k times it gives w_k back bit
  // for bit, since 1/2 and 2 are powers of two.
  std::vector<KernelPainterlyLobe> lobes = {
      KernelPainterlyLobe{LOBE_MIRROR, make_double3(1.0, 0.0, 0.5), 0.0},
      KernelPainterlyLobe{LOBE_DIFFUSE, make_double3(0.0, 0.5, 1.0), 0.0}};
  bool index0_seen = false;
  bool index1_seen = false;
  for (int row = 0; row < Fixture::HEIGHT; row++) {
    for (int col = 0; col < Fixture::WIDTH; col++) {
      const PainterlyLobeChoice c = painterly_choose_lobe(
          &kg, lobes.data(), int(lobes.size()), row, col, 0, 0);
      REQUIRE((c.index == 0 || c.index == 1));
      CHECK(c.p == 0.5);
      CHECK(c.lobe.kind == lobes[c.index].kind);
      CHECK(c.lobe.weight.x * c.p == lobes[c.index].weight.x);
      CHECK(c.lobe.weight.y * c.p == lobes[c.index].weight.y);
      CHECK(c.lobe.weight.z * c.p == lobes[c.index].weight.z);
      // painterly_select_lobe is the same choice without the index and p.
      const KernelPainterlyLobe same = painterly_select_lobe(
          &kg, lobes.data(), int(lobes.size()), row, col, 0, 0);
      CHECK(same.kind == c.lobe.kind);
      CHECK(same.weight.x == c.lobe.weight.x);
      index0_seen = index0_seen || (c.index == 0);
      index1_seen = index1_seen || (c.index == 1);
    }
  }
  CHECK(index0_seen);
  CHECK(index1_seen);

  // One lobe: index 0 and p = 1, with no draw.
  const KernelPainterlyLobe single{LOBE_MIRROR, make_double3(0.5, 0.25, 0.125), 0.0};
  const PainterlyLobeChoice one = painterly_choose_lobe(&kg, &single, 1, 0, 0, 0, 0);
  CHECK(one.index == 0);
  CHECK(one.p == 1.0);
  CHECK(one.lobe.weight.x == 0.5);
}

CCL_NAMESPACE_END
