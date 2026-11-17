/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* painterly_svm_shader_setup() (M6b B3, painterly/kernel/svm/shader_data.h) and the Cycles arrays
 * that PainterlyScene::device_update fills for it (decision 6, T6.6:259-281). Every expected value
 * is derived in the test: the dyadic closed forms are written as literals, and the other values
 * repeat the upstream operations on the scene's own vertices.
 *
 * The shader table: painterly_svm_shader_setup reads cycles->shaders (the flags of the shader),
 * which the shader manager (B2) fills later. These tests give the setup a copy of the device
 * scene's Cycles globals with one shader table of their own. */

#include <doctest/doctest.h>

#include <cmath>
#include <cstdint>
#include <vector>

#include "painterly/kernel/svm/shader_data.h"
#include "painterly/scene/device_scene.h"
#include "painterly/scene/scene.h"
#include "painterly/util/math_double3.h"

CCL_NAMESPACE_BEGIN
namespace {

KernelPainterlyLobe diffuse_lobe()
{
  KernelPainterlyLobe lobe{};
  lobe.kind = LOBE_DIFFUSE;
  lobe.weight = make_double3(1.0);
  return lobe;
}

/* The quad of the cases: vertices (0,0,0) (1,0,0) (0,1,0) (1,1,0), triangles (0,1,2) and (3,1,2).
 */
const std::vector<float> QUAD_VERTICES = {
    0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 1.0f, 1.0f, 0.0f};
const std::vector<uint32_t> QUAD_TRIANGLES = {0, 1, 2, 3, 1, 2};
/* object_to_world: the translation (1, 2, 4), row-major 3x4. */
const float TRANSLATE_1_2_4[12] = {
    1.0f, 0.0f, 0.0f, 1.0f, 0.0f, 1.0f, 0.0f, 2.0f, 0.0f, 0.0f, 1.0f, 4.0f};
const double3 TRANSLATION_1_2_4 = make_double3(1.0, 2.0, 4.0);

/* The painterly globals of `ds`, with its Cycles globals replaced by a copy whose shader table
 * holds one shader with the flags `flags` (the table lives in `shader`). */
PainterlyGlobalsCPU globals_with_shader(const PainterlyDeviceScene &ds,
                                        KernelGlobalsCPU &cycles,
                                        KernelShader &shader,
                                        const int flags)
{
  cycles = ds.cycles_globals();
  shader = KernelShader{};
  shader.flags = flags;
  cycles.shaders.data = &shader;
  cycles.shaders.width = 1;
  PainterlyGlobalsCPU view = ds.globals();
  view.cycles = &cycles;
  return view;
}

double3 quad_corner_world(const int vertex)
{
  const float *v = QUAD_VERTICES.data() + 3 * vertex;
  return make_double3(double(v[0]), double(v[1]), double(v[2])) + TRANSLATION_1_2_4;
}

/* Every one of the 16 entries of `m` is zero. */
void check_zero_projection(const ProjectionTransform &m)
{
  for (const float4 *row : {&m.x, &m.y, &m.z, &m.w}) {
    CHECK(row->x == 0.0f);
    CHECK(row->y == 0.0f);
    CHECK(row->z == 0.0f);
    CHECK(row->w == 0.0f);
  }
}

/* Every one of the 16 entries of `m` is `value`. */
void fill_projection(ProjectionTransform &m, const float value)
{
  for (float4 *row : {&m.x, &m.y, &m.z, &m.w}) {
    row->x = value;
    row->y = value;
    row->z = value;
    row->w = value;
  }
}

/* The 4 x 4 raster-to-camera matrix of the perspective and orthographic cases: (x, y) of the
 * raster maps to the image plane z = -1 as (x / 2 - 1, 1 - y / 2). Its 3 x 3 plane part has
 * determinant -1/4, so it is invertible. */
const double RASTER_TO_CAMERA_4X4[16] = {
    0.5, 0.0, 0.0, -1.0, 0.0, -0.5, 0.0, 1.0, 0.0, 0.0, 0.0, -1.0, 0.0, 0.0, 0.0, 1.0};
const double IDENTITY_CAMERA_TO_WORLD[12] = {
    1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0};

}  // namespace

