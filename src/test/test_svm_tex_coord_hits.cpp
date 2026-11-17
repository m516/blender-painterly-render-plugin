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
#include "util/color.h"
#include "util/progress.h"

#include <doctest/doctest.h>

#include <cmath>
#include <cstdint>
#include <memory>
#include <string>
#include <vector>

CCL_NAMESPACE_BEGIN

namespace {

/* Compiles the shader graph of `scene` as Cycles' device update does (card T6.5, T6.7). */
void compile(Scene &scene)
{
  Progress progress;
  PainterlyShaderManager &manager = static_cast<PainterlyShaderManager &>(*scene.shader_manager);
  manager.device_update(&scene.dscene, &scene, progress);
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

/* MESHATTR (R10): the named attributes that add_mesh stores, read through the vendored Attribute
 * node on a hit. The scene is a PainterlyScene, so the shader manager that names the attributes
 * (get_attribute_id) is the one device_update uses. Shader 0 emits one socket of an Attribute node
 * that reads `name`: Fac drives the Emission Strength, the other sockets drive its Color. */
namespace {

/* The quad of the attribute cases: the vertices and triangles of the quad above, one mesh and one
 * object (translation (1, 2, 4), as in the texture-coordinate cases). */
const std::vector<float> ATTR_VERTEX_WEIGHT = {10.0f, 11.0f, 12.0f, 13.0f};
const std::vector<float> ATTR_FACE_WEIGHT = {5.0f, 7.0f};

/* Corner k of triangle t is element 3t + k: (k, k + 0.5, k + 0.25) for the element's own k. */
std::vector<float> attr_corner_triple()
{
  std::vector<float> values;
  for (int corner = 0; corner < 6; corner++) {
    values.push_back(float(corner));
    values.push_back(float(corner) + 0.5f);
    values.push_back(float(corner) + 0.25f);
  }
  return values;
}

/* The byte colour of corner element i, channel k: 7 (4i + k) + 1 modulo 256. */
uint8_t attr_byte(const int i, const int k)
{
  return uint8_t(7 * (4 * i + k) + 1);
}

/* The device scene of an Attribute node reading `name` through `output`: one quad, object 0, with
 * a vertex float, a face float, a corner float3 and a corner byte colour. */
void attribute_device_scene(const char *name, const char *output, PainterlyDeviceScene &ds)
{
  painterly_cycles_shader_node_types();
  PainterlyScene scene;
  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  ShaderNode *attribute = graph->create_node(NodeType::find(ustring("attribute")));
  ShaderNode *emission = graph->create_node(NodeType::find(ustring("emission")));
  REQUIRE(attribute != nullptr);
  REQUIRE(emission != nullptr);
  static_cast<AttributeNode *>(attribute)->set_attribute(ustring(name));
  /* The Emission's defaults are not one (its Color is 0.8 and its Strength 10 here), so the socket
   * that the attribute does not drive is set to one: Fac drives the Strength, the others the
   * Color. */
  const bool fac = std::string(output) == "Fac";
  if (fac) {
    emission->input("Color")->set(make_float3(1.0f, 1.0f, 1.0f));
  }
  else {
    emission->input("Strength")->set(1.0f);
  }
  graph->connect(attribute->output(output), emission->input(fac ? "Strength" : "Color"));
  graph->connect(emission->output("Emission"), graph->output()->input("Surface"));
  const int shader = scene.add_shader(std::move(graph));
  const int node_material = scene.add_node_material(shader);

  std::vector<PainterlyMeshAttribute> attributes;
  PainterlyMeshAttribute vertex;
  vertex.name = "vertex_weight";
  vertex.domain = PainterlyAttributeDomain::Vertex;
  vertex.components = 1;
  vertex.values = ATTR_VERTEX_WEIGHT;
  attributes.push_back(vertex);
  PainterlyMeshAttribute face;
  face.name = "face_weight";
  face.domain = PainterlyAttributeDomain::Face;
  face.components = 1;
  face.values = ATTR_FACE_WEIGHT;
  attributes.push_back(face);
  PainterlyMeshAttribute corner;
  corner.name = "corner_triple";
  corner.domain = PainterlyAttributeDomain::Corner;
  corner.components = 3;
  corner.values = attr_corner_triple();
  attributes.push_back(corner);
  PainterlyMeshAttribute bytes;
  bytes.name = "byte_colour";
  bytes.domain = PainterlyAttributeDomain::Corner;
  bytes.components = 4;
  bytes.is_byte = true;
  for (int i = 0; i < 6; i++) {
    for (int k = 0; k < 4; k++) {
      bytes.bytes.push_back(attr_byte(i, k));
    }
  }
  attributes.push_back(bytes);

  const int quad = scene.add_mesh(
      QUAD_VERTICES, QUAD_TRIANGLES, {node_material, node_material}, {}, {}, {}, attributes);
  scene.add_object(quad, TRANSLATE_1_2_4, -1);
  scene.device_update(ds);
}

/* The emitted colour of shader 0 at `isect`, evaluated over the arrays device_update bound into
 * ds.cycles_globals() (the attribute arrays and the shader manager's named ids). */
Spectrum attribute_colour(const PainterlyDeviceScene &ds,
                          const PainterlyRay &ray,
                          const PainterlyIntersection &isect)
{
  KernelGlobalsCPU cycles = ds.cycles_globals();
  PainterlyGlobalsCPU globals = ds.globals();
  globals.cycles = &cycles;
  ShaderData sd = {};
  painterly_svm_shader_setup(&globals, ray, isect, 0, &sd);
  const KernelGlobals kg = &cycles;
  svm_eval_nodes<painterly_svm_surface_feature_mask, SHADER_TYPE_SURFACE>(
      kg, nullptr, &sd, nullptr, PathRayVisibility(0), uint32_t(0));
  return sd.closure_emission_background;
}

/* The colour that Cycles' byte attribute reads for one channel: the sRGB value bytes / 255 turned
 * to linear (kernel/geom/attribute.h:147-153, color_uchar4_to_float4 then color_srgb_to_linear).
 */
float attr_byte_linear(const int i, const int k)
{
  return color_srgb_to_linear(float(attr_byte(i, k)) / 255.0f);
}

}  // namespace

TEST_CASE("painterly svm mesh attributes: a vertex float and a face float read at the hit")
{
  /* The hit is triangle 1 (corners 3, 1, 2 of the quad), at (u, v) = (0.25, 0.5). The vertex
   * values of vertices 3, 1, 2 are 13, 11, 12: 0.25 * 13 + 0.25 * 11 + 0.5 * 12 = 12. The face
   * value of triangle 1 is 7, constant over the triangle. */
  PainterlyDeviceScene ds;
  attribute_device_scene("vertex_weight", "Fac", ds);
  const PainterlyIntersection isect = quad_hit();
  const float vertex = ref_interpolate(isect.u, isect.v, 13.0f, 11.0f, 12.0f);
  CHECK(vertex == 12.0f);
  check_colour(attribute_colour(ds, quad_hit_ray(), isect), vertex, vertex, vertex);

  attribute_device_scene("face_weight", "Fac", ds);
  check_colour(attribute_colour(ds, quad_hit_ray(), isect), 7.0f, 7.0f, 7.0f);
}

TEST_CASE("painterly svm mesh attributes: a corner float3 reads its three components per corner")
{
  /* Corners 3, 4, 5 of triangle 1 carry (3, 3.5, 3.25), (4, 4.5, 4.25), (5, 5.5, 5.25). */
  PainterlyDeviceScene ds;
  attribute_device_scene("corner_triple", "Vector", ds);
  const PainterlyIntersection isect = quad_hit();
  const Spectrum value = attribute_colour(ds, quad_hit_ray(), isect);
  check_colour(value, 4.25f, 4.75f, 4.5f);
  CHECK(value.x == ref_interpolate(isect.u, isect.v, 3.0f, 4.0f, 5.0f));
  CHECK(value.y == ref_interpolate(isect.u, isect.v, 3.5f, 4.5f, 5.5f));
  CHECK(value.z == ref_interpolate(isect.u, isect.v, 3.25f, 4.25f, 5.25f));
}

TEST_CASE("painterly svm mesh attributes: a corner byte colour reads as sRGB to linear")
{
  /* The corner colours of corners 3, 4, 5 are the bytes of attr_byte, converted to linear before
   * the interpolation, as the kernel fetches them (attribute.h:147-153). */
  PainterlyDeviceScene ds;
  attribute_device_scene("byte_colour", "Color", ds);
  const PainterlyIntersection isect = quad_hit();
  const Spectrum value = attribute_colour(ds, quad_hit_ray(), isect);
  float expected[3];
  float bytes_over_255[3];
  for (int k = 0; k < 3; k++) {
    expected[k] = ref_interpolate(
        isect.u, isect.v, attr_byte_linear(3, k), attr_byte_linear(4, k), attr_byte_linear(5, k));
    bytes_over_255[k] = ref_interpolate(isect.u,
                                        isect.v,
                                        float(attr_byte(3, k)) / 255.0f,
                                        float(attr_byte(4, k)) / 255.0f,
                                        float(attr_byte(5, k)) / 255.0f);
  }
  CHECK(std::abs(value.x - expected[0]) < 1e-5f);
  CHECK(std::abs(value.y - expected[1]) < 1e-5f);
  CHECK(std::abs(value.z - expected[2]) < 1e-5f);
  /* The linear value is not the byte scaled to [0, 1]: the conversion is visible in the result. */
  CHECK(std::abs(expected[0] - bytes_over_255[0]) > 1e-2f);
}

TEST_CASE("painterly svm mesh attributes: a name no mesh has reads zero")
{
  PainterlyDeviceScene ds;
  attribute_device_scene("no_such_attribute", "Color", ds);
  check_colour(attribute_colour(ds, quad_hit_ray(), quad_hit()), 0.0f, 0.0f, 0.0f);
}

CCL_NAMESPACE_END
