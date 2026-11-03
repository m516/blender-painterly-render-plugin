/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* The Texture Coordinate node of the vendored SVM, evaluated on the ShaderData that
 * painterly_svm_shader_setup() (M6b B3) writes for painterly hits, against the Cycles arrays that
 * PainterlyScene::device_update fills (decision 6). Each graph is a Texture Coordinate output
 * linked to the Color of an Emission node of Strength 1, compiled by PainterlyShaderManager and
 * evaluated by the generated svm_eval_nodes(); the value read is sd.closure_emission_background
 * (kernel/closure/emissive.h:29-38). Every expected value is derived in the test: the
 * interpolation repeats triangle_ref_interpolate() (kernel/geom/triangle.h:23-27) on the scene's
 * own arrays, and the object-space and world points are dyadic. */

#include "cycles_svm_test_support.h"

#include "cycles/shader_node_registry.h"
#include "painterly/kernel/svm/collect.h"
#include "painterly/kernel/svm/shader_data.h"
#include "painterly/scene/device_scene.h"
#include "painterly/scene/scene.h"
#include "painterly/scene/svm/shader_manager.h"
#include "painterly/util/math_double3.h"

#include "graph/node_type.h"
#include "scene/scene.h"
#include "scene/shader.h"
#include "scene/shader_graph.h"
#include "scene/shader_nodes.h"

#include "util/array.h"
#include "util/progress.h"

#include <doctest/doctest.h>

#include <cstdint>
#include <memory>
#include <vector>

CCL_NAMESPACE_BEGIN

