/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

// MESHATTR (R10, A20-1): the named and std mesh attributes that add_mesh stores, as
// PainterlyScene::device_update writes them into the Cycles arrays
// (geometry_attributes.cpp:144-275, 417-421). The entries are read the way the kernel reads them:
// an entry's element index plus the map offset gives the array index (kernel/geom/attribute.h,
// triangle.h:300-335, attribute.h:116-152). The name-to-id lookup is the shader manager's
// (get_attribute_id) and is exercised by the Python sync tests; these cases read the map by
// position, because the named ids are not exported.

#include <doctest/doctest.h>

#include <cstdint>
#include <stdexcept>
#include <string>
#include <vector>

#include "kernel/types.h"
#include "painterly/scene/device_scene.h"
#include "painterly/scene/scene.h"
#include "painterly/util/math_double3.h"
#include "util/types.h"

#include "bitwise.h"

CCL_NAMESPACE_BEGIN

namespace {

/* The identity in float, as add_object takes the row-major 3x4 Blender exports. */
const float IDENTITY_3X4_FLOAT[12] = {
    1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f};

KernelPainterlyLobe attribute_test_diffuse()
{
  KernelPainterlyLobe lobe{};
  lobe.kind = LOBE_DIFFUSE;
  lobe.weight = make_double3(1.0);
  return lobe;
}

/* Two triangles over a quad: (0, 1, 2) and (0, 2, 3). */
const std::vector<float> QUAD_VERTICES = {
    0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 1.0f, 1.0f, 0.0f, 0.0f, 1.0f, 0.0f};
const std::vector<uint32_t> QUAD_TRIANGLES = {0, 1, 2, 0, 2, 3};

PainterlyMeshAttribute make_attribute(const std::string &name,
                                      const PainterlyAttributeDomain domain,
                                      const int components,
                                      const std::vector<float> &values)
{
  PainterlyMeshAttribute attribute;
  attribute.name = name;
  attribute.domain = domain;
  attribute.components = components;
  attribute.values = values;
  return attribute;
}

/* The map entry at the start of a mesh's block, read the way find_attr_offset steps through it:
 * entries sit at even positions, each followed by its zero second slot (ATTR_PRIM_TYPES). */
const AttributeMap &entry_at(const PainterlyDeviceScene &ds, const size_t index)
{
  return ds.cycles_attributes_map[index];
}

/* A mesh with one attribute of each kind on the quad; the entries of its block are at 0, 2, 4, 6.
 */
PainterlyMesh quad_mesh_with_attributes()
{
  PainterlyMesh mesh;
  mesh.vertices = QUAD_VERTICES;
  mesh.triangles = QUAD_TRIANGLES;
  mesh.tri_material = {0, 0};
  /* A vertex float (k = 1): the value of each vertex is its index plus 10. */
  mesh.attributes.push_back(make_attribute(
      "vertex_weight", PainterlyAttributeDomain::Vertex, 1, {10.0f, 11.0f, 12.0f, 13.0f}));
  /* A face float2 (k = 2): one pair per triangle. */
  mesh.attributes.push_back(
      make_attribute("face_pair", PainterlyAttributeDomain::Face, 2, {1.0f, 2.0f, 3.0f, 4.0f}));
  /* A corner float3 (k = 3): one triple per corner, 2 triangles x 3 corners. */
  std::vector<float> corner_triple;
  for (int corner = 0; corner < 6; corner++) {
    corner_triple.push_back(float(corner));
    corner_triple.push_back(float(corner) + 0.5f);
    corner_triple.push_back(float(corner) + 0.25f);
  }
  mesh.attributes.push_back(
      make_attribute("corner_triple", PainterlyAttributeDomain::Corner, 3, corner_triple));
  /* A byte colour on the corner domain: (T, 3, 4) uint8. */
  PainterlyMeshAttribute bytes;
  bytes.name = "byte_colour";
  bytes.domain = PainterlyAttributeDomain::Corner;
  bytes.components = 4;
  bytes.is_byte = true;
  for (int i = 0; i < 6 * 4; i++) {
    bytes.bytes.push_back(uint8_t(7 * i + 1));
  }
  mesh.attributes.push_back(bytes);
  return mesh;
}

}  // namespace

