/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#include "painterly/scene/device_scene.h"

#include <algorithm>
#include <array>
#include <memory>
#include <mutex>
#include <stdexcept>
#include <string>
#include <vector>

#include "painterly/scene/scene.h"
#include "painterly/scene/svm/shader_manager.h"
#include "painterly/util/math_double3.h"
#include "scene/image.h"
#include "scene/scene.h"
#include "util/transform.h"
#include "util/types_normal.h"
#include "util/types_uint3.h"

CCL_NAMESPACE_BEGIN

namespace {

/* V1X-COLOUR-ROWS: the matrix of a row-major 3x3 as a Cycles Transform (rows x, y, z). */
Transform colour_matrix_transform(const std::array<float, 9> &m)
{
  return make_transform(m[0], m[1], m[2], 0.0f, m[3], m[4], m[5], 0.0f, m[6], m[7], m[8], 0.0f);
}

/* Row-major 3x3 product a * b. */
void painterly_matmul_3x3(const double a[9], const double b[9], double out[9])
{
  for (int r = 0; r < 3; r++) {
    for (int c = 0; c < 3; c++) {
      out[3 * r + c] = a[3 * r + 0] * b[0 + c] + a[3 * r + 1] * b[3 + c] + a[3 * r + 2] * b[6 + c];
    }
  }
}

/* R(e), the XYZ Euler rotation of `euler` (radians), row-major, in double. Cycles'
 * euler_to_transform evaluates cosf/sinf in float and stores the result as Transform's rows x, y,
 * z (util/transform.h), so the nine entries are the float values widened to double (SPEC §1). */
void painterly_euler_rotation(const float3 euler, double out[9])
{
  const Transform t = euler_to_transform(euler);
  out[0] = double(t.x.x);
  out[1] = double(t.x.y);
  out[2] = double(t.x.z);
  out[3] = double(t.y.x);
  out[4] = double(t.y.y);
  out[5] = double(t.y.z);
  out[6] = double(t.z.x);
  out[7] = double(t.z.y);
  out[8] = double(t.z.z);
}

/* A smooth mesh's corner normal as the kernel sees it. Cycles stores each corner normal packed
 * (packed_normal: an octahedral encoding, 16 bits per axis, written at
 * blender/mesh.cpp:755-767) and decodes it in the kernel (util/types_normal.h:26-40). Painterly
 * does the same round trip at device update, so the shading normal of the SVM and the bounce
 * equals Cycles'. */
float3 painterly_packed_corner_normal(const float *n)
{
  return packed_normal(make_float3(n[0], n[1], n[2])).decode();
}

}  // namespace

PainterlyDeviceScene::~PainterlyDeviceScene()
{
  clear_bvh();
}

/* Binds the device scene empty (BRIEF.md section 2, "B1"): zero shaders and zero objects, so every
 * array of kernel/data_arrays.h has width 0 and a null pointer (KernelGlobalsCPU's kernel_array
 * defaults, src/cycles/shim/kernel/device/cpu/globals.h:31-45), and KernelData has Cycles' closure
 * budget. B2 and B3 fill the arrays; the pointer never changes, so a device_update that throws
 * cannot leave it dangling. */
PainterlyDeviceScene::PainterlyDeviceScene() : cycles_dscene_(make_unique<DeviceScene>())
{
  cycles_.data.max_closures = MAX_CLOSURE;
  globals_.cycles = &cycles_;
  /* The ray-trace entry points of the Cycles side reach painterly's globals through this pointer
   * (V1X-N31, painterly/kernel/bvh/raytrace_shim.h). */
  cycles_.painterly = &globals_;
}

void PainterlyDeviceScene::clear_bvh()
{
  if (bvh_) {
    painterly_embree_scene_free(bvh_);
    bvh_ = nullptr;
  }
  globals_.bvh = nullptr;
}

void PainterlyDeviceScene::set_bvh(PainterlyEmbreeScene *scene)
{
  clear_bvh();
  bvh_ = scene;
  globals_.bvh = bvh_;
}