namespace {

/* Compiles the shader graph of `scene` as Cycles' device update does (card T6.5, T6.7). */
void compile(Scene &scene)
{
  Progress progress;
  PainterlyShaderManager &manager = static_cast<PainterlyShaderManager &>(*scene.shader_manager);
  manager.device_update_pre(nullptr, &scene.dscene, &scene, progress);
  manager.device_update_post(nullptr, &scene.dscene, &scene, progress);
  manager.device_update_lookup_tables(&scene.dscene, &scene);
}

/* A scene whose shader 0 emits the `output` of a Texture Coordinate node, with Strength 1. */
unique_ptr<Scene> texcoord_scene(const char *output)
{
  painterly_cycles_shader_node_types();
  unique_ptr<Scene> scene = make_unique<Scene>();
  scene->shader_manager = make_unique<PainterlyShaderManager>();

  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  const NodeType *texcoord_type = NodeType::find(ustring("texture_coordinate"));
  const NodeType *emission_type = NodeType::find(ustring("emission"));
  REQUIRE(texcoord_type != nullptr);
  REQUIRE(emission_type != nullptr);
  ShaderNode *texcoord = graph->create_node(texcoord_type);
  ShaderNode *emission = graph->create_node(emission_type);
  emission->input("Strength")->set(1.0f);
  graph->connect(texcoord->output(output), emission->input("Color"));
  graph->connect(emission->output("Emission"), graph->output()->input("Surface"));

  unique_ptr<Shader> shader = make_unique<Shader>();
  shader->set_graph(std::move(graph));
  shader->reference();
  scene->shaders.push_back(std::move(shader));
  compile(*scene);
  return scene;
}

/* The emitted colour of shader 0 of `scene` at the hit `isect` of `ray`, on the device scene `ds`:
 * painterly_svm_shader_setup() writes the ShaderData, then svm_eval_nodes() evaluates the shader
 * with the surface mask (painterly_svm_surface_feature_mask, collect.h). */
Spectrum emitted_colour(const Scene &scene,
                        const PainterlyDeviceScene &ds,
                        const PainterlyRay &ray,
                        const PainterlyIntersection &isect)
{
  /* The Cycles globals of the device scene, with the shader manager's arrays (svm_nodes, shaders)
   * bound over them. bind_kernel_globals copies the shader manager's KernelData, which does not
   * carry the closure budget: the device scene's KernelData does (B1), so it is restored from
   * there. */
  KernelGlobalsCPU cycles = ds.cycles_globals();
  PainterlyShaderManager::bind_kernel_globals(scene.dscene, cycles);
  cycles.data.max_closures = ds.cycles_globals().data.max_closures;

  PainterlyGlobalsCPU globals = ds.globals();
  globals.cycles = &cycles;
  ShaderData sd = {};
  painterly_svm_shader_setup(&globals, ray, isect, 0, &sd);
  const KernelGlobals kg = &cycles;
  svm_eval_nodes<painterly_svm_surface_feature_mask, SHADER_TYPE_SURFACE>(
      kg, nullptr, &sd, nullptr, PathRayVisibility(0), uint32_t(0));
  return sd.closure_emission_background;
}

/* Float-for-float the operations of triangle_ref_interpolate() (kernel/geom/triangle.h:23-27):
 * weight (1 - u - v) on the first corner, u on the second, v on the third. */
float ref_interpolate(const float u, const float v, const float f0, const float f1, const float f2)
{
  return (1.0f - u - v) * f0 + u * f1 + v * f2;
}

/* The quad of the cases: vertices (0,0,0) (1,0,0) (0,1,0) (1,1,0), triangles (0,1,2) and (3,1,2),
 * with the corner UVs of six corners (corner k of triangle t is pair 3t + k) and one Generated
 * position per vertex. Object 0 translates it by (1, 2, 4). */
const std::vector<float> QUAD_VERTICES = {
    0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 1.0f, 1.0f, 0.0f};
const std::vector<uint32_t> QUAD_TRIANGLES = {0, 1, 2, 3, 1, 2};
const std::vector<float> QUAD_UVS = {
    0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 1.0f, 1.0f, 1.0f, 0.5f, 0.25f, 0.0f, 0.5f};
const std::vector<float> QUAD_GENERATED = {
    0.5f, 0.0f, 0.0f, 1.0f, 0.25f, 0.0f, 0.0f, 1.0f, 0.5f, 2.0f, 2.0f, 1.0f};
const float TRANSLATE_1_2_4[12] = {
    1.0f, 0.0f, 0.0f, 1.0f, 0.0f, 1.0f, 0.0f, 2.0f, 0.0f, 0.0f, 1.0f, 4.0f};

/* The triangle of the second mesh: vertices (0,0,0) (1,0,0) (0,1,0), with UVs and Generated.
 * Object 1 translates it by (2, 0, -1). */
const std::vector<float> TRI_VERTICES = {0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f};
const std::vector<float> TRI_UVS = {0.25f, 0.5f, 1.0f, 0.0f, 0.0f, 0.75f};
const std::vector<float> TRI_GENERATED = {1.0f, 1.0f, 1.0f, 0.0f, 2.0f, 0.0f, 0.5f, 0.0f, 0.25f};
const float TRANSLATE_2_0_M1[12] = {
    1.0f, 0.0f, 0.0f, 2.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f, -1.0f};

/* The device scene of the cases: the quad (mesh 0, object 0), the triangle (mesh 1, object 1) and
 * a plane y = 1 (analytic 0). */
void build_device_scene(PainterlyDeviceScene &ds)
{
  PainterlyScene scene;
  KernelPainterlyLobe lobe{};
  lobe.kind = LOBE_DIFFUSE;
  lobe.weight = make_double3(1.0);
  const int material = scene.add_material({lobe}, make_double3(0.0));
  const int quad = scene.add_mesh(
      QUAD_VERTICES, QUAD_TRIANGLES, {material, material}, {}, QUAD_UVS, QUAD_GENERATED);
  const int triangle = scene.add_mesh(
      TRI_VERTICES, {0, 1, 2}, {material}, {}, TRI_UVS, TRI_GENERATED);
  scene.add_object(quad, TRANSLATE_1_2_4, -1);
  scene.add_object(triangle, TRANSLATE_2_0_M1, -1);
  scene.add_plane(make_double3(0.0, 1.0, 0.0), -1.0, material, -1);
  scene.device_update(ds);
}

/* The hit on triangle 1 of the quad (corners 3, 1, 2) at (u, v) = (0.25, 0.5), on the ray from z =
 * 8 along -z with t = 4: the world point is (1.5, 2.75, 4). */
PainterlyRay quad_hit_ray()
{
  return PainterlyRay{make_double3(1.5, 2.75, 8.0), make_double3(0.0, 0.0, -1.0)};
}

PainterlyIntersection quad_hit()
{
  PainterlyIntersection isect;
  isect.t = 4.0;
  isect.kind = HIT_TRIANGLE;
  isect.index = 0;
  isect.prim = 1;
  isect.u = 0.25f;
  isect.v = 0.5f;
  isect.Ng = make_double3(0.0, 0.0, -1.0);
  return isect;
}

/* The hit on the triangle of object 1 (local triangle 0, global 2) at (u, v) = (0.25, 0.5). Its
 * object-space point is (0.25, 0.5, 0), so the world point is (2.25, 0.5, -1): the ray from z = 4
 * along -z with t = 5. */
PainterlyRay triangle_hit_ray()
{
  return PainterlyRay{make_double3(2.25, 0.5, 4.0), make_double3(0.0, 0.0, -1.0)};
}

PainterlyIntersection triangle_hit()
{
  PainterlyIntersection isect;
  isect.t = 5.0;
  isect.kind = HIT_TRIANGLE;
  isect.index = 1;
  isect.prim = 0;
  isect.u = 0.25f;
  isect.v = 0.5f;
  isect.Ng = make_double3(0.0, 0.0, -1.0);
  return isect;
}

void check_colour(const Spectrum colour, const float x, const float y, const float z)
{
  CHECK(colour.x == x);
  CHECK(colour.y == y);
  CHECK(colour.z == z);
}

}  // namespace