TEST_CASE("painterly mesh attributes: each domain and component count lands at its kernel index")
{
  PainterlyScene scene;
  scene.add_material({attribute_test_diffuse()}, make_double3(0.0));
  const PainterlyMesh mesh = quad_mesh_with_attributes();
  scene.add_mesh(mesh.vertices, mesh.triangles, mesh.tri_material, {}, {}, {}, mesh.attributes);
  scene.add_object(0, IDENTITY_3X4_FLOAT, -1);

  PainterlyDeviceScene ds;
  scene.device_update(ds);

  /* Four entries, each with its second slot, then the two terminators (2 * 4 + 2 = 10 entries). */
  REQUIRE(ds.cycles_attributes_map.size() == 10u);

  /* Vertex float: element VERTEX, offset 0 (the mesh's first element), read at the local vertex.
   */
  const AttributeMap vertex = entry_at(ds, 0);
  CHECK(vertex.element == uint16_t(ATTR_ELEMENT_VERTEX));
  CHECK(vertex.type == uint8_t(NODE_ATTR_FLOAT));
  for (int v = 0; v < 4; v++) {
    CHECK(ds.cycles_attributes_float[size_t(vertex.offset + v)] == float(10 + v));
  }

  /* Face float2: element FACE, read at the global triangle (offset = base - tri_offset). */
  const AttributeMap face = entry_at(ds, 2);
  CHECK(face.element == uint16_t(ATTR_ELEMENT_FACE));
  CHECK(face.type == uint8_t(NODE_ATTR_FLOAT2));
  for (int t = 0; t < 2; t++) {
    const float2 pair = ds.cycles_attributes_float2[size_t(face.offset + t)];
    CHECK(pair.x == float(1 + 2 * t));
    CHECK(pair.y == float(2 + 2 * t));
  }

  /* Corner float3: element CORNER, read at 3 * global triangle + corner (offset = base - 3 * tri).
   */
  const AttributeMap corner = entry_at(ds, 4);
  CHECK(corner.element == uint16_t(ATTR_ELEMENT_CORNER));
  CHECK(corner.type == uint8_t(NODE_ATTR_FLOAT3));
  for (int t = 0; t < 2; t++) {
    for (int c = 0; c < 3; c++) {
      const packed_float3 value = ds.cycles_attributes_float3[size_t(corner.offset + 3 * t + c)];
      CHECK(value.x == float(3 * t + c));
      CHECK(value.z == float(3 * t + c) + 0.25f);
    }
  }

  /* Byte colour: CORNER_BYTE, the uchar4 at the same corner index, which the kernel converts. */
  const AttributeMap bytes = entry_at(ds, 6);
  CHECK(bytes.element == uint16_t(ATTR_ELEMENT_CORNER_BYTE));
  CHECK(bytes.type == uint8_t(NODE_ATTR_FLOAT4));
  for (int corner_index = 0; corner_index < 6; corner_index++) {
    const uchar4 value = ds.cycles_attributes_uchar4[size_t(bytes.offset + 3 * 0 + corner_index)];
    CHECK(value.x == uint8_t(7 * (4 * corner_index) + 1));
    CHECK(value.w == uint8_t(7 * (4 * corner_index + 3) + 1));
  }
}

TEST_CASE("painterly mesh attributes: two meshes with different attribute sets read their own")
{
  PainterlyScene scene;
  scene.add_material({attribute_test_diffuse()}, make_double3(0.0));
  PainterlyMesh first = quad_mesh_with_attributes();
  first.attributes.resize(1);  // vertex_weight only
  scene.add_mesh(
      first.vertices, first.triangles, first.tri_material, {}, {}, {}, first.attributes);

  PainterlyMesh second = quad_mesh_with_attributes();
  /* face_pair and corner_triple: the corner offset carries the first mesh's two triangles. */
  second.attributes = {second.attributes[1], second.attributes[2]};
  scene.add_mesh(
      second.vertices, second.triangles, second.tri_material, {}, {}, {}, second.attributes);
  scene.add_object(0, IDENTITY_3X4_FLOAT, -1);
  scene.add_object(1, IDENTITY_3X4_FLOAT, -1);

  PainterlyDeviceScene ds;
  scene.device_update(ds);
  /* The first mesh: one entry (2 slots) and 2 terminators, so the second mesh starts at index 4:
   * its face entry at 4 and its corner entry at 6, then 2 terminators. */
  REQUIRE(ds.cycles_attributes_map.size() == 10u);
  /* The second mesh's first triangle is global triangle 2 (after the first mesh's two). A face
   * index is the global triangle, so offset + 2 + t reads the block's element t, where
   * offset = base - tri_offset. */
  const AttributeMap second_face = entry_at(ds, 4);
  CHECK(second_face.element == uint16_t(ATTR_ELEMENT_FACE));
  CHECK(ds.cycles_attributes_float2.size() == 2u);
  for (int t = 0; t < 2; t++) {
    const float2 pair = ds.cycles_attributes_float2[size_t(second_face.offset + 2 + t)];
    CHECK(pair.x == float(1 + 2 * t));
  }
  /* A corner index is 3 * the global triangle plus the corner, and the offset is base minus
   * 3 * tri_offset (geometry_attributes.cpp:417-421). Reading corner k of triangle 2 + t at
   * offset + 3 * (2 + t) + c gives the block's element 3 * t + c, whose x is 3t + c. */
  const AttributeMap second_corner = entry_at(ds, 6);
  CHECK(second_corner.element == uint16_t(ATTR_ELEMENT_CORNER));
  CHECK(ds.cycles_attributes_float3.size() == 6u);
  for (int t = 0; t < 2; t++) {
    for (int c = 0; c < 3; c++) {
      const packed_float3 value =
          ds.cycles_attributes_float3[size_t(second_corner.offset + 3 * (2 + t) + c)];
      CHECK(value.x == float(3 * t + c));
    }
  }
}