TEST_CASE("painterly svm shader data: a triangle hit carries the mesh's own data")
{
  PainterlyScene scene;
  const int material = scene.add_material({diffuse_lobe()}, make_double3(0.0));
  const int mesh = scene.add_mesh(QUAD_VERTICES, QUAD_TRIANGLES, {material, material}, {}, {}, {});
  scene.add_object(mesh, TRANSLATE_1_2_4, -1);
  PainterlyDeviceScene ds;
  scene.device_update(ds);

  KernelGlobalsCPU cycles;
  KernelShader shader;
  const PainterlyGlobalsCPU globals = globals_with_shader(ds, cycles, shader, SD_BSDF);

  /* The hit: triangle 1 of the mesh, the corners (3, 1, 2), at (u, v) = (0.25, 0.5). Its
   * object-space point is (1 - u - v) v3 + u v1 + v v2 = 0.25 (1, 1, 0) + 0.25 (1, 0, 0) + 0.5 (0,
   * 1, 0) = (0.5, 0.75, 0), so the world point is (1.5, 2.75, 4). The ray comes from z = 8 along
   * -z with t = 4, so P = o + d t is (1.5, 2.75, 4) exactly. */
  const PainterlyRay ray{make_double3(1.5, 2.75, 8.0), make_double3(0.0, 0.0, -1.0)};
  PainterlyIntersection isect;
  isect.t = 4.0;
  isect.kind = HIT_TRIANGLE;
  isect.index = 0;
  isect.prim = 1;
  isect.u = 0.25f;
  isect.v = 0.5f;
  /* The world geometric normal (v1 - v0) x (v2 - v0) of the world corners 3, 1, 2. */
  const double3 c0 = quad_corner_world(3);
  const double3 c1 = quad_corner_world(1);
  const double3 c2 = quad_corner_world(2);
  isect.Ng = cross(c1 - c0, c2 - c0);
  CHECK(isect.Ng.x == 0.0);
  CHECK(isect.Ng.y == 0.0);
  CHECK(isect.Ng.z == -1.0);

  ShaderData sd = {};
  painterly_svm_shader_setup(&globals, ray, isect, 0, &sd);

  /* The derivation of P in double, then rounded as make_float3 does, and the closed form. */
  const double3 P = ray.o + ray.d * isect.t;
  CHECK(sd.P.x == float(P.x));
  CHECK(sd.P.y == float(P.y));
  CHECK(sd.P.z == float(P.z));
  CHECK(sd.P.x == 1.5f);
  CHECK(sd.P.y == 2.75f);
  CHECK(sd.P.z == 4.0f);

  /* The unit incoming direction is -d, and the ray length is t |d| = 4. */
  CHECK(sd.wi.x == 0.0f);
  CHECK(sd.wi.y == 0.0f);
  CHECK(sd.wi.z == 1.0f);
  CHECK(sd.ray_length == 4.0f);

  /* The normal: unsmoothed, so N = normalize(Ng) before the back-face test. The ray comes from
   * the +z side, wi = (0, 0, 1), and Ng = (0, 0, -1): dot(Ng, wi) = -1 < 0, a back face. Cycles'
   * convention (kernel/geom/shader_data.h:116-121) negates N and Ng, so both are (0, 0, 1). */
  const double3 N = normalize(isect.Ng);
  CHECK(sd.N.x == float(-N.x));
  CHECK(sd.N.y == float(-N.y));
  CHECK(sd.N.z == float(-N.z));
  CHECK(sd.N.z == 1.0f);
  CHECK(sd.Ng.x == sd.N.x);
  CHECK(sd.Ng.y == sd.N.y);
  CHECK(sd.Ng.z == sd.N.z);

  /* The object and the global triangle index, and the barycentrics in Embree's convention. */
  CHECK(sd.object == 0);
  CHECK(sd.prim == 1);
  CHECK(sd.type == PRIMITIVE_TRIANGLE);
  CHECK(sd.u == 0.25f);
  CHECK(sd.v == 0.5f);
  CHECK(sd.object_flag == 0);

  /* surface_shader_eval()'s preparation (kernel/svm/collect.h:11-23). */
  CHECK(sd.shader == 0);
  CHECK(sd.flag == (SD_BSDF | SD_BACKFACING));
  CHECK(sd.num_closure == 0);
  CHECK(sd.num_closure_left == MAX_CLOSURE);
  CHECK(sd.lcg_state == 0);
  CHECK(sd.closure_emission_background.x == 0.0f);
  CHECK(sd.closure_emission_background.y == 0.0f);
  CHECK(sd.closure_emission_background.z == 0.0f);
  CHECK(sd.closure_transparent_extinction.x == 0.0f);
  CHECK(sd.closure_transparent_extinction.y == 0.0f);
  CHECK(sd.closure_transparent_extinction.z == 0.0f);

  /* No motion blur (decision 6). dP and dI are the transfer of a zero ray (V1X-BUMP), so zero
   * here. */
  CHECK(sd.time == 0.0f);
  CHECK(sd.ray_dP == 0.0f);
  CHECK(sd.ray_P.x == 0.0f);
  CHECK(sd.ray_P.y == 0.0f);
  CHECK(sd.ray_P.z == 0.0f);
  CHECK(sd.dP == 0.0f);
  CHECK(sd.dI == 0.0f);
  CHECK(sd.du.dx == 0.0f);
  CHECK(sd.du.dy == 0.0f);
  CHECK(sd.dv.dx == 0.0f);
  CHECK(sd.dv.dy == 0.0f);
  /* V1X-BUMP (3ca0d28): dPdu and dPdv are the triangle's edges. The corners (3, 1, 2) have
   * object-space edges v1 - v0 = (0, -1, 0) and v2 - v0 = (-1, 0, 0). The hit is on a back face
   * (dot(Ng, wi) < 0 with Ng = (0, 0, -1) and wi = (0, 0, 1)), so both are negated:
   * dPdu = (0, 1, 0) and dPdv = (1, 0, 0). */
  CHECK(sd.dPdu.x == 0.0f);
  CHECK(sd.dPdu.y == 1.0f);
  CHECK(sd.dPdu.z == 0.0f);
  CHECK(sd.dPdv.x == 1.0f);
  CHECK(sd.dPdv.y == 0.0f);
  CHECK(sd.dPdv.z == 0.0f);
}

TEST_CASE("painterly svm shader data: an analytic hit has the NONE values")
{
  PainterlyScene scene;
  const int material = scene.add_material({diffuse_lobe()}, make_double3(0.0));
  /* Sphere 0: centre (0, 0, -5), radius 1. Plane 1: y = 1, normal (0, 1, 0). */
  scene.add_sphere(make_double3(0.0, 0.0, -5.0), 1.0, material, SPHERE_EXACT, -1, nullptr);
  scene.add_plane(make_double3(0.0, 1.0, 0.0), -1.0, material, -1);
  PainterlyDeviceScene ds;
  scene.device_update(ds);

  KernelGlobalsCPU cycles;
  KernelShader shader;
  const PainterlyGlobalsCPU globals = globals_with_shader(ds, cycles, shader, SD_BSDF);

  /* The sphere, hit at P = (0, 0, -4) by the ray from the origin along -z with t = 4. The normal
   * is normalize(P - c) = normalize((0, 0, 1)) = (0, 0, 1). */
  {
    const PainterlyRay ray{make_double3(0.0), make_double3(0.0, 0.0, -1.0)};
    PainterlyIntersection isect;
    isect.t = 4.0;
    isect.kind = HIT_ANALYTIC;
    isect.index = 0;
    ShaderData sd = {};
    painterly_svm_shader_setup(&globals, ray, isect, 0, &sd);
    CHECK(sd.object == OBJECT_NONE);
    CHECK(sd.prim == PRIM_NONE);
    CHECK(sd.type == PRIMITIVE_NONE);
    CHECK(sd.u == 0.0f);
    CHECK(sd.v == 0.0f);
    CHECK(sd.object_flag == 0);
    CHECK(sd.P.x == 0.0f);
    CHECK(sd.P.y == 0.0f);
    CHECK(sd.P.z == -4.0f);
    CHECK(sd.wi.z == 1.0f);
    CHECK(sd.ray_length == 4.0f);
    const double3 expected_normal = normalize(make_double3(0.0, 0.0, -4.0) -
                                              make_double3(0.0, 0.0, -5.0));
    CHECK(sd.N.x == float(expected_normal.x));
    CHECK(sd.N.y == float(expected_normal.y));
    CHECK(sd.N.z == float(expected_normal.z));
    CHECK(sd.N.z == 1.0f);
    CHECK(sd.Ng.z == sd.N.z);
    CHECK(sd.Ng.x == sd.N.x);
    CHECK(sd.Ng.y == sd.N.y);
  }

  /* The plane, hit at P = (0, 1, 0) by the ray from the origin along +y with t = 1. The origin is
   * on the side the plane's normal (0, 1, 0) faces away from, so this is a back face: dot(Ng, wi)
   * = -1 < 0, and shader setup negates N and Ng and sets SD_BACKFACING (SPEC §6, "Back faces"). */
  {
    const PainterlyRay ray{make_double3(0.0), make_double3(0.0, 1.0, 0.0)};
    PainterlyIntersection isect;
    isect.t = 1.0;
    isect.kind = HIT_ANALYTIC;
    isect.index = 1;
    ShaderData sd = {};
    painterly_svm_shader_setup(&globals, ray, isect, 0, &sd);
    CHECK(sd.object == OBJECT_NONE);
    CHECK(sd.prim == PRIM_NONE);
    CHECK(sd.type == PRIMITIVE_NONE);
    CHECK(sd.u == 0.0f);
    CHECK(sd.v == 0.0f);
    CHECK(sd.object_flag == 0);
    CHECK(sd.P.x == 0.0f);
    CHECK(sd.P.y == 1.0f);
    CHECK(sd.P.z == 0.0f);
    CHECK(sd.wi.y == -1.0f);
    CHECK(sd.ray_length == 1.0f);
    CHECK((sd.flag & SD_BACKFACING) != 0);
    CHECK(sd.N.x == 0.0f);
    CHECK(sd.N.y == -1.0f);
    CHECK(sd.N.z == 0.0f);
    CHECK(sd.Ng.y == sd.N.y);
  }
}