void PainterlyDeviceScene::bind_globals()
{
  globals_.data = &data;
  globals_.analytic = array_or_null(analytic);
  globals_.num_analytic = int(analytic.size());
  globals_.materials = array_or_null(materials);
  globals_.num_materials = int(materials.size());
  globals_.lobes = array_or_null(lobes);
  globals_.num_lobes = int(lobes.size());
  globals_.suns = array_or_null(suns);
  globals_.objects = array_or_null(objects);
  globals_.num_objects = int(objects.size());
  globals_.meshes = array_or_null(meshes);
  globals_.num_meshes = int(meshes.size());
  globals_.tri_material = array_or_null(tri_material);
  globals_.tri_corner_normals = array_or_null(tri_corner_normals);
  globals_.tri_flat = array_or_null(tri_flat);
  globals_.bvh = bvh_;

  /* Cycles' arrays (M6b B3). The writes go to the Cycles globals this device scene owns. */
  cycles_.objects.data = array_or_null(cycles_objects);
  cycles_.objects.width = int(cycles_objects.size());
  cycles_.object_flag.data = array_or_null(cycles_object_flag);
  cycles_.object_flag.width = int(cycles_object_flag.size());
  cycles_.particles.data = array_or_null(cycles_particles);
  cycles_.particles.width = int(cycles_particles.size());
  cycles_.tri_vindex.data = array_or_null(cycles_tri_vindex);
  cycles_.tri_vindex.width = int(cycles_tri_vindex.size());
  cycles_.tri_verts.data = array_or_null(cycles_tri_verts);
  cycles_.tri_verts.width = int(cycles_tri_verts.size());
  cycles_.attributes_map.data = array_or_null(cycles_attributes_map);
  cycles_.attributes_map.width = int(cycles_attributes_map.size());
  cycles_.attributes_float2.data = array_or_null(cycles_attributes_float2);
  cycles_.attributes_float2.width = int(cycles_attributes_float2.size());
  cycles_.attributes_float3.data = array_or_null(cycles_attributes_float3);
  cycles_.attributes_float3.width = int(cycles_attributes_float3.size());
  cycles_.attributes_float.data = array_or_null(cycles_attributes_float);
  cycles_.attributes_float.width = int(cycles_attributes_float.size());
  cycles_.attributes_float4.data = array_or_null(cycles_attributes_float4);
  cycles_.attributes_float4.width = int(cycles_attributes_float4.size());
  cycles_.attributes_uchar4.data = array_or_null(cycles_attributes_uchar4);
  cycles_.attributes_uchar4.width = int(cycles_attributes_uchar4.size());
  /* The image arrays (CORE-1): the device scene's copies, never the host manager's vectors. */
  cycles_.image_textures.data = array_or_null(cycles_image_textures);
  cycles_.image_textures.width = int(cycles_image_textures.size());
  cycles_.image_info.data = array_or_null(cycles_image_info);
  cycles_.image_info.width = int(cycles_image_info.size());
  /* The IES table (V1X-NODES batch 29; kernel/util/ies.h reads it as kernel_data_fetch(ies, ...)).
   */
  cycles_.ies.data = array_or_null(cycles_ies);
  cycles_.ies.width = int(cycles_ies.size());
}

PainterlyGlobalsCPU PainterlyDeviceScene::globals() const
{
  return globals_;
}

const KernelGlobalsCPU &PainterlyDeviceScene::cycles_globals() const
{
  return cycles_;
}

const DeviceScene &PainterlyDeviceScene::cycles_device_scene() const
{
  return *cycles_dscene_;
}

