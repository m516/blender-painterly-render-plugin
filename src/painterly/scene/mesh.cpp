/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#include "painterly/scene/mesh.h"

#include <algorithm>

CCL_NAMESPACE_BEGIN

void PainterlyMesh::validate() const
{
  if (vertices.size() % size_t(PAINTERLY_POINT_FLOATS) != 0) {
    throw std::invalid_argument("PainterlyMesh: vertices must be 3 floats per vertex");
  }
  if (triangles.size() % size_t(PAINTERLY_TRIANGLE_CORNERS) != 0) {
    throw std::invalid_argument("PainterlyMesh: triangles must be 3 indices per triangle");
  }
  const size_t num_tris = triangles.size() / size_t(PAINTERLY_TRIANGLE_CORNERS);
  if (tri_material.size() != num_tris) {
    throw std::invalid_argument("PainterlyMesh: tri_material must have one entry per triangle");
  }
  if (!corner_normals.empty() && corner_normals.size() != num_tris *
                                                              size_t(PAINTERLY_TRIANGLE_CORNERS) *
                                                              size_t(PAINTERLY_POINT_FLOATS))
  {
    throw std::invalid_argument("PainterlyMesh: corner_normals must have 9 floats per triangle");
  }
  if (!tri_smooth.empty()) {
    if (corner_normals.empty()) {
      throw std::invalid_argument("PainterlyMesh: tri_smooth needs corner_normals");
    }
    if (tri_smooth.size() != num_tris) {
      throw std::invalid_argument("PainterlyMesh: tri_smooth must have one entry per triangle");
    }
  }
  if (!corner_uvs.empty() &&
      corner_uvs.size() != num_tris * size_t(PAINTERLY_TRIANGLE_CORNERS) * 2)
  {
    throw std::invalid_argument("PainterlyMesh: corner_uvs must have 6 floats per triangle");
  }
  const uint32_t num_verts = uint32_t(num_vertices());
  if (!generated.empty() && generated.size() != size_t(num_verts) * size_t(PAINTERLY_POINT_FLOATS))
  {
    throw std::invalid_argument("PainterlyMesh: generated must have 3 floats per vertex");
  }
  for (const uint32_t index : triangles) {
    if (index >= num_verts) {
      throw std::invalid_argument("PainterlyMesh: triangle index out of range");
    }
  }
  validate_attributes(num_verts, num_tris);
}

/* The std attributes' fixed domain, component count and dtype (_painterly.pyi, AttributeStd). The
 * byte colour is the only std that takes either dtype. */
static void validate_standard(const PainterlyMeshAttribute &attribute)
{
  struct Rule {
    int standard;
    PainterlyAttributeDomain domain;
    int components;
    bool byte_allowed;
    const char *name;
  };
  /* kernel/types.h: ATTR_STD_UV (corner float2), ATTR_STD_VERTEX_COLOR (corner float4 or byte),
   * ATTR_STD_UV_TANGENT (corner float3), ATTR_STD_UV_TANGENT_SIGN (corner float),
   * ATTR_STD_POINTINESS (vertex float, Cycles' attr_create_pointiness, mesh.cpp:413-531),
   * ATTR_STD_RANDOM_PER_ISLAND (face float, attr_create_random_per_island, mesh.cpp:573-600). */
  static const Rule rules[] = {
      {ATTR_STD_UV, PainterlyAttributeDomain::Corner, 2, false, "uv"},
      {ATTR_STD_VERTEX_COLOR, PainterlyAttributeDomain::Corner, 4, true, "vertex_color"},
      {ATTR_STD_UV_TANGENT, PainterlyAttributeDomain::Corner, 3, false, "uv_tangent"},
      {ATTR_STD_UV_TANGENT_SIGN, PainterlyAttributeDomain::Corner, 1, false, "uv_tangent_sign"},
      {ATTR_STD_POINTINESS, PainterlyAttributeDomain::Vertex, 1, false, "pointiness"},
      {ATTR_STD_RANDOM_PER_ISLAND, PainterlyAttributeDomain::Face, 1, false, "random_per_island"},
  };
  for (const Rule &rule : rules) {
    if (rule.standard != attribute.standard) {
      continue;
    }
    if (attribute.domain != rule.domain) {
      throw std::invalid_argument(std::string("PainterlyMesh: attribute \"") + rule.name +
                                  "\" must be on the " +
                                  (rule.domain == PainterlyAttributeDomain::Corner ? "corner" :
                                   rule.domain == PainterlyAttributeDomain::Face   ? "face" :
                                                                                     "vertex") +
                                  " domain");
    }
    if (attribute.components != rule.components) {
      throw std::invalid_argument(std::string("PainterlyMesh: attribute \"") + rule.name +
                                  "\" must have " + std::to_string(rule.components) +
                                  " components");
    }
    if (attribute.is_byte && !rule.byte_allowed) {
      throw std::invalid_argument(std::string("PainterlyMesh: attribute \"") + rule.name +
                                  "\" must be float32");
    }
    return;
  }
  throw std::invalid_argument("PainterlyMesh: unknown standard attribute");
}

void PainterlyMesh::validate_attributes(const int num_verts, const int num_tris) const
{
  if (has_corner_uvs() &&
      std::any_of(attributes.begin(), attributes.end(), [](const PainterlyMeshAttribute &a) {
        return a.standard == ATTR_STD_UV;
      }))
  {
    throw std::invalid_argument(
        "PainterlyMesh: a std \"uv\" attribute and corner_uvs are alternatives, not both");
  }
  for (size_t i = 0; i < attributes.size(); i++) {
    const PainterlyMeshAttribute &attribute = attributes[i];
    if (attribute.name.empty()) {
      throw std::invalid_argument("PainterlyMesh: an attribute name must not be empty");
    }
    for (size_t j = 0; j < i; j++) {
      if (attributes[j].name == attribute.name) {
        throw std::invalid_argument("PainterlyMesh: attribute names must be unique");
      }
      if (attribute.standard != ATTR_STD_NONE && attributes[j].standard == attribute.standard) {
        throw std::invalid_argument("PainterlyMesh: each std attribute may appear once");
      }
    }
    if (attribute.components < 1 || attribute.components > 4) {
      throw std::invalid_argument("PainterlyMesh: an attribute has 1 to 4 components");
    }
    if (attribute.is_byte &&
        (attribute.domain != PainterlyAttributeDomain::Corner || attribute.components != 4))
    {
      throw std::invalid_argument("PainterlyMesh: a byte attribute is a corner colour (k = 4)");
    }
    if (attribute.standard != ATTR_STD_NONE) {
      validate_standard(attribute);
    }
    const size_t values = attribute.num_elements(num_verts, num_tris) *
                          size_t(attribute.components);
    const size_t stored = attribute.is_byte ? attribute.bytes.size() : attribute.values.size();
    if (stored != values) {
      throw std::invalid_argument("PainterlyMesh: attribute \"" + attribute.name +
                                  "\" has the wrong number of values for its domain");
    }
  }
}

CCL_NAMESPACE_END