TEST_CASE("painterly svm shader data: the device scene fills Cycles' arrays")
{
  PainterlyScene scene;
  const int material = scene.add_material({diffuse_lobe()}, make_double3(0.0));
  /* Mesh 0: the quad, with neither UVs nor Generated. Mesh 1: one triangle with both. */
  const int quad = scene.add_mesh(QUAD_VERTICES, QUAD_TRIANGLES, {material, material}, {}, {}, {});
  const std::vector<float> triangle_vertices = {
      0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f};
  /* The corner UV pairs, corner k of the triangle = entries 2k, 2k+1. */
  const std::vector<float> triangle_uvs = {0.25f, 0.5f, 1.0f, 0.0f, 0.0f, 0.75f};
  /* One Generated position per vertex. */
  const std::vector<float> triangle_generated = {
      1.0f, 1.0f, 1.0f, 0.0f, 2.0f, 0.0f, 0.5f, 0.0f, 0.25f};
  const int triangle = scene.add_mesh(
      triangle_vertices, {0, 1, 2}, {material}, {}, triangle_uvs, triangle_generated);
  /* Object 0: the quad translated by (1, 2, 4). Object 1: the triangle translated by (2, 0, -1).
   */
  scene.add_object(quad, TRANSLATE_1_2_4, -1);
  const float translate_2_0_m1[12] = {
      1.0f, 0.0f, 0.0f, 2.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f, -1.0f};
  scene.add_object(triangle, translate_2_0_m1, -1);
  /* A perspective camera: 4 x 4 pixels, raster_to_camera (x, y) -> (x / 2 - 1, 1 - y / 2, -1),
   * identity camera_to_world. */
  const double raster_to_camera[16] = {
      0.5, 0.0, 0.0, -1.0, 0.0, -0.5, 0.0, 1.0, 0.0, 0.0, 0.0, -1.0, 0.0, 0.0, 0.0, 1.0};
  const double camera_to_world[12] = {1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0};
  scene.set_camera_perspective(
      4, 4, raster_to_camera, camera_to_world, PainterlyCameraFit::FIT_HORIZONTAL);

  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const KernelGlobalsCPU &cycles = ds.cycles_globals();

  CHECK(cycles.objects.width == 2);
  CHECK(cycles.object_flag.width == 2);
  CHECK(cycles.tri_vindex.width == 3);
  CHECK(cycles.tri_verts.width == 7);
  CHECK(cycles.attributes_map.width == 8);
  CHECK(cycles.attributes_float2.width == 3);
  CHECK(cycles.attributes_float3.width == 3);
  /* The particles array holds the dummy particle, one zeroed entry, and every object's
   * particle_index is 0 (V1X-N25: the Particle Info node reads entry 0 for every object;
   * scene/particles.cpp:49-57). */
  CHECK(cycles.particles.width == 1);
  CHECK(cycles.particles.data[0].index == 0);
  CHECK(cycles.particles.data[0].age == 0.0f);
  CHECK(cycles.objects.data[0].particle_index == 0);
  CHECK(cycles.objects.data[1].particle_index == 0);

  /* The objects: the vertex block of each mesh and the attribute map of each mesh. The quad starts
   * at vertex 0 with the first map pair; the triangle starts at vertex 4 (after the quad's four),
   * with the map at entry 2 (after the quad's terminator pair). */
  CHECK(cycles.objects.data[0].position_offset == 0);
  CHECK(cycles.objects.data[0].attribute_map_offset == 0);
  CHECK(cycles.objects.data[1].position_offset == 4);
  CHECK(cycles.objects.data[1].attribute_map_offset == 2);
  CHECK(cycles.objects.data[0].numverts == 4);
  CHECK(cycles.objects.data[0].numprims == 2);
  CHECK(cycles.objects.data[1].numverts == 3);
  CHECK(cycles.objects.data[1].numprims == 1);
  /* tfm is the translation; itfm its inverse, the negated translation. */
  CHECK(cycles.objects.data[0].tfm.x.w == 1.0f);
  CHECK(cycles.objects.data[0].tfm.y.w == 2.0f);
  CHECK(cycles.objects.data[0].tfm.z.w == 4.0f);
  CHECK(cycles.objects.data[0].itfm.x.w == -1.0f);
  CHECK(cycles.objects.data[0].itfm.y.w == -2.0f);
  CHECK(cycles.objects.data[0].itfm.z.w == -4.0f);
  CHECK(cycles.objects.data[1].itfm.x.w == -2.0f);
  CHECK(cycles.objects.data[1].itfm.z.w == 1.0f);
  CHECK(cycles.objects.data[1].normal_offset == ATTR_STD_NOT_FOUND);

  /* The triangles: the global index of the triangle of mesh 1 is 2, and its indices are local. */
  const uint32_t expected_vindex[3][3] = {{0, 1, 2}, {3, 1, 2}, {0, 1, 2}};
  for (int t = 0; t < 3; t++) {
    CHECK(cycles.tri_vindex.data[t].x == expected_vindex[t][0]);
    CHECK(cycles.tri_vindex.data[t].y == expected_vindex[t][1]);
    CHECK(cycles.tri_vindex.data[t].z == expected_vindex[t][2]);
  }
  /* The vertices: vertex i of mesh 0 is at 0 + i, of mesh 1 at 4 + i. */
  for (int i = 0; i < 4; i++) {
    CHECK(cycles.tri_verts.data[0 + i].x == QUAD_VERTICES[size_t(3 * i)]);
    CHECK(cycles.tri_verts.data[0 + i].y == QUAD_VERTICES[size_t(3 * i + 1)]);
    CHECK(cycles.tri_verts.data[0 + i].z == QUAD_VERTICES[size_t(3 * i + 2)]);
  }
  for (int i = 0; i < 3; i++) {
    CHECK(cycles.tri_verts.data[4 + i].x == triangle_vertices[size_t(3 * i)]);
    CHECK(cycles.tri_verts.data[4 + i].y == triangle_vertices[size_t(3 * i + 1)]);
    CHECK(cycles.tri_verts.data[4 + i].z == triangle_vertices[size_t(3 * i + 2)]);
  }

  /* The attribute map. Mesh 0 has only the terminator pair. Mesh 1 has Generated (offset 0, the
   * start of attributes_float3), UV (offset 0 - 3 * tri_offset = 0 - 3 * 2 = -6, since its corners
   * start at attributes_float2[0] and its global triangle is 2), and the terminator pair. Each
   * pair is two entries, the second zero. */
  const AttributeMap &t0 = cycles.attributes_map.data[0];
  CHECK(t0.id == ATTR_STD_NONE);
  CHECK(t0.offset == 0);
  CHECK(t0.element == 0);
  CHECK(cycles.attributes_map.data[1].id == 0);
  CHECK(cycles.attributes_map.data[2].id == uint64_t(ATTR_STD_GENERATED));
  CHECK(cycles.attributes_map.data[2].offset == 0);
  CHECK(cycles.attributes_map.data[2].element == ATTR_ELEMENT_VERTEX);
  CHECK(cycles.attributes_map.data[2].type == NODE_ATTR_FLOAT3);
  CHECK(cycles.attributes_map.data[3].id == 0);
  CHECK(cycles.attributes_map.data[4].id == uint64_t(ATTR_STD_UV));
  CHECK(cycles.attributes_map.data[4].offset == -6);
  CHECK(cycles.attributes_map.data[4].element == ATTR_ELEMENT_CORNER);
  CHECK(cycles.attributes_map.data[4].type == NODE_ATTR_FLOAT2);
  CHECK(cycles.attributes_map.data[5].id == 0);
  CHECK(cycles.attributes_map.data[6].id == ATTR_STD_NONE);
  CHECK(cycles.attributes_map.data[6].element == 0);
  CHECK(cycles.attributes_map.data[7].id == 0);

  /* The corner UVs of triangle 2 (global), corner k at the index the vendored code computes:
   * offset + 3 * global + k = -6 + 6 + k = k. */
  for (int k = 0; k < 3; k++) {
    const int index = cycles.attributes_map.data[4].offset + 3 * 2 + k;
    CHECK(cycles.attributes_float2.data[index].x == triangle_uvs[size_t(2 * k)]);
    CHECK(cycles.attributes_float2.data[index].y == triangle_uvs[size_t(2 * k + 1)]);
  }
  /* The Generated values of vertex v at offset + v (offset 0). */
  for (int v = 0; v < 3; v++) {
    const int index = cycles.attributes_map.data[2].offset + v;
    CHECK(cycles.attributes_float3.data[index].x == triangle_generated[size_t(3 * v)]);
    CHECK(cycles.attributes_float3.data[index].y == triangle_generated[size_t(3 * v + 1)]);
    CHECK(cycles.attributes_float3.data[index].z == triangle_generated[size_t(3 * v + 2)]);
  }

  /* The camera. Blender's camera looks along -z, Cycles' along +z (camera.cpp:393), so the world
   * point (1, 2, -4) is (1, 2, 4) in Cycles' camera space. Its ray is the pixel whose Painterly
   * raster point solves x / 2 - 1 = 1 / 4 and 1 - y / 2 = 2 / 4, that is (2.5, 1) with the origin
   * at the top-left, or (2.5, 3) with the origin at the bottom-left, which is Cycles' raster. The
   * Window is the ndc, raster / size: (2.5 / 4, 3 / 4) = (0.625, 0.75), with z = 0 (test_camera_
   * cycles.cpp has the derivation of the same camera). */
  const KernelCamera &cam = cycles.data.cam;
  CHECK(cam.type == CAMERA_PERSPECTIVE);
  CHECK(cam.width == 4.0f);
  CHECK(cam.height == 4.0f);
  CHECK(cam.cameratoworld.x.x == 1.0f);
  CHECK(cam.cameratoworld.y.y == 1.0f);
  CHECK(cam.cameratoworld.z.z == -1.0f);
  CHECK(cam.worldtocamera.x.x == 1.0f);
  CHECK(cam.worldtocamera.z.z == -1.0f);
  const float3 ndc = transform_perspective(&cam.worldtondc, make_float3(1.0f, 2.0f, -4.0f));
  CHECK(ndc.x == 0.625f);
  CHECK(ndc.y == 0.75f);
  CHECK(ndc.z == 0.0f);

  /* An empty scene: every Cycles array has width 0 and a null pointer. */
  PainterlyScene empty;
  PainterlyDeviceScene empty_ds;
  empty.device_update(empty_ds);
  const KernelGlobalsCPU &none = empty_ds.cycles_globals();
  CHECK(none.objects.width == 0);
  CHECK(none.objects.data == nullptr);
  CHECK(none.object_flag.width == 0);
  CHECK(none.object_flag.data == nullptr);
  CHECK(none.tri_vindex.width == 0);
  CHECK(none.tri_vindex.data == nullptr);
  CHECK(none.tri_verts.width == 0);
  CHECK(none.tri_verts.data == nullptr);
  CHECK(none.attributes_map.width == 0);
  CHECK(none.attributes_map.data == nullptr);
  CHECK(none.attributes_float2.width == 0);
  CHECK(none.attributes_float2.data == nullptr);
  CHECK(none.attributes_float3.width == 0);
  CHECK(none.attributes_float3.data == nullptr);
}