void PainterlyScene::device_update(PainterlyDeviceScene &ds)
{
  /* CORE-2: the scene's mutex covers the whole update, which writes cycles_->dscene and the
   * shaders' ids and reads every list that a mutator writes. */
  const std::unique_lock<std::mutex> lock = lock_scene();
  /* The strong guarantee: every array and the Embree scene are built in locals below, and `ds` is
   * written only by the commit at the end, after every check has passed. A throw therefore leaves
   * the device scene exactly as it was: its arrays, its kernel data, the BVH and the pointers that
   * bind_globals() set (they would otherwise dangle after a reallocation). */
  std::vector<KernelPainterlyMaterial> new_materials;
  std::vector<KernelPainterlyLobe> new_lobes;
  std::vector<KernelPainterlyAnalytic> new_analytic;
  std::vector<KernelPainterlyMesh> new_meshes;
  std::vector<int> new_tri_material;
  std::vector<float> new_tri_corner_normals;
  std::vector<uint8_t> new_tri_flat;
  std::vector<KernelPainterlyObject> new_objects;
  std::vector<KernelPainterlySun> new_suns;
  KernelPainterlyData new_data{};
  /* Cycles' arrays and camera (M6b B3), built here and committed at the end like the others. */
  std::vector<packed_float3> new_cycles_tri_verts;
  std::vector<packed_uint3> new_cycles_tri_vindex;
  std::vector<float2> new_cycles_attributes_float2;
  std::vector<packed_float3> new_cycles_attributes_float3;
  std::vector<float> new_cycles_attributes_float;
  std::vector<float4> new_cycles_attributes_float4;
  std::vector<uchar4> new_cycles_attributes_uchar4;
  std::vector<AttributeMap> new_cycles_attributes_map;
  std::vector<KernelObject> new_cycles_objects;
  std::vector<uint> new_cycles_object_flag;
  /* The dummy particle (scene/particles.cpp:49-57): the one entry the Particle Info node reads. */
  std::vector<KernelParticle> new_cycles_particles{KernelParticle{}};
  KernelCamera new_cycles_cam{};
  /* Per mesh: its first attribute-map entry and its first vertex in new_cycles_tri_verts. */
  std::vector<uint32_t> new_mesh_map_offsets;
  std::vector<int> new_mesh_vertex_offsets;
  /* Owns the new Embree scene until the device scene takes it, so a throw after the build frees
   * it. */
  std::unique_ptr<PainterlyEmbreeScene, decltype(&painterly_embree_scene_free)> new_bvh(
      nullptr, painterly_embree_scene_free);

  /* --- Materials: flatten the lobes (SPEC §6). --- */
  for (const PainterlyMaterial &material : materials) {
    material.validate();
    /* A node material names a shader of this scene; the SVM would read past svm_nodes otherwise.
     */
    if (material.shader >= 0 && size_t(material.shader) >= cycles_->shaders.size()) {
      throw std::invalid_argument(
          "PainterlyScene::device_update: material shader index out of range");
    }
    /* CORE-4: Cycles compiles only a referenced shader (SVMCompiler.compile_type.inc:69), so an
     * unreferenced one would render black with no error. add_node_material references the shader;
     * an edit of the public `materials` list may not have. */
    if (material.shader >= 0 && cycles_->shaders[size_t(material.shader)]->reference_count() == 0)
    {
      throw std::invalid_argument("PainterlyScene::device_update: material shader " +
                                  std::to_string(material.shader) +
                                  " is not referenced (its reference_count() is 0)");
    }
    KernelPainterlyMaterial kernel_material{};
    kernel_material.lobe_offset = int(new_lobes.size());
    kernel_material.num_lobes = int(material.lobes.size());
    kernel_material.emission = material.emission;
    /* -1 for a constant material, whose lobes are its own; >= 0 for a node material, the Cycles
     * shader id whose jump entry the SVM starts at (painterly/kernel/types.h, BRIEF.md:30-34).
     * Shader ids are the indices of PainterlyScene::add_shader, which the shader manager numbers
     * in the same order. */
    kernel_material.cycles_shader = material.shader;
    new_lobes.insert(new_lobes.end(), material.lobes.begin(), material.lobes.end());
    new_materials.push_back(kernel_material);
  }

  /* --- Analytic primitives, in scene-list order (SPEC §5, §9). --- */
  new_analytic.reserve(analytic.size());
  for (const PainterlyAnalyticPrimitive &prim : analytic) {
    if (prim.material < 0 || size_t(prim.material) >= materials.size()) {
      throw std::invalid_argument("PainterlyScene::device_update: material index out of range");
    }
    KernelPainterlyAnalytic kernel_prim{};
    kernel_prim.type = prim.type;
    kernel_prim.intersection = prim.intersection;
    kernel_prim.material = prim.material;
    kernel_prim.object_id = prim.object_id;
    kernel_prim.a = prim.a;
    kernel_prim.b = prim.b;
    kernel_prim.spot = prim.spot;
    new_analytic.push_back(kernel_prim);
  }

  /* --- Meshes: the triangle arrays the kernel reads. The vertices and the indices go to Embree,
   * which copies them. The painterly kernel arrays keep no vertex array (T3.21, D35); Cycles'
   * triangle code reads positions from cycles_tri_verts, a copy made for it (M6b B3, decision 6).
   * --- */
  bool any_corner_normals = false;
  for (const PainterlyMesh &mesh : meshes) {
    mesh.validate();
    any_corner_normals = any_corner_normals || mesh.has_corner_normals();
  }
  new_meshes.reserve(meshes.size());
  int tri_offset = 0;
  for (const PainterlyMesh &mesh : meshes) {
    const int num_tris = mesh.num_triangles();
    for (const int material : mesh.tri_material) {
      if (material < 0 || size_t(material) >= materials.size()) {
        throw std::invalid_argument("PainterlyScene::device_update: material index out of range");
      }
    }
    KernelPainterlyMesh kernel_mesh{};
    kernel_mesh.tri_offset = tri_offset;
    kernel_mesh.num_tris = num_tris;
    kernel_mesh.has_corner_normals = mesh.has_corner_normals() ? 1 : 0;
    new_meshes.push_back(kernel_mesh);

    /* --- Cycles' triangle and attribute arrays of this mesh (M6b B3, decision 6). One vertex
     * block per mesh, in mesh order, so objects[].position_offset is the mesh's first vertex; one
     * corner block per mesh with UVs; one generated block per mesh with Generated. --- */
    const int vertex_offset = int(new_cycles_tri_verts.size());
    const int corner_offset = int(new_cycles_attributes_float2.size());
    const int generated_offset = int(new_cycles_attributes_float3.size());
    new_mesh_map_offsets.push_back(uint32_t(new_cycles_attributes_map.size()));
    new_mesh_vertex_offsets.push_back(vertex_offset);
    for (size_t v = 0; v < mesh.vertices.size(); v += size_t(PAINTERLY_POINT_FLOATS)) {
      new_cycles_tri_verts.push_back(packed_float3(
          make_float3(mesh.vertices[v], mesh.vertices[v + 1], mesh.vertices[v + 2])));
    }
    for (size_t t = 0; t < mesh.triangles.size(); t += size_t(PAINTERLY_TRIANGLE_CORNERS)) {
      new_cycles_tri_vindex.push_back(
          make_packed_uint3(mesh.triangles[t], mesh.triangles[t + 1], mesh.triangles[t + 2]));
    }
    if (mesh.has_corner_uvs()) {
      for (size_t c = 0; c < mesh.corner_uvs.size(); c += 2) {
        new_cycles_attributes_float2.push_back(
            make_float2(mesh.corner_uvs[c], mesh.corner_uvs[c + 1]));
      }
    }
    if (mesh.has_generated()) {
      for (size_t v = 0; v < mesh.generated.size(); v += size_t(PAINTERLY_POINT_FLOATS)) {
        new_cycles_attributes_float3.push_back(packed_float3(
            make_float3(mesh.generated[v], mesh.generated[v + 1], mesh.generated[v + 2])));
      }
    }
    /* Upstream's map (scene/geometry_attributes.cpp:144-275): per geometry, one pair per attribute
     * (the second slot is the subdivision copy, zero) and a terminator pair {ATTR_STD_NONE,
     * element 0} that ends the search (kernel/geom/attribute.h:42-64). A vertex element is indexed
     * by the mesh-local vertex, so its offset is the mesh's first generated coordinate in
     * attributes_float3 (the array's own size, not the vertex offset: a mesh without Generated
     * adds nothing to it). A corner element is indexed by the *global* triangle, so its offset
     * carries upstream's correction -3 * tri_offset (geometry_attributes.cpp:417-421). */
    if (mesh.has_generated()) {
      new_cycles_attributes_map.push_back(AttributeMap{uint64_t(ATTR_STD_GENERATED),
                                                       generated_offset,
                                                       uint16_t(ATTR_ELEMENT_VERTEX),
                                                       uint8_t(NODE_ATTR_FLOAT3),
                                                       0});
      new_cycles_attributes_map.push_back(AttributeMap{});
    }
    if (mesh.has_corner_uvs()) {
      new_cycles_attributes_map.push_back(AttributeMap{uint64_t(ATTR_STD_UV),
                                                       corner_offset - 3 * tri_offset,
                                                       uint16_t(ATTR_ELEMENT_CORNER),
                                                       uint8_t(NODE_ATTR_FLOAT2),
                                                       0});
      new_cycles_attributes_map.push_back(AttributeMap{});
    }
    /* The named attributes (MESHATTR), in the order the mesh gives them. Each block starts at the
     * current size of its array, and the map offset is corrected by the mesh's first element, so a
     * kernel index (a global triangle, or a mesh-local vertex) lands in the block: upstream's
     * corrections (scene/geometry_attributes.cpp:417-421). A mesh without attributes adds nothing.
     */
    const int num_verts = mesh.num_vertices();
    for (const PainterlyMeshAttribute &attribute : mesh.attributes) {
      const int element = attribute.domain == PainterlyAttributeDomain::Corner ?
                              (attribute.is_byte ? int(ATTR_ELEMENT_CORNER_BYTE) :
                                                   int(ATTR_ELEMENT_CORNER)) :
                          attribute.domain == PainterlyAttributeDomain::Face ?
                              int(ATTR_ELEMENT_FACE) :
                              int(ATTR_ELEMENT_VERTEX);
      /* The element's first index in its own array, and the offset that maps a kernel index to
       * it: a corner index is 3 * the global triangle, a face index the global triangle, and a
       * vertex index the mesh-local vertex. */
      int base = 0;
      int type = NODE_ATTR_FLOAT;
      if (attribute.is_byte) {
        base = int(new_cycles_attributes_uchar4.size());
        type = NODE_ATTR_FLOAT4;
        const size_t count = attribute.bytes.size() / 4;
        for (size_t i = 0; i < count; i++) {
          new_cycles_attributes_uchar4.push_back(make_uchar4(attribute.bytes[4 * i],
                                                             attribute.bytes[4 * i + 1],
                                                             attribute.bytes[4 * i + 2],
                                                             attribute.bytes[4 * i + 3]));
        }
      }
      else {
        switch (attribute.components) {
          case 1:
            base = int(new_cycles_attributes_float.size());
            type = NODE_ATTR_FLOAT;
            new_cycles_attributes_float.insert(new_cycles_attributes_float.end(),
                                               attribute.values.begin(),
                                               attribute.values.end());
            break;
          case 2:
            base = int(new_cycles_attributes_float2.size());
            type = NODE_ATTR_FLOAT2;
            for (size_t i = 0; i < attribute.values.size(); i += 2) {
              new_cycles_attributes_float2.push_back(
                  make_float2(attribute.values[i], attribute.values[i + 1]));
            }
            break;
          case 3:
            base = int(new_cycles_attributes_float3.size());
            type = NODE_ATTR_FLOAT3;
            for (size_t i = 0; i < attribute.values.size(); i += 3) {
              new_cycles_attributes_float3.push_back(packed_float3(make_float3(
                  attribute.values[i], attribute.values[i + 1], attribute.values[i + 2])));
            }
            break;
          default:
            base = int(new_cycles_attributes_float4.size());
            type = NODE_ATTR_FLOAT4;
            for (size_t i = 0; i < attribute.values.size(); i += 4) {
              new_cycles_attributes_float4.push_back(make_float4(attribute.values[i],
                                                                 attribute.values[i + 1],
                                                                 attribute.values[i + 2],
                                                                 attribute.values[i + 3]));
            }
            break;
        }
      }
      int offset = base;
      if (attribute.domain == PainterlyAttributeDomain::Corner) {
        offset = base - PAINTERLY_TRIANGLE_CORNERS * tri_offset;
      }
      else if (attribute.domain == PainterlyAttributeDomain::Face) {
        offset = base - tri_offset;
      }
      const AttributeMap entry{0, offset, uint16_t(element), uint8_t(type), 0};
      /* The name's id is the one the SVM's lookup uses (get_attribute_id, shader.cpp:483-497). */
      const uint64_t name_id = static_cast<PainterlyShaderManager &>(*cycles_->shader_manager)
                                   .get_attribute_id(ustring(attribute.name.c_str()));
      AttributeMap named = entry;
      named.id = name_id;
      new_cycles_attributes_map.push_back(named);
      new_cycles_attributes_map.push_back(AttributeMap{});
      /* The std pair, which the std id's kernel lookup reads (kernel/types.h AttributeStandard).
       */
      if (attribute.standard != ATTR_STD_NONE) {
        AttributeMap std_entry = entry;
        std_entry.id = uint64_t(attribute.standard);
        new_cycles_attributes_map.push_back(std_entry);
        new_cycles_attributes_map.push_back(AttributeMap{});
        /* The undisplaced twins are equal to the displaced tangents (Painterly has no true
         * displacement, and Cycles registers both ids from one array when there is none). */
        if (attribute.standard == ATTR_STD_UV_TANGENT) {
          AttributeMap twin = entry;
          twin.id = uint64_t(ATTR_STD_UV_TANGENT_UNDISPLACED);
          new_cycles_attributes_map.push_back(twin);
          new_cycles_attributes_map.push_back(AttributeMap{});
        }
        if (attribute.standard == ATTR_STD_UV_TANGENT_SIGN) {
          AttributeMap twin = entry;
          twin.id = uint64_t(ATTR_STD_UV_TANGENT_SIGN_UNDISPLACED);
          new_cycles_attributes_map.push_back(twin);
          new_cycles_attributes_map.push_back(AttributeMap{});
        }
      }
      /* A name ending .tangent or .tangent_sign is also the undisplaced name (Cycles'
       * shader_nodes.cpp:7737-7799 looks up both for a Normal Map). */
      for (const auto &[suffix, twin_name] :
           {std::pair<const char *, const char *>{".tangent", ".undisplaced_tangent"},
            std::pair<const char *, const char *>{".tangent_sign", ".undisplaced_tangent_sign"}})
      {
        const std::string name = attribute.name;
        const std::string suffix_str = suffix;
        if (name.size() > suffix_str.size() &&
            name.compare(name.size() - suffix_str.size(), suffix_str.size(), suffix_str) == 0)
        {
          AttributeMap twin = entry;
          twin.id =
              static_cast<PainterlyShaderManager &>(*cycles_->shader_manager)
                  .get_attribute_id(ustring(
                      (name.substr(0, name.size() - suffix_str.size()) + twin_name).c_str()));
          new_cycles_attributes_map.push_back(twin);
          new_cycles_attributes_map.push_back(AttributeMap{});
        }
      }
    }
    new_cycles_attributes_map.push_back(AttributeMap{});
    new_cycles_attributes_map.push_back(AttributeMap{});

    new_tri_material.insert(
        new_tri_material.end(), mesh.tri_material.begin(), mesh.tri_material.end());
    if (any_corner_normals) {
      /* One block of PAINTERLY_TRIANGLE_CORNERS * PAINTERLY_POINT_FLOATS floats per triangle of
       * every mesh, zeros for a mesh without corner normals (painterly/kernel/globals.h). */
      const size_t block = size_t(num_tris) * size_t(PAINTERLY_TRIANGLE_CORNERS) *
                           size_t(PAINTERLY_POINT_FLOATS);
      if (mesh.has_corner_normals()) {
        const size_t per_tri = size_t(PAINTERLY_TRIANGLE_CORNERS) * size_t(PAINTERLY_POINT_FLOATS);
        for (size_t t = 0; t < mesh.corner_normals.size(); t += per_tri) {
          const float *corners = &mesh.corner_normals[t];
          const size_t triangle = t / per_tri;
          /* Cycles packs a smooth triangle's normals only; a flat one keeps the geometric normal
           * (primitive.h:69-75). With the smooth flag given (tri_smooth), that flag decides, and a
           * flat triangle's corner normals are stored unchanged and unused (tri_flat). Without
           * it, a triangle whose three corner normals are bitwise equal is taken as flat, and
           * tri_flat stays 0, so the kernel interpolates as before. */
          const bool inferred_flat = std::equal(corners, corners + 3, corners + 3) &&
                                     std::equal(corners, corners + 3, corners + 6);
          const bool flagged = mesh.has_tri_smooth();
          const bool flat = flagged ? mesh.tri_smooth[triangle] == 0 : inferred_flat;
          new_tri_flat.push_back(flagged && flat ? 1 : 0);
          for (size_t c = 0; c < size_t(PAINTERLY_TRIANGLE_CORNERS); c++) {
            const float *n = corners + c * size_t(PAINTERLY_POINT_FLOATS);
            const float3 out = flat ? make_float3(n[0], n[1], n[2]) :
                                      painterly_packed_corner_normal(n);
            new_tri_corner_normals.push_back(out.x);
            new_tri_corner_normals.push_back(out.y);
            new_tri_corner_normals.push_back(out.z);
          }
        }
      }
      else {
        new_tri_corner_normals.insert(new_tri_corner_normals.end(), block, 0.0f);
        new_tri_flat.insert(new_tri_flat.end(), size_t(num_tris), uint8_t(0));
      }
    }
    tri_offset += num_tris;
  }

  /* --- Objects: the mesh index, the object id and the normal matrix. Embree's Ng goes through the
   * same painterly_normal_matrix, so Ng and the corner normals share one matrix (T3.21). --- */
  new_objects.reserve(objects.size());
  for (const PainterlyObject &object : objects) {
    if (object.mesh < 0 || size_t(object.mesh) >= meshes.size()) {
      throw std::invalid_argument("PainterlyScene::device_update: object mesh index out of range");
    }
    KernelPainterlyObject kernel_object{};
    kernel_object.mesh = object.mesh;
    kernel_object.object_id = object.object_id;

    /* Cycles' KernelObject (M6b B3, decision 6): the transforms as upstream's object_to_world
     * (scene/object.cpp:575,585); the attribute map and the first vertex of the mesh. Painterly
     * objects are instances, so object_flag stays 0: neither SD_OBJECT_TRANSFORM_APPLIED nor
     * SD_OBJECT_NEGATIVE_SCALE is set, and Cycles' instance path maps object space with itfm. */
    const float *m = object.object_to_world;
    KernelObject cycles_object{};
    cycles_object.tfm = make_transform(
        m[0], m[1], m[2], m[3], m[4], m[5], m[6], m[7], m[8], m[9], m[10], m[11]);
    cycles_object.itfm = transform_inverse(cycles_object.tfm);
    cycles_object.attribute_map_offset = new_mesh_map_offsets[size_t(object.mesh)];
    cycles_object.position_offset = new_mesh_vertex_offsets[size_t(object.mesh)];
    cycles_object.normal_offset = int(ATTR_STD_NOT_FOUND);
    cycles_object.numverts = meshes[size_t(object.mesh)].num_vertices();
    cycles_object.numprims = meshes[size_t(object.mesh)].num_triangles();
    /* Object Info's values, as Cycles' device update writes them (scene/object.cpp:577-592): the
     * colour and alpha, pass_id from the pass index, and random_number = random_id scaled by
     * 1 / 0xFFFFFFFF in float arithmetic (the float of 0xFFFFFFFF is 2^32). */
    for (int i = 0; i < 3; i++) {
      cycles_object.color[i] = object.color[i];
    }
    cycles_object.alpha = object.alpha;
    cycles_object.pass_id = float(object.pass_index);
    cycles_object.random_number = float(object.random_id) * (1.0f / (float)0xFFFFFFFF);
    new_cycles_objects.push_back(cycles_object);
    new_cycles_object_flag.push_back(0);
    if (!object.removed && meshes[size_t(object.mesh)].num_triangles() > 0) {
      /* Throws std::invalid_argument when the 3x3 part is singular, as
       * painterly_embree_scene_create does for an object whose mesh has triangles. */
      painterly_normal_matrix(object.object_to_world, kernel_object.normal_to_world);
    }
    else {
      /* A mesh without triangles cannot be hit, so the kernel never reads this matrix; it stays
       * zero, exactly as painterly_embree_scene_create skips such an object before computing its
       * own (T3.13 review finding, M3-fixups-reviews.json; Opus ruling, 2026-10-18). A removed
       * object is never hit either (V1X-VIEWPORTEDITS), so its slot stays zero too. */
      for (double &entry : kernel_object.normal_to_world) {
        entry = 0.0;
      }
    }
    new_objects.push_back(kernel_object);
  }

  /* --- Camera and integrator. --- */
  integrator.device_update(new_data.integrator);
  camera.device_update(new_data.cam, double(integrator.get_jitter()));
  camera.device_update_cycles(new_cycles_cam);

  /* --- The spiral frame F (SPEC §1). --- */
  double rotation[9];
  painterly_euler_rotation(integrator.get_spiral_rotation(), rotation);
  double frame[9];
  const int spiral_frame = integrator.get_spiral_frame();
  if (spiral_frame == SPIRAL_FRAME_SMALLPAINT) {
    /* SPEC §1: reference scenes are authored in smallpaint coordinates, so F = I. */
    for (int i = 0; i < 9; i++) {
      frame[i] = PAINTERLY_IDENTITY_3X3[i];
    }
  }
  else if (spiral_frame == SPIRAL_FRAME_WORLD) {
    for (int i = 0; i < 9; i++) {
      frame[i] = rotation[i];
    }
  }
  else if (spiral_frame == SPIRAL_FRAME_CAMERA) {
    /* F = R_cam->world * M_s->cam * R(e). R_cam->world is the 3x3 part of the camera's
     * camera_to_world (row-major 3x4: the first three entries of each row). */
    double r_cam_to_world[9];
    for (int r = 0; r < 3; r++) {
      for (int c = 0; c < 3; c++) {
        r_cam_to_world[3 * r + c] =
            camera.camera_to_world[PAINTERLY_TRANSFORM_3X4_ROW_STRIDE * r + c];
      }
    }
    double temp[9];
    /* M_s->cam's single definition is PAINTERLY_M_S_TO_CAM (camera.h). */
    painterly_matmul_3x3(r_cam_to_world, PAINTERLY_M_S_TO_CAM, temp);
    painterly_matmul_3x3(temp, rotation, frame);
  }
  else if (spiral_frame == SPIRAL_FRAME_OBJECT) {
    /* F = R_obj * R(e), with R_obj the caller's orthonormalized rotation. The core never
     * orthonormalizes it (SPEC §1). */
    if (!has_spiral_object_) {
      throw std::invalid_argument(
          "PainterlyScene::device_update: spiral_frame is object but no spiral object is set");
    }
    painterly_matmul_3x3(spiral_object_rotation_.data(), rotation, frame);
  }
  else {
    throw std::invalid_argument("PainterlyScene::device_update: unknown spiral_frame");
  }
  for (int i = 0; i < 9; i++) {
    new_data.integrator.spiral_frame[i] = frame[i];
  }

  /* --- Background and suns. --- */
  background.device_update(new_data.background, new_suns);

  /* --- Embree, only when there are triangles. --- */
  int total_tris = 0;
  for (const PainterlyMesh &mesh : meshes) {
    total_tris += mesh.num_triangles();
  }
  if (total_tris != 0) {
    std::vector<PainterlyEmbreeMeshInput> mesh_inputs;
    mesh_inputs.reserve(meshes.size());
    for (const PainterlyMesh &mesh : meshes) {
      PainterlyEmbreeMeshInput input{};
      input.vertices = mesh.vertices.empty() ? nullptr : mesh.vertices.data();
      input.num_vertices = size_t(mesh.num_vertices());
      input.triangles = mesh.triangles.empty() ? nullptr : mesh.triangles.data();
      input.num_triangles = size_t(mesh.num_triangles());
      mesh_inputs.push_back(input);
    }
    std::vector<PainterlyEmbreeObjectInput> object_inputs;
    object_inputs.reserve(objects.size());
    for (const PainterlyObject &object : objects) {
      PainterlyEmbreeObjectInput input{};
      input.mesh = object.mesh;
      input.object_to_world = object.object_to_world;
      input.removed = object.removed;
      object_inputs.push_back(input);
    }
    new_bvh.reset(painterly_embree_scene_create(
        mesh_inputs.data(), mesh_inputs.size(), object_inputs.data(), object_inputs.size()));
  }

  /* --- The world shader (M6b B5). The range check comes first, so that a hand-set field throws
   * before the commit, and the write follows it, so that the manager sees the world when it
   * compiles. --- */
  /* The world's shader id, checked here as well as in set_background_shader: `background` is a
   * public member of PainterlyScene. A value below -1 or outside the shader list would make the
   * kernel fetch past `kg->cycles->shaders` (kernel_array::fetch, shim globals.h:32-36). The
   * `>= 0` is load-bearing: size_t(-1) is SIZE_MAX, so without it the default -1 of every scene
   * that never bound a world would throw here. */
  if (background.cycles_shader < -1 ||
      (background.cycles_shader >= 0 &&
       size_t(background.cycles_shader) >= cycles_->shaders.size()))
  {
    throw std::invalid_argument(
        "PainterlyScene::device_update: background shader index out of range");
  }
  /* CORE-4: the world shader is referenced by set_background_shader, but `background` is public,
   * so an unreferenced index is refused here, as a material's is. */
  if (background.cycles_shader >= 0 &&
      cycles_->shaders[size_t(background.cycles_shader)]->reference_count() == 0)
  {
    throw std::invalid_argument("PainterlyScene::device_update: background shader " +
                                std::to_string(background.cycles_shader) +
                                " is not referenced (its reference_count() is 0)");
  }
  /* The world shader the compiler tags as the background (shader_manager.h:48, :242), derived
   * from the scene's field at every update, so that a clear() or a re-bind cannot leave a stale
   * pointer behind. A nullptr means no shader is the background, which is Cycles' state before a
   * world exists. */
  static_cast<PainterlyShaderManager &>(*cycles_->shader_manager).background_shader =
      (background.cycles_shader >= 0) ? cycles_->shaders[size_t(background.cycles_shader)] :
                                        nullptr;

  /* --- The shader manager (B2, BRIEF.md section 1, decision 4): pre, post and the lookup tables,
   * in T6.7's order, on the host scene's own scratch DeviceScene. A throw here leaves `ds`
   * untouched, which is the strong guarantee. The manager runs on every update, so a
   * constant-material scene still carries Cycles' closure budget and film members, and its three
   * Cycles arrays stay empty. --- */
  /* V1X-COLOUR-ROWS: the colour rows are the ones set_colour_rows gave, or the textbook ones
   * after clear() or before any call. They are set before device_update_pre reads rgb_to_y. */
  PainterlyShaderManager &shader_manager = static_cast<PainterlyShaderManager &>(
      *cycles_->shader_manager);
  if (colour_rows_set_) {
    shader_manager.set_xyz_transforms(colour_matrix_transform(colour_xyz_to_rgb_),
                                      colour_matrix_transform(colour_rec709_to_rgb_));
  }
  else {
    shader_manager.reset_xyz_transforms();
  }
  /* V1X-LIGHTPATHS: Filter Glossy and the Caustics toggles, the scene's Light Paths values, go
   * into the vendored KernelIntegrator with the update (the manager writes them,
   * shader_manager.h). */
  shader_manager.set_light_path(integrator.get_filter_glossy(),
                                integrator.get_caustics_reflective(),
                                integrator.get_caustics_refractive());
  Progress progress;
  shader_manager.device_update(&cycles_->dscene, cycles_.get(), progress);

  /* The image arrays of the host scene's manager (T6.8:836-838), copied here (CORE-1): the
   * manager's vectors may move on the next add_image, and its storage is freed by clear(), so the
   * device scene keeps its own copies and shares the pixel storage. They are copied after the
   * shader manager's update because a node's compile() may add an image: SkyTextureNode::compile
   * adds its sky texture (scene/shader_nodes.cpp:1003-1018; V1X-NODES batch 28). */
  const ImageManager &images = *cycles_->image_manager;
  const auto &manager_textures = images.get_image_textures();
  const auto &manager_info = images.get_image_info();
  const auto &manager_pixels = images.get_image_storage();
  std::vector<KernelImageTexture> new_image_textures(manager_textures.begin(),
                                                     manager_textures.end());
  std::vector<KernelImageInfo> new_image_info(manager_info.begin(), manager_info.end());
  std::vector<std::shared_ptr<const ImageManager::Storage>> new_image_pixels(
      manager_pixels.begin(), manager_pixels.end());
  /* The IES table of Scene.add_ies (V1X-NODES batch 29): empty with no slot, as Cycles leaves it
   * (LightManager::device_table). With slots, its last entry is the invalid table that an
   * ies_light node with no slot reads (LightManager::absent_slot), so it is built with the slots.
   */
  std::vector<float> new_ies = cycles_->light_manager->device_table();

  /* --- Commit. Nothing below throws: a vector move assignment is noexcept, set_bvh only swaps
   * pointers and bind_globals only stores pointers and sizes. --- */
  ds.materials = std::move(new_materials);
  ds.lobes = std::move(new_lobes);
  ds.analytic = std::move(new_analytic);
  ds.meshes = std::move(new_meshes);
  ds.tri_material = std::move(new_tri_material);
  ds.tri_corner_normals = std::move(new_tri_corner_normals);
  ds.tri_flat = std::move(new_tri_flat);
  ds.objects = std::move(new_objects);
  ds.suns = std::move(new_suns);
  ds.cycles_objects = std::move(new_cycles_objects);
  ds.cycles_object_flag = std::move(new_cycles_object_flag);
  ds.cycles_particles = std::move(new_cycles_particles);
  ds.cycles_tri_vindex = std::move(new_cycles_tri_vindex);
  ds.cycles_tri_verts = std::move(new_cycles_tri_verts);
  ds.cycles_attributes_map = std::move(new_cycles_attributes_map);
  ds.cycles_attributes_float2 = std::move(new_cycles_attributes_float2);
  ds.cycles_attributes_float3 = std::move(new_cycles_attributes_float3);
  ds.cycles_attributes_float = std::move(new_cycles_attributes_float);
  ds.cycles_attributes_float4 = std::move(new_cycles_attributes_float4);
  ds.cycles_attributes_uchar4 = std::move(new_cycles_attributes_uchar4);
  ds.cycles_image_textures = std::move(new_image_textures);
  ds.cycles_image_info = std::move(new_image_info);
  ds.cycles_image_pixels = std::move(new_image_pixels);
  ds.cycles_ies = std::move(new_ies);
  ds.data = new_data;
  /* The Cycles arrays, by pointer: steal_data() frees this device scene's old array and takes the
   * scratch's, so nothing here throws (util/array.h:113-125). The pointers the previous
   * bind_globals() published dangle between the statements below and are replaced immediately; the
   * device scene is never updated during a render (session.cpp:55, :166), so no reader sees the
   * gap. */
  ds.cycles_dscene_->svm_nodes.steal_data(cycles_->dscene.svm_nodes);
  ds.cycles_dscene_->shaders.steal_data(cycles_->dscene.shaders);
  ds.cycles_dscene_->lookup_table.steal_data(cycles_->dscene.lookup_table);
  ds.cycles_dscene_->data = cycles_->dscene.data;
  ds.cycles_dscene_->data.cam = new_cycles_cam;
  /* V1X-NODES batch 31: the Raycast node traces only when a BVH layout is set
   * (kernel/svm/raycast.h:40), which Cycles does when it builds the BVH (scene/geometry.cpp:1152).
   * Painterly's BVH is Embree (painterly/bvh/embree.h), and bind_kernel_globals copies this data
   * over the globals' own, so the layout is set here, on every update. */
  ds.cycles_dscene_->data.bvh.bvh_layout = BVH_LAYOUT_EMBREE;
  /* V1X-NODES batch 32: the scene's time, as Cycles' SceneAttributes::device_update writes it
   * (scene/scene_attributes.cpp:28-29). Every update writes both, so a set_time reaches the next
   * render (the device scene is rebuilt on each Session.start, session.cpp:58). */
  ds.cycles_dscene_->data.scene_time.time = float(scene_time_seconds_);
  ds.cycles_dscene_->data.scene_time.frame = float(scene_time_frame_);
  PainterlyShaderManager::bind_kernel_globals(*ds.cycles_dscene_, ds.cycles_);
  /* The image arrays are bound by bind_globals, from the copies committed above (CORE-1). */
  /* Takes ownership of the new Embree scene; releases the previous one, or none when the scene has
   * no triangles. */
  ds.set_bvh(new_bvh.release());
  ds.bind_globals();
}

CCL_NAMESPACE_END
