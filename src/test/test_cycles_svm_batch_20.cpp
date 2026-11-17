/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* V1X-ATTRS (batch 20's Vertex Color node): the vendored VertexColorNode compiled by
 * PainterlyShaderManager and evaluated by the generated svm_eval_nodes() (NODE_VERTEX_COLOR,
 * kernel/svm/vertex_color.h), on a painterly hit of a mesh that carries its colour attributes
 * (MESHATTR's add_mesh). Shader 0 emits the Color or the Alpha of a Vertex Color node; the value
 * read is sd.closure_emission_background (kernel/closure/emissive.h:29-38).
 *
 * Every expected value is derived here: the interpolation repeats triangle_ref_interpolate()
 * (kernel/geom/triangle.h:23-27) on the element values, and a byte colour is read as Cycles does
 * (kernel/geom/attribute.h:147-153): colour channels through color_srgb_to_linear, alpha as
 * bytes / 255. The byte values and the corner floats are dyadic or small integers, so the
 * float32 arithmetic is exact. */

#include "painterly/kernel/svm/collect.h"
#include "painterly/kernel/svm/shader_data.h"
#include "painterly/scene/device_scene.h"
#include "painterly/scene/scene.h"
#include "painterly/scene/svm/shader_manager.h"
#include "painterly/util/math_double3.h"

#include "cycles/shader_node_registry.h"
#include "graph/node_type.h"
#include "scene/scene.h"
#include "scene/shader.h"
#include "scene/shader_graph.h"
#include "scene/shader_nodes.h"

#include "util/color.h"

#include <doctest/doctest.h>

#include <cmath>
#include <cstdint>
#include <memory>
#include <string>
#include <vector>

using namespace painterly;

namespace {

/* The quad of the cases: vertices (0,0,0) (1,0,0) (0,1,0) (1,1,0), triangles (0,1,2) and (3,1,2),
 * one object translated by (1, 2, 4). Corner k of triangle t is element 3t + k (MESHATTR). The hit
 * is on triangle 1 at (u, v) = (0.25, 0.5), so its corners are elements 3, 4 and 5. */
const std::vector<float> QUAD_VERTICES = {
    0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 1.0f, 1.0f, 0.0f};
const std::vector<uint32_t> QUAD_TRIANGLES = {0, 1, 2, 3, 1, 2};
const float TRANSLATE_1_2_4[12] = {
    1.0f, 0.0f, 0.0f, 1.0f, 0.0f, 1.0f, 0.0f, 2.0f, 0.0f, 0.0f, 1.0f, 4.0f};

/* Float-for-float the operations of triangle_ref_interpolate() (kernel/geom/triangle.h:23-27). */
float ref_interpolate(const float u, const float v, const float f0, const float f1, const float f2)
{
  return (1.0f - u - v) * f0 + u * f1 + v * f2;
}

/* The float colour of corner element i: (i, i + 0.5, i + 0.25, 1 + i / 4), all exact in float32.
 */
float float_colour(const int i, const int k)
{
  const float base = float(i);
  if (k == 0) {
    return base;
  }
  if (k == 1) {
    return base + 0.5f;
  }
  if (k == 2) {
    return base + 0.25f;
  }
  return 1.0f + base * 0.25f;
}

/* The byte colour of corner element i, channel k: 7 (4i + k) + 1 modulo 256 (MESHATTR's pattern).
 */
uint8_t byte_colour(const int i, const int k)
{
  return uint8_t(7 * (4 * i + k) + 1);
}

/* A scene whose shader 0 emits `output` (Color or Alpha) of a Vertex Color node reading
 * `layer` (empty: the default colour), with Strength 1 and Color 1 where Alpha drives the
 * Strength. The quad carries a named float colour "Col" and a default byte colour (std
 * vertex_color). */
void vertex_colour_device_scene(const std::string &layer,
                                const char *output,
                                PainterlyDeviceScene &ds)
{
  painterly_cycles_shader_node_types();
  PainterlyScene scene;
  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  ShaderNode *colour = graph->create_node(NodeType::find(ustring("vertex_color")));
  ShaderNode *emission = graph->create_node(NodeType::find(ustring("emission")));
  REQUIRE(colour != nullptr);
  REQUIRE(emission != nullptr);
  static_cast<VertexColorNode *>(colour)->set_layer_name(ustring(layer));
  const bool alpha = std::string(output) == "Alpha";
  if (alpha) {
    emission->input("Color")->set(make_float3(1.0f, 1.0f, 1.0f));
  }
  else {
    emission->input("Strength")->set(1.0f);
  }
  graph->connect(colour->output(output), emission->input(alpha ? "Strength" : "Color"));
  graph->connect(emission->output("Emission"), graph->output()->input("Surface"));
  const int shader = scene.add_shader(std::move(graph));
  const int node_material = scene.add_node_material(shader);

  std::vector<PainterlyMeshAttribute> attributes;
  PainterlyMeshAttribute named;
  named.name = "Col";
  named.domain = PainterlyAttributeDomain::Corner;
  named.components = 4;
  for (int i = 0; i < 6; i++) {
    for (int k = 0; k < 4; k++) {
      named.values.push_back(float_colour(i, k));
    }
  }
  attributes.push_back(named);

  PainterlyMeshAttribute standard;
  standard.name = "Default";
  standard.domain = PainterlyAttributeDomain::Corner;
  standard.standard = ATTR_STD_VERTEX_COLOR;
  standard.components = 4;
  standard.is_byte = true;
  for (int i = 0; i < 6; i++) {
    for (int k = 0; k < 4; k++) {
      standard.bytes.push_back(byte_colour(i, k));
    }
  }
  attributes.push_back(standard);

  const int quad = scene.add_mesh(
      QUAD_VERTICES, QUAD_TRIANGLES, {node_material, node_material}, {}, {}, {}, attributes);
  scene.add_object(quad, TRANSLATE_1_2_4, -1);
  scene.device_update(ds);
}

/* The emitted colour of shader 0 at the hit of triangle 1 of object 0 (world point (1.5, 2.75, 4)
 * from z = 8 along -z, t = 4, (u, v) = (0.25, 0.5)), evaluated over the arrays device_update
 * bound. */
Spectrum emitted_colour(const PainterlyDeviceScene &ds)
{
  KernelGlobalsCPU cycles = ds.cycles_globals();
  PainterlyGlobalsCPU globals = ds.globals();
  globals.cycles = &cycles;
  PainterlyRay ray{make_double3(1.5, 2.75, 8.0), make_double3(0.0, 0.0, -1.0)};
  PainterlyIntersection isect;
  isect.t = 4.0;
  isect.kind = HIT_TRIANGLE;
  isect.index = 0;
  isect.prim = 1;
  isect.u = 0.25f;
  isect.v = 0.5f;
  isect.Ng = make_double3(0.0, 0.0, -1.0);
  ShaderData sd = {};
  painterly_svm_shader_setup(&globals, ray, isect, 0, &sd);
  const KernelGlobals kg = &cycles;
  svm_eval_nodes<painterly_svm_surface_feature_mask, SHADER_TYPE_SURFACE>(
      kg, nullptr, &sd, nullptr, PathRayVisibility(0), uint32_t(0));
  return sd.closure_emission_background;
}

}  // namespace

TEST_CASE("painterly svm vertex color: a named float colour reads its Color and Alpha at the hit")
{
  /* Triangle 1's corners are elements 3, 4, 5, weighted (1 - u - v), u, v = 0.5, 0.25, 0.25. */
  const float u = 0.25f;
  const float v = 0.5f;
  PainterlyDeviceScene colour_ds;
  vertex_colour_device_scene("Col", "Color", colour_ds);
  const Spectrum colour = emitted_colour(colour_ds);
  CHECK(colour.x ==
        ref_interpolate(u, v, float_colour(3, 0), float_colour(4, 0), float_colour(5, 0)));
  CHECK(colour.y ==
        ref_interpolate(u, v, float_colour(3, 1), float_colour(4, 1), float_colour(5, 1)));
  CHECK(colour.z ==
        ref_interpolate(u, v, float_colour(3, 2), float_colour(4, 2), float_colour(5, 2)));

  PainterlyDeviceScene alpha_ds;
  vertex_colour_device_scene("Col", "Alpha", alpha_ds);
  const Spectrum alpha = emitted_colour(alpha_ds);
  const float w = ref_interpolate(
      u, v, float_colour(3, 3), float_colour(4, 3), float_colour(5, 3));
  CHECK(alpha.x == w);
  CHECK(alpha.y == w);
  CHECK(alpha.z == w);
}

TEST_CASE(
    "painterly svm vertex color: the default colour is a byte colour read as Cycles reads it")
{
  /* A byte colour: the colour channels are sRGB bytes / 255 turned to linear
   * (color_srgb_to_linear, kernel/geom/attribute.h:147-153); alpha stays bytes / 255. The three
   * channels are interpolated after the conversion, as primitive_surface_attribute does. */
  auto linear = [](int i, int k) {
    return color_srgb_to_linear(float(byte_colour(i, k)) / 255.0f);
  };
  auto alpha_of = [](int i) { return float(byte_colour(i, 3)) / 255.0f; };
  const float u = 0.25f;
  const float v = 0.5f;
  PainterlyDeviceScene colour_ds;
  vertex_colour_device_scene("", "Color", colour_ds);
  const Spectrum colour = emitted_colour(colour_ds);
  /* The kernel's fetch multiplies the linear channels by the rec709_to_rgb matrix
   * (kernel/geom/attribute.h:150), which the expected value does not: they differ by float32
   * round-off only. Bound: about 10 float32 operations (the matrix's 3 products and 2 sums, the
   * interpolation's 3 products and 2 sums) on values of magnitude at most 2, each with relative
   * error at most 2^-24, give at most 20 * 2^-24 < 2^-19. */
  const float tolerance = 1.0f / float(1 << 19);
  CHECK(std::abs(colour.x - ref_interpolate(u, v, linear(3, 0), linear(4, 0), linear(5, 0))) <
        tolerance);
  CHECK(std::abs(colour.y - ref_interpolate(u, v, linear(3, 1), linear(4, 1), linear(5, 1))) <
        tolerance);
  CHECK(std::abs(colour.z - ref_interpolate(u, v, linear(3, 2), linear(4, 2), linear(5, 2))) <
        tolerance);

  PainterlyDeviceScene alpha_ds;
  vertex_colour_device_scene("", "Alpha", alpha_ds);
  const Spectrum alpha = emitted_colour(alpha_ds);
  CHECK(alpha.x == ref_interpolate(u, v, alpha_of(3), alpha_of(4), alpha_of(5)));
}

TEST_CASE("painterly svm vertex color: a colour layer the mesh lacks reads zero")
{
  PainterlyDeviceScene ds;
  vertex_colour_device_scene("Missing", "Color", ds);
  const Spectrum colour = emitted_colour(ds);
  CHECK(colour.x == 0.0f);
  CHECK(colour.y == 0.0f);
  CHECK(colour.z == 0.0f);
}