TEST_CASE("painterly svm shader data: add_mesh validates the two optional arrays")
{
  PainterlyScene scene;
  const int material = scene.add_material({diffuse_lobe()}, make_double3(0.0));
  const std::vector<float> vertices = {0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f};
  const std::vector<uint32_t> triangles = {0, 1, 2};
  const std::vector<int> tri_material = {material};
  /* One triangle has 6 UV floats; three vertices have 9 Generated floats. */
  const std::vector<float> uvs(6, 0.0f);
  const std::vector<float> generated(9, 0.0f);

  /* A wrong number of UV floats (5 instead of 6) and of Generated floats (8 instead of 9). */
  CHECK_THROWS_AS(
      scene.add_mesh(vertices, triangles, tri_material, {}, std::vector<float>(5, 0.0f), {}),
      std::invalid_argument);
  CHECK_THROWS_AS(
      scene.add_mesh(vertices, triangles, tri_material, {}, {}, std::vector<float>(8, 0.0f)),
      std::invalid_argument);
  CHECK(scene.meshes.empty());

  /* The four accepted forms, with the index each returns. */
  CHECK(scene.add_mesh(vertices, triangles, tri_material, {}, uvs, {}) == 0);
  CHECK(scene.add_mesh(vertices, triangles, tri_material, {}, {}, generated) == 1);
  CHECK(scene.add_mesh(vertices, triangles, tri_material, {}, uvs, generated) == 2);
  CHECK(scene.add_mesh(vertices, triangles, tri_material, {}, {}, {}) == 3);
  CHECK(scene.meshes[0].has_corner_uvs());
  CHECK(!scene.meshes[0].has_generated());
  CHECK(!scene.meshes[1].has_corner_uvs());
  CHECK(scene.meshes[1].has_generated());
  CHECK(scene.meshes[2].has_corner_uvs());
  CHECK(scene.meshes[2].has_generated());
  CHECK(!scene.meshes[3].has_corner_uvs());
  CHECK(!scene.meshes[3].has_generated());
}