TEST_CASE("painterly mesh attributes: a std uv is the render map and its tangents register twins")
{
  PainterlyScene scene;
  scene.add_material({attribute_test_diffuse()}, make_double3(0.0));
  PainterlyMesh mesh;
  mesh.vertices = QUAD_VERTICES;
  mesh.triangles = QUAD_TRIANGLES;
  mesh.tri_material = {0, 0};
  PainterlyMeshAttribute uv = make_attribute(
      "uv", PainterlyAttributeDomain::Corner, 2, std::vector<float>(6 * 2, 0.5f));
  uv.standard = ATTR_STD_UV;
  PainterlyMeshAttribute tangent = make_attribute(
      "uv.tangent", PainterlyAttributeDomain::Corner, 3, std::vector<float>(6 * 3, 1.0f));
  tangent.standard = ATTR_STD_UV_TANGENT;
  mesh.attributes = {uv, tangent};
  scene.add_mesh(mesh.vertices, mesh.triangles, mesh.tri_material, {}, {}, {}, mesh.attributes);
  scene.add_object(0, IDENTITY_3X4_FLOAT, -1);

  PainterlyDeviceScene ds;
  scene.device_update(ds);
  /* uv: its std pair; uv.tangent: a named pair, the std pair and the undisplaced twin, each with a
   * second slot. The mesh's block is 2 * 5 + 2 entries. */
  bool has_uv = false;
  bool has_tangent = false;
  bool has_twin = false;
  for (size_t i = 0; i + 1 < ds.cycles_attributes_map.size(); i += 2) {
    const uint64_t id = ds.cycles_attributes_map[i].id;
    has_uv = has_uv || id == uint64_t(ATTR_STD_UV);
    has_tangent = has_tangent || id == uint64_t(ATTR_STD_UV_TANGENT);
    has_twin = has_twin || id == uint64_t(ATTR_STD_UV_TANGENT_UNDISPLACED);
  }
  CHECK(has_uv);
  CHECK(has_tangent);
  CHECK(has_twin);
  /* The std uv is the same corner float2 array the render map uses, so the element is CORNER. */
  CHECK(ds.cycles_attributes_map[0].element == uint16_t(ATTR_ELEMENT_CORNER));
  CHECK(ds.cycles_attributes_map[0].type == uint8_t(NODE_ATTR_FLOAT2));
}

TEST_CASE("painterly mesh attributes: invalid attributes are rejected")
{
  PainterlyScene scene;
  const int material = scene.add_material({attribute_test_diffuse()}, make_double3(0.0));
  const PainterlyMesh base = quad_mesh_with_attributes();

  /* A std uv next to corner_uvs is an error (the two are alternatives). */
  PainterlyMesh clash = base;
  clash.attributes = {
      make_attribute("uv", PainterlyAttributeDomain::Corner, 2, std::vector<float>(12, 0.0f))};
  clash.attributes.front().standard = ATTR_STD_UV;
  const std::vector<float> corner_uvs(12, 0.0f);
  CHECK_THROWS_AS(scene.add_mesh(clash.vertices,
                                 clash.triangles,
                                 {material, material},
                                 {},
                                 corner_uvs,
                                 {},
                                 clash.attributes),
                  std::invalid_argument);

  /* A std uv with three components (its k is 2). */
  PainterlyMesh wrong_k = base;
  wrong_k.attributes = {
      make_attribute("uv", PainterlyAttributeDomain::Corner, 3, std::vector<float>(18, 0.0f))};
  wrong_k.attributes.front().standard = ATTR_STD_UV;
  CHECK_THROWS_AS(scene.add_mesh(wrong_k.vertices,
                                 wrong_k.triangles,
                                 {material, material},
                                 {},
                                 {},
                                 {},
                                 wrong_k.attributes),
                  std::invalid_argument);

  /* Two names that are equal. */
  PainterlyMesh duplicate = base;
  duplicate.attributes.push_back(duplicate.attributes.front());
  CHECK_THROWS_AS(scene.add_mesh(duplicate.vertices,
                                 duplicate.triangles,
                                 {material, material},
                                 {},
                                 {},
                                 {},
                                 duplicate.attributes),
                  std::invalid_argument);

  /* A wrong number of values for the domain: a face attribute with one value per corner. */
  PainterlyMesh short_face = base;
  short_face.attributes = {make_attribute(
      "face_pair", PainterlyAttributeDomain::Face, 2, std::vector<float>(12, 0.0f))};
  CHECK_THROWS_AS(scene.add_mesh(short_face.vertices,
                                 short_face.triangles,
                                 {material, material},
                                 {},
                                 {},
                                 {},
                                 short_face.attributes),
                  std::invalid_argument);
}

CCL_NAMESPACE_END