TEST_CASE("painterly svm texture coordinate: UV, Generated and Object of a triangle hit")
{
  PainterlyDeviceScene ds;
  build_device_scene(ds);

  /* Hit A, the quad's triangle 1 (global 1): corners 3, 4, 5 of the UV block, which starts at 0
   * for mesh 0, and the vertices 3, 1, 2 of the Generated block. The UV interpolation: the corners
   * are (1, 1), (0.5, 0.25), (0, 0.5), so the weights (0.25, 0.25, 0.5) give (0.375, 0.5625). The
   * Generated: vertices (2, 2, 1), (1, 0.25, 0), (0, 1, 0.5), so 0.25 (2, 2, 1) + 0.25 (1, 0.25,
   * 0) + 0.5 (0, 1, 0.5) = (0.75, 1.0625, 0.5). The Object: P = (1.5, 2.75, 4) less the
   * translation (1, 2, 4) = (0.5, 0.75, 0). */
  {
    const PainterlyRay ray = quad_hit_ray();
    const PainterlyIntersection isect = quad_hit();
    const float u = isect.u;
    const float v = isect.v;

    const Spectrum uv = emitted_colour(*texcoord_scene("UV"), ds, ray, isect);
    /* The UV pairs of corners 3, 4, 5 are QUAD_UVS entries 6..11 (pair 2c, 2c + 1 for corner c).
     */
    const float uv_a[2] = {QUAD_UVS[6], QUAD_UVS[7]};
    const float uv_b[2] = {QUAD_UVS[8], QUAD_UVS[9]};
    const float uv_c[2] = {QUAD_UVS[10], QUAD_UVS[11]};
    check_colour(uv,
                 ref_interpolate(u, v, uv_a[0], uv_b[0], uv_c[0]),
                 ref_interpolate(u, v, uv_a[1], uv_b[1], uv_c[1]),
                 0.0f);
    check_colour(uv, 0.375f, 0.5625f, 0.0f);

    /* Generated: vertices 3, 1, 2 of the quad, in corner order. */
    const float *g3 = QUAD_GENERATED.data() + 9;
    const float *g1 = QUAD_GENERATED.data() + 3;
    const float *g2 = QUAD_GENERATED.data() + 6;
    const Spectrum generated = emitted_colour(*texcoord_scene("Generated"), ds, ray, isect);
    check_colour(generated,
                 ref_interpolate(u, v, g3[0], g1[0], g2[0]),
                 ref_interpolate(u, v, g3[1], g1[1], g2[1]),
                 ref_interpolate(u, v, g3[2], g1[2], g2[2]));
    check_colour(generated, 0.75f, 1.0625f, 0.5f);

    /* Object: the world point less the object's translation, the object-space point (0.5, 0.75,
     * 0). */
    const Spectrum object = emitted_colour(*texcoord_scene("Object"), ds, ray, isect);
    check_colour(object, 0.5f, 0.75f, 0.0f);
  }

  /* Hit B, the triangle of mesh 1 (global 2, local 0): its UV block starts at corner 6 (the quad's
   * six corners), with the correction offset 6 - 3 * 2 = 0, so global corner 3 * 2 + k is entry 6
   * + k. The UV is 0.25 (0.25, 0.5) + 0.25 (1, 0) + 0.5 (0, 0.75) = (0.3125, 0.5). Its Generated
   * block starts at vertex 4 of attributes_float3, and the vertices are 0, 1, 2: 0.25 (1, 1, 1) +
   * 0.25 (0, 2, 0) + 0.5 (0.5, 0, 0.25) = (0.5, 0.75, 0.375). The Object: (2.25, 0.5, -1) less (2,
   * 0, -1) = (0.25, 0.5, 0). */
  {
    const PainterlyRay ray = triangle_hit_ray();
    const PainterlyIntersection isect = triangle_hit();
    const float u = isect.u;
    const float v = isect.v;

    const Spectrum uv = emitted_colour(*texcoord_scene("UV"), ds, ray, isect);
    check_colour(uv,
                 ref_interpolate(u, v, TRI_UVS[0], TRI_UVS[2], TRI_UVS[4]),
                 ref_interpolate(u, v, TRI_UVS[1], TRI_UVS[3], TRI_UVS[5]),
                 0.0f);
    check_colour(uv, 0.3125f, 0.5f, 0.0f);

    const Spectrum generated = emitted_colour(*texcoord_scene("Generated"), ds, ray, isect);
    check_colour(generated,
                 ref_interpolate(u, v, TRI_GENERATED[0], TRI_GENERATED[3], TRI_GENERATED[6]),
                 ref_interpolate(u, v, TRI_GENERATED[1], TRI_GENERATED[4], TRI_GENERATED[7]),
                 ref_interpolate(u, v, TRI_GENERATED[2], TRI_GENERATED[5], TRI_GENERATED[8]));
    check_colour(generated, 0.5f, 0.75f, 0.375f);

    const Spectrum object = emitted_colour(*texcoord_scene("Object"), ds, ray, isect);
    check_colour(object, 0.25f, 0.5f, 0.0f);
  }
}

TEST_CASE("painterly svm texture coordinate: an analytic hit has no attributes")
{
  PainterlyDeviceScene ds;
  build_device_scene(ds);

  /* The plane y = 1, hit at P = (0, 1, 0) by the ray from the origin along +y with t = 1. UV is
   * not found for OBJECT_NONE, so it is zero. Generated falls back to the shading position, and
   * Object is the shading position too, since no object transform applies. */
  const PainterlyRay ray{make_double3(0.0), make_double3(0.0, 1.0, 0.0)};
  PainterlyIntersection isect;
  isect.t = 1.0;
  isect.kind = HIT_ANALYTIC;
  isect.index = 0;

  check_colour(emitted_colour(*texcoord_scene("UV"), ds, ray, isect), 0.0f, 0.0f, 0.0f);
  check_colour(emitted_colour(*texcoord_scene("Generated"), ds, ray, isect), 0.0f, 1.0f, 0.0f);
  check_colour(emitted_colour(*texcoord_scene("Object"), ds, ray, isect), 0.0f, 1.0f, 0.0f);
}

CCL_NAMESPACE_END