TEST_CASE("painterly svm shader data: a non-unit ray has the unit wi and ray_length = |d| t")
{
  PainterlyScene scene;
  const int material = scene.add_material({diffuse_lobe()}, make_double3(0.0));
  const int mesh = scene.add_mesh(QUAD_VERTICES, QUAD_TRIANGLES, {material, material}, {}, {}, {});
  scene.add_object(mesh, TRANSLATE_1_2_4, -1);
  PainterlyDeviceScene ds;
  scene.device_update(ds);

  KernelGlobalsCPU cycles;
  KernelShader shader;
  const PainterlyGlobalsCPU globals = globals_with_shader(ds, cycles, shader, SD_BSDF);

  /* The hit of the first case, on the ray with d = (0, 0, -2) and t = 2. |d| = 2 exactly, so
   * ray_length = |d| t = 2t = 4, and P = o + d t = (1.5, 2.75, 8 - 4) = (1.5, 2.75, 4) as before.
   */
  const PainterlyRay ray{make_double3(1.5, 2.75, 8.0), make_double3(0.0, 0.0, -2.0)};
  PainterlyIntersection isect;
  isect.t = 2.0;
  isect.kind = HIT_TRIANGLE;
  isect.index = 0;
  isect.prim = 1;
  isect.u = 0.25f;
  isect.v = 0.5f;
  isect.Ng = make_double3(0.0, 0.0, -1.0);

  ShaderData sd = {};
  painterly_svm_shader_setup(&globals, ray, isect, 0, &sd);

  CHECK(sd.P.x == 1.5f);
  CHECK(sd.P.y == 2.75f);
  CHECK(sd.P.z == 4.0f);
  /* wi is the unit vector -d / |d| = (0, 0, 1). */
  CHECK(sd.wi.x == 0.0f);
  CHECK(sd.wi.y == 0.0f);
  CHECK(sd.wi.z == 1.0f);
  CHECK(sd.ray_length == 4.0f);
  CHECK(sd.object == 0);
  CHECK(sd.prim == 1);
}

TEST_CASE("painterly svm shader data: a smallpaint camera zeroes rastertocamera and worldtondc")
{
  PainterlyScene scene;
  scene.set_camera_smallpaint(4, 4);
  /* A smallpaint camera's raster_to_camera is zero by construction (camera.h). Here it is set to
   * an invertible matrix, so that the device update must zero both kernel matrices in the
   * smallpaint branch rather than derive them from it. */
  for (int i = 0; i < 16; i++) {
    scene.camera.raster_to_camera[i] = RASTER_TO_CAMERA_4X4[i];
  }
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const KernelCamera &cam = ds.cycles_globals().data.cam;

  CHECK(cam.type == CAMERA_PERSPECTIVE);
  CHECK(cam.width == 4.0f);
  CHECK(cam.height == 4.0f);
  check_zero_projection(cam.rastertocamera);
  check_zero_projection(cam.worldtondc);
  /* camera_to_world is M_s->cam^T with translation 0 (D19): rows (0, -1, 0), (1, 0, 0), (0, 0, 1),
   * and the Cycles cameratoworld flips its z axis (camera.cpp:393), so its third column is
   * negated: rows (0, -1, 0), (1, 0, 0), (0, 0, -1). */
  CHECK(cam.cameratoworld.x.x == 0.0f);
  CHECK(cam.cameratoworld.x.y == -1.0f);
  CHECK(cam.cameratoworld.x.z == 0.0f);
  CHECK(cam.cameratoworld.x.w == 0.0f);
  CHECK(cam.cameratoworld.y.x == 1.0f);
  CHECK(cam.cameratoworld.y.y == 0.0f);
  CHECK(cam.cameratoworld.y.w == 0.0f);
  CHECK(cam.cameratoworld.z.z == -1.0f);
  CHECK(cam.cameratoworld.z.w == 0.0f);

  /* device_scene.cpp builds a fresh KernelCamera, so the two zeros above could come from it rather
   * than from the smallpaint branch. Here the branch alone is run on a camera whose matrices hold
   * 7: the branch must overwrite both with zero. */
  KernelCamera prefilled{};
  fill_projection(prefilled.rastertocamera, 7.0f);
  fill_projection(prefilled.worldtondc, 7.0f);
  scene.camera.device_update_cycles(prefilled);
  check_zero_projection(prefilled.rastertocamera);
  check_zero_projection(prefilled.worldtondc);
}

TEST_CASE("painterly svm shader data: an orthographic camera has type CAMERA_ORTHOGRAPHIC")
{
  PainterlyScene scene;
  scene.set_camera_orthographic(
      4, 4, RASTER_TO_CAMERA_4X4, IDENTITY_CAMERA_TO_WORLD, PainterlyCameraFit::FIT_HORIZONTAL);
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const KernelCamera &cam = ds.cycles_globals().data.cam;

  CHECK(cam.type == CAMERA_ORTHOGRAPHIC);
  CHECK(cam.type != CAMERA_PERSPECTIVE);
  CHECK(cam.width == 4.0f);
  CHECK(cam.height == 4.0f);
  /* Not the smallpaint branch: rastertocamera holds the raster matrix, in Cycles' conventions
   * (bottom-left raster, z flipped): Flip_z * raster_to_camera * Flip_y with height 4. The y row
   * of raster_to_camera, (0, -0.5, 0, 1) on the top-left raster, becomes (0, 0.5, 0, -1). */
  CHECK(cam.rastertocamera.x.x == 0.5f);
  CHECK(cam.rastertocamera.x.w == -1.0f);
  CHECK(cam.rastertocamera.y.y == 0.5f);
  CHECK(cam.rastertocamera.y.w == -1.0f);
}

TEST_CASE("painterly svm shader data: a triangle hit on the second mesh has the global prim")
{
  PainterlyScene scene;
  const int material = scene.add_material({diffuse_lobe()}, make_double3(0.0));
  const int quad = scene.add_mesh(QUAD_VERTICES, QUAD_TRIANGLES, {material, material}, {}, {}, {});
  /* Mesh 1: one triangle (0,0,0) (1,0,0) (0,1,0). Its global triangle index starts after the
   * quad's two triangles. */
  const std::vector<float> triangle_vertices = {
      0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f};
  const int triangle = scene.add_mesh(triangle_vertices, {0, 1, 2}, {material}, {}, {}, {});
  /* Object 1 translates the triangle by (2, 0, -1). */
  const float translate_2_0_m1[12] = {
      1.0f, 0.0f, 0.0f, 2.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f, -1.0f};
  scene.add_object(quad, TRANSLATE_1_2_4, -1);
  scene.add_object(triangle, translate_2_0_m1, -1);
  PainterlyDeviceScene ds;
  scene.device_update(ds);

  KernelGlobalsCPU cycles;
  KernelShader shader;
  const PainterlyGlobalsCPU globals = globals_with_shader(ds, cycles, shader, SD_BSDF);

  /* The hit on local triangle 0 of mesh 1 (object 1, global triangle 2) at (u, v) = (0.25, 0.5).
   * Its object-space point is (0.25, 0.5, 0), so the world point is (2.25, 0.5, -1), hit by the
   * ray from z = 4 along -z with t = 5. */
  const PainterlyRay ray{make_double3(2.25, 0.5, 4.0), make_double3(0.0, 0.0, -1.0)};
  PainterlyIntersection isect;
  isect.t = 5.0;
  isect.kind = HIT_TRIANGLE;
  isect.index = 1;
  isect.prim = 0;
  isect.u = 0.25f;
  isect.v = 0.5f;
  /* The world corners (2, 0, -1), (3, 0, -1), (2, 1, -1): Ng = (1, 0, 0) x (0, 1, 0) = (0, 0, 1).
   */
  const double3 c0 = make_double3(2.0, 0.0, -1.0);
  const double3 c1 = make_double3(3.0, 0.0, -1.0);
  const double3 c2 = make_double3(2.0, 1.0, -1.0);
  isect.Ng = cross(c1 - c0, c2 - c0);

  ShaderData sd = {};
  painterly_svm_shader_setup(&globals, ray, isect, 0, &sd);

  CHECK(sd.P.x == 2.25f);
  CHECK(sd.P.y == 0.5f);
  CHECK(sd.P.z == -1.0f);
  CHECK(sd.object == 1);
  /* The global index: the quad's two triangles come first, so local 0 of mesh 1 is global 2. */
  CHECK(sd.prim == 2);
  CHECK(sd.type == PRIMITIVE_TRIANGLE);
  CHECK(sd.u == 0.25f);
  CHECK(sd.v == 0.5f);
  CHECK(sd.N.x == 0.0f);
  CHECK(sd.N.y == 0.0f);
  CHECK(sd.N.z == 1.0f);
  CHECK(sd.Ng.z == sd.N.z);
}

/* The SVM's P of a triangle hit is Cycles' triangle_point_from_uv
 * (kernel/geom/triangle_intersect.h: 124-145), in binary32: a + u (b - a) + v (c - a) on the
 * corners, which are world-space for a baked object and object-space for an instance, and then,
 * for an instance, the transform_point of the object's transform. The expected values below repeat
 * those operations in the same order. */
TEST_CASE("painterly svm shader data: a baked triangle's P is Cycles' point from (u, v)")
{
  PainterlyScene scene;
  const int material = scene.add_material({diffuse_lobe()}, make_double3(0.0));
  const int mesh = scene.add_mesh(QUAD_VERTICES, QUAD_TRIANGLES, {material, material}, {}, {}, {});
  /* One object: a single-user mesh, baked into world space (object (1, 2, 4)). */
  scene.add_object(mesh, TRANSLATE_1_2_4, -1);
  PainterlyDeviceScene ds;
  scene.device_update(ds);

  KernelGlobalsCPU cycles;
  KernelShader shader;
  const PainterlyGlobalsCPU globals = globals_with_shader(ds, cycles, shader, SD_BSDF);

  /* Triangle 1, corners (3, 1, 2), world (2, 3, 4), (2, 2, 4), (1, 3, 4) (all exact). The
   * barycentrics (0.1, 0.3) are not dyadic, so the binary32 rounding of the formula shows. */
  const float u = 0.1f;
  const float v = 0.3f;
  const float a[3] = {2.0f, 3.0f, 4.0f};
  const float b[3] = {2.0f, 2.0f, 4.0f};
  const float c[3] = {1.0f, 3.0f, 4.0f};
  float expected[3];
  for (int k = 0; k < 3; k++) {
    expected[k] = a[k] + u * (b[k] - a[k]) + v * (c[k] - a[k]);
  }

  const PainterlyRay ray{make_double3(0.0, 0.0, 8.0), make_double3(0.0, 0.0, -1.0)};
  PainterlyIntersection isect;
  isect.t = 4.0;
  isect.kind = HIT_TRIANGLE;
  isect.index = 0;
  isect.prim = 1;
  isect.u = u;
  isect.v = v;
  isect.Ng = make_double3(0.0, 0.0, 1.0);

  ShaderData sd = {};
  painterly_svm_shader_setup(&globals, ray, isect, 0, &sd);

  CHECK(sd.P.x == expected[0]);
  CHECK(sd.P.y == expected[1]);
  CHECK(sd.P.z == expected[2]);
}

TEST_CASE("painterly svm shader data: an instanced triangle's P is Cycles' point, transformed")
{
  PainterlyScene scene;
  const int material = scene.add_material({diffuse_lobe()}, make_double3(0.0));
  /* One triangle with non-dyadic coordinates, used by two objects, so both are instances. */
  const std::vector<float> vertices = {0.5f, 0.25f, 0.0f, 1.5f, 0.25f, 0.0f, 0.5f, 1.25f, 0.0f};
  const int mesh = scene.add_mesh(vertices, {0, 1, 2}, {material}, {}, {}, {});
  const float translate_a[12] = {
      1.0f, 0.0f, 0.0f, 0.1f, 0.0f, 1.0f, 0.0f, 0.2f, 0.0f, 0.0f, 1.0f, 0.3f};
  const float translate_b[12] = {
      1.0f, 0.0f, 0.0f, 2.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f, -1.0f};
  scene.add_object(mesh, translate_a, -1);
  scene.add_object(mesh, translate_b, -1);
  PainterlyDeviceScene ds;
  scene.device_update(ds);

  KernelGlobalsCPU cycles;
  KernelShader shader;
  const PainterlyGlobalsCPU globals = globals_with_shader(ds, cycles, shader, SD_BSDF);

  /* Object 0 (translate_a), triangle 0, at (u, v) = (0.1, 0.3). Its object-space point is
   * a + u (b - a) + v (c - a) in binary32, as triangle_point_from_uv computes it. Then Cycles'
   * transform_point (util/transform.h:86-99, SSE path): for each row r, the translation, then
   * the z, y and x columns, each as a multiply and an add. */
  const float u = 0.1f;
  const float v = 0.3f;
  float obj[3];
  for (int k = 0; k < 3; k++) {
    const float a = vertices[size_t(k)];
    const float b = vertices[size_t(3 + k)];
    const float c = vertices[size_t(6 + k)];
    obj[k] = a + u * (b - a) + v * (c - a);
  }
  float expected[3];
  for (int r = 0; r < 3; r++) {
    const float *m = translate_a + 4 * r;
    float acc = m[3];
    acc = obj[2] * m[2] + acc;
    acc = obj[1] * m[1] + acc;
    acc = obj[0] * m[0] + acc;
    expected[r] = acc;
  }

  const PainterlyRay ray{make_double3(0.0, 0.0, 5.0), make_double3(0.0, 0.0, -1.0)};
  PainterlyIntersection isect;
  isect.t = 5.0;
  isect.kind = HIT_TRIANGLE;
  isect.index = 0;
  isect.prim = 0;
  isect.u = u;
  isect.v = v;
  isect.Ng = make_double3(0.0, 0.0, 1.0);

  ShaderData sd = {};
  painterly_svm_shader_setup(&globals, ray, isect, 0, &sd);

  CHECK(sd.P.x == expected[0]);
  CHECK(sd.P.y == expected[1]);
  CHECK(sd.P.z == expected[2]);
  CHECK(sd.object == 0);
  CHECK(sd.prim == 0);
}

/* du and dv of a one-triangle hit (V1X-BUMP, differential_dudv_compact,
 * kernel/util/differential.h: 118-167). The triangle (0,0,0) (1,0,0) (0,1,0) under object_to_world
 * = 2 I has dPdu = (2, 0, 0) and dPdv = (0, 2, 0), and its normal is Ng = (0, 0, 1). The hit has a
 * compact dP of 1/2 (ray dP 1/2, dD 0), so dP.dx = c (1, -1, 0) and dP.dy = c (1, 1, 0) with c =
 * (1/2) / sqrt(2), the make_orthonormals basis of Ng (util/math_float3.h:750-757: a = (1, -1, 0) /
 * sqrt(2), b = Ng x a). Solving dP.dx = dPdu du.dx + dPdv dv.dx gives du.dx = c / 2 and dv.dx = -c
 * / 2; dP.dy gives du.dy = c / 2 and dv.dy = c / 2. So du = (sqrt(2)/8, sqrt(2)/8) and dv =
 * (-sqrt(2)/8, sqrt(2)/8). A swap of du and dv changes the sign of du.dx, so the hand value
 * detects it. Tolerance: the values are float32, computed from c = 0.5 / sqrt(2) through a
 * normalize of (1, -1, 0) and a cross product; each has an error of a few float32 ulps of 0.18
 * (2^-23 * 0.18 per operation, about 1.5e-8), so the bound 1e-6 holds with room for every
 * operation. */
TEST_CASE("painterly svm shader data: du and dv of a one-triangle hit match the hand value")
{
  PainterlyScene scene;
  const int material = scene.add_material({diffuse_lobe()}, make_double3(0.0));
  const std::vector<float> one_triangle = {0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f};
  const int mesh = scene.add_mesh(one_triangle, {0, 1, 2}, {material}, {}, {}, {});
  /* object_to_world = 2 I: dPdu = 2 (v1 - v0) and dPdv = 2 (v2 - v0), no translation. */
  const float two_identity[12] = {
      2.0f, 0.0f, 0.0f, 0.0f, 0.0f, 2.0f, 0.0f, 0.0f, 0.0f, 0.0f, 2.0f, 0.0f};
  scene.add_object(mesh, two_identity, -1);
  PainterlyDeviceScene ds;
  scene.device_update(ds);

  KernelGlobalsCPU cycles;
  KernelShader shader;
  const PainterlyGlobalsCPU globals = globals_with_shader(ds, cycles, shader, SD_BSDF);

  /* The ray from z = 5 along -z hits the triangle at P = (0.5, 0.25, 0) with t = 5, which is
   * P = 0.25 (2, 0, 0) + 0.125 (0, 2, 0), so u = 0.25 and v = 0.125 (the barycentrics of v1 and
   * v2). Its dP is ray dP 1/2 plus t |d| dD = 0, so ShaderData's dP is exactly 1/2. */
  const PainterlyRay ray{make_double3(0.5, 0.25, 5.0), make_double3(0.0, 0.0, -1.0), 0.5f, 0.0f};
  PainterlyIntersection isect;
  isect.t = 5.0;
  isect.kind = HIT_TRIANGLE;
  isect.index = 0;
  isect.prim = 0;
  isect.u = 0.25f;
  isect.v = 0.125f;
  isect.Ng = make_double3(0.0, 0.0, 4.0);

  ShaderData sd = {};
  painterly_svm_shader_setup(&globals, ray, isect, 0, &sd);

  CHECK(sd.dP == 0.5f);
  CHECK(sd.dPdu.x == 2.0f);
  CHECK(sd.dPdu.y == 0.0f);
  CHECK(sd.dPdv.x == 0.0f);
  CHECK(sd.dPdv.y == 2.0f);
  /* sqrt(2) / 8 = 0.1767766952966369 (hand value, float32 round-off bounded above). */
  const double expected = 0.1767766952966369;
  CHECK(std::fabs(double(sd.du.dx) - expected) <= 1e-6);
  CHECK(std::fabs(double(sd.du.dy) - expected) <= 1e-6);
  CHECK(std::fabs(double(sd.dv.dx) + expected) <= 1e-6);
  CHECK(std::fabs(double(sd.dv.dy) - expected) <= 1e-6);
}

/* V1X-NODES 26: Geometry's True Normal (NODE_GEOM_Ng) is sd->Ng, the geometric normal of the hit
 * triangle (shader_data.h, the triangle branch: Ng = normalize(isect.Ng)), and N is the shading
 * normal. A smooth triangle's N is the corner interpolation and differs from Ng; a flat triangle's
 * N is Ng. */
TEST_CASE("painterly svm shader data: True Normal is the geometric Ng of a smooth triangle")
{
  const float IDENTITY_TRANSFORM[12] = {
      1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f};
  /* Geometric normal (2, 0, 0) x (0, 2, 1) = (0, -2, 4); the corners lean away from it. The
   * triangle is smooth (tri_smooth 1), so N interpolates the corner normals. */
  const std::vector<float> vertices = {0.0f, 0.0f, 0.0f, 2.0f, 0.0f, 0.0f, 0.0f, 2.0f, 1.0f};
  const std::vector<uint32_t> triangles = {0, 1, 2};
  const std::vector<float> normals = {0.0f, 0.0f, 1.0f, 0.6f, 0.0f, 0.8f, 0.0f, 0.6f, 0.8f};
  const double3 geometric = normalize(make_double3(0.0, -2.0, 4.0));

  PainterlyScene scene;
  const int material = scene.add_material({diffuse_lobe()}, make_double3(0.0));
  const int mesh = scene.add_mesh(vertices, triangles, {material}, normals, {}, {}, {}, {1});
  scene.add_object(mesh, IDENTITY_TRANSFORM, -1);
  PainterlyDeviceScene ds;
  scene.device_update(ds);

  KernelGlobalsCPU cycles;
  KernelShader shader;
  const PainterlyGlobalsCPU globals = globals_with_shader(ds, cycles, shader, SD_BSDF);

  /* The hit at (u, v) = (0.25, 0.25): the weights (0.5, 0.25, 0.25) of the corners, so
   * N = (0.15, 0.15, 0.9) before normalization. The ray comes from z = 10 along -z: wi = (0, 0,
   * 1), dot(Ng, wi) = 4 / sqrt(20) > 0, a front face, so nothing is negated. */
  const PainterlyRay ray{make_double3(0.5, 0.5, 10.0), make_double3(0.0, 0.0, -1.0)};
  PainterlyIntersection isect;
  isect.t = 10.0;
  isect.kind = HIT_TRIANGLE;
  isect.index = 0;
  isect.prim = 0;
  isect.u = 0.25f;
  isect.v = 0.25f;
  isect.Ng = cross(make_double3(2.0, 0.0, 0.0), make_double3(0.0, 2.0, 1.0));

  ShaderData sd = {};
  painterly_svm_shader_setup(&globals, ray, isect, 0, &sd);
  CHECK((sd.flag & SD_BACKFACING) == 0);
  CHECK(std::fabs(double(sd.Ng.x) - geometric.x) <= 1e-6);
  CHECK(std::fabs(double(sd.Ng.y) - geometric.y) <= 1e-6);
  CHECK(std::fabs(double(sd.Ng.z) - geometric.z) <= 1e-6);
  const double3 interpolated = normalize(make_double3(0.15, 0.15, 0.9));
  CHECK(std::fabs(double(sd.N.x) - interpolated.x) <= 1e-3);
  CHECK(std::fabs(double(sd.N.y) - interpolated.y) <= 1e-3);
  CHECK(std::fabs(double(sd.N.z) - interpolated.z) <= 1e-3);
  /* The two normals differ at this interior point: True Normal is not the shading normal. */
  CHECK(std::fabs(double(sd.N.x) - double(sd.Ng.x)) > 0.1);
}

TEST_CASE("painterly svm shader data: True Normal of a flat triangle is its shading normal")
{
  const float IDENTITY_TRANSFORM[12] = {
      1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f};
  /* The same triangle, flat (tri_smooth 0): N is the geometric normal, so Ng agrees with it. */
  const std::vector<float> vertices = {0.0f, 0.0f, 0.0f, 2.0f, 0.0f, 0.0f, 0.0f, 2.0f, 1.0f};
  const std::vector<uint32_t> triangles = {0, 1, 2};
  const std::vector<float> normals = {0.0f, 0.0f, 1.0f, 0.6f, 0.0f, 0.8f, 0.0f, 0.6f, 0.8f};

  PainterlyScene scene;
  const int material = scene.add_material({diffuse_lobe()}, make_double3(0.0));
  const int mesh = scene.add_mesh(vertices, triangles, {material}, normals, {}, {}, {}, {0});
  scene.add_object(mesh, IDENTITY_TRANSFORM, -1);
  PainterlyDeviceScene ds;
  scene.device_update(ds);

  KernelGlobalsCPU cycles;
  KernelShader shader;
  const PainterlyGlobalsCPU globals = globals_with_shader(ds, cycles, shader, SD_BSDF);
  const PainterlyRay ray{make_double3(0.5, 0.5, 10.0), make_double3(0.0, 0.0, -1.0)};
  PainterlyIntersection isect;
  isect.t = 10.0;
  isect.kind = HIT_TRIANGLE;
  isect.index = 0;
  isect.prim = 0;
  isect.u = 0.25f;
  isect.v = 0.25f;
  isect.Ng = cross(make_double3(2.0, 0.0, 0.0), make_double3(0.0, 2.0, 1.0));

  ShaderData sd = {};
  painterly_svm_shader_setup(&globals, ray, isect, 0, &sd);
  CHECK(sd.N.x == sd.Ng.x);
  CHECK(sd.N.y == sd.Ng.y);
  CHECK(sd.N.z == sd.Ng.z);
}

CCL_NAMESPACE_END
