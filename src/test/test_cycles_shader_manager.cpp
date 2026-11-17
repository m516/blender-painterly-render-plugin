/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* M6b B2, BRIEF.md section 2 "B2": PainterlyScene owns Cycles' host scene and runs painterly's
 * shader manager on it in device_update. The cases cover the node material's shader id and jump
 * entry (card T6.5), the lookup tables it uploads (card T6.7), the one entry point (TQ.4 F5), the
 * film and closure members of KernelData (TQ.4 F4), and the strong guarantee of device_update.
 *
 * The helpers are copies of cycles_svm closures' (test_cycles_svm_closures.cpp:47-96), as the card
 * allows: TQ.4 F7 gives their de-duplication to M6a-FIX-TQ4c.
 *
 * Every expected value is exact, as in test_cycles_svm_closures.cpp: the authored colours are
 * dyadic, and the table offsets are LookupTables::add_table's (fragments/scene/tables_cpp/member/
 * LookupTables.add_table.inc:9,15-32). */

#include "cycles_svm_test_support.h"

#include "cycles/shader_node_registry.h"
#include "painterly/kernel/svm/collect.h"
#include "painterly/scene/device_scene.h"
#include "painterly/scene/scene.h"
#include "painterly/scene/svm/shader_manager.h"

#include "graph/node_type.h"
#include "scene/scene.h"
#include "scene/shader.h"
#include "scene/shader_graph.h"
#include "scene/shader_nodes.h"

#include "util/array.h"
#include "util/progress.h"

#include <algorithm>
#include <bit>
#include <cstdint>
#include <cstring>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#include <doctest/doctest.h>

CCL_NAMESPACE_BEGIN

namespace {

/* A Scene whose shader_manager is a PainterlyShaderManager (card T6.5). */
unique_ptr<Scene> make_scene()
{
  unique_ptr<Scene> scene = make_unique<Scene>();
  scene->shader_manager = make_unique<PainterlyShaderManager>();
  return scene;
}

PainterlyShaderManager &shader_manager(Scene &scene)
{
  return static_cast<PainterlyShaderManager &>(*scene.shader_manager);
}

/* Creates a node from its Cycles type name (card T6.4, "Socket naming"). The node types are
 * registered once, before the first NodeType::find of this file. */
ShaderNode *create_node_by_name(ShaderGraph &graph, const char *type_name)
{
  static const bool node_types_registered = (painterly_cycles_shader_node_types(), true);
  (void)node_types_registered;
  const NodeType *type = NodeType::find(ustring(type_name));
  REQUIRE(type != nullptr);
  return graph.create_node(type);
}

/* Adds a referenced shader with `graph` to the scene, as test_cycles_svm_closures.cpp's
 * add_surface does. */
Shader *add_shader_graph(Scene &scene, unique_ptr<ShaderGraph> &&graph)
{
  unique_ptr<Shader> shader = make_unique<Shader>();
  shader->set_graph(std::move(graph));
  shader->reference();
  scene.shaders.push_back(std::move(shader));
  return scene.shaders[scene.shaders.size() - 1];
}

/* A graph whose Surface is a diffuse BSDF of colour `color`. */
unique_ptr<ShaderGraph> diffuse_graph(const float3 color)
{
  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  ShaderNode *diffuse = create_node_by_name(*graph, "diffuse_bsdf");
  diffuse->input("Color")->set(color);
  graph->connect(diffuse->output("BSDF"), graph->output()->input("Surface"));
  return graph;
}

/* The collector's lobes for shader `cycles_shader` of a device scene, evaluated as
 * surface_shader_eval() does (kernel/integrator/surface_shader.h:1248-1297) at a head-on hit, with
 * the shader's flags. */
PainterlySvmMaterial evaluate_material(const DeviceScene &dscene,
                                       const KernelGlobalsCPU &globals,
                                       const int cycles_shader)
{
  ShaderData sd = painterly_svm_test_shader_data(globals, cycles_shader);
  sd.flag = dscene.shaders[cycles_shader].flags;
  sd.N = make_float3(0.0f, 0.0f, 1.0f);
  sd.Ng = sd.N;
  sd.wi = sd.N;
  sd.type = PRIMITIVE_TRIANGLE;
  const KernelGlobals kg = &globals;
  svm_eval_nodes<painterly_svm_surface_feature_mask, SHADER_TYPE_SURFACE>(
      kg, nullptr, &sd, nullptr, PathRayVisibility(0), uint32_t(0));
  PainterlySvmMaterial material;
  painterly_svm_collect(&sd, &material);
  return material;
}

/* The identity 3x4 object transform, row-major, as Blender exports it (painterly/scene/scene.h).
 */
const float IDENTITY_3X4[12] = {
    1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f};

/* One triangle with the material `material`, as test_scene.cpp's add_triangle_mesh. */
int add_triangle(PainterlyScene &scene, const int material)
{
  const std::vector<float> vertices = {0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f};
  const std::vector<uint32_t> triangles = {0, 1, 2};
  return scene.add_mesh(vertices, triangles, {material}, {}, {}, {});
}

KernelPainterlyLobe diffuse_lobe()
{
  KernelPainterlyLobe lobe{};
  lobe.kind = LOBE_DIFFUSE;
  lobe.weight = make_double3(1.0);
  return lobe;
}

/* Bit-for-bit equality of one scalar or float4, a type with no padding: its bytes are its value.
 * A double compares through its own bytes, so 0.0 and -0.0 differ and a NaN equals the same NaN.
 */
template<typename T> bool same_bits(const T &a, const T &b)
{
  return std::memcmp(&a, &b, sizeof(T)) == 0;
}

template<typename T, size_t N> bool same_bits(const T (&a)[N], const T (&b)[N])
{
  return std::memcmp(a, b, sizeof(a)) == 0;
}

/* The bytes of a kernel array, compared as memcmp. Use it only for element types with no padding
 * (sizeof equals the sum of the member sizes), where equal bytes mean equal values: int, uint,
 * float, float2, packed_uint3, packed_float3, KernelPainterlySun, KernelPainterlyObject,
 * KernelPainterlyMesh and AttributeMap (whose `pad` is a named member, zeroed by every
 * AttributeMap that device_scene.cpp builds). A padded element type gets same_elements with a
 * field-wise comparator below instead. */
template<typename T> bool same_bytes(const std::vector<T> &a, const std::vector<T> &b)
{
  return a.size() == b.size() &&
         (a.empty() || std::memcmp(a.data(), b.data(), a.size() * sizeof(T)) == 0);
}

/* Element-wise equality by `same`, for padded element types. Each comparator reads the members
 * one by one, so the padding bytes are never read. */
template<typename T>
bool same_elements(const std::vector<T> &a,
                   const std::vector<T> &b,
                   bool (*same)(const T &, const T &))
{
  if (a.size() != b.size()) {
    return false;
  }
  for (size_t i = 0; i < a.size(); i++) {
    if (!same(a[i], b[i])) {
      return false;
    }
  }
  return true;
}

/* KernelPainterlySpotProfile (painterly/kernel/types.h) has 4 bytes of padding after `enabled`,
 * since its double3 starts at offset 8. KernelPainterlyAnalytic holds it, so the analytic array
 * compares field by field. */
bool same_double3(const double3 &a, const double3 &b)
{
  return same_bits(a.x, b.x) && same_bits(a.y, b.y) && same_bits(a.z, b.z);
}

bool same_spot(const KernelPainterlySpotProfile &a, const KernelPainterlySpotProfile &b)
{
  return a.enabled == b.enabled && same_double3(a.direction, b.direction) &&
         same_bits(a.cos_half_angle, b.cos_half_angle) && same_bits(a.blend, b.blend);
}

bool same_analytic(const KernelPainterlyAnalytic &a, const KernelPainterlyAnalytic &b)
{
  return a.type == b.type && a.intersection == b.intersection && a.material == b.material &&
         a.object_id == b.object_id && same_double3(a.a, b.a) && same_bits(a.b, b.b) &&
         same_spot(a.spot, b.spot);
}

/* KernelPainterlyLobe: 4 bytes of padding after `kind`. */
bool same_lobe(const KernelPainterlyLobe &a, const KernelPainterlyLobe &b)
{
  return a.kind == b.kind && same_double3(a.weight, b.weight) && same_bits(a.ior, b.ior);
}

/* KernelPainterlyMaterial: 4 bytes of padding after `cycles_shader` at the end. */
bool same_material(const KernelPainterlyMaterial &a, const KernelPainterlyMaterial &b)
{
  return a.lobe_offset == b.lobe_offset && a.num_lobes == b.num_lobes &&
         same_double3(a.emission, b.emission) && a.cycles_shader == b.cycles_shader;
}

/* KernelObject (kernel/types.h:1412) has 20 bytes of padding (sizeof 256, members 236): 4 bytes
 * before `light_set_membership`, 4 before `shadow_set_membership`, and 12 at the end. Every one of
 * its 31 members is compared here, in declaration order. */
bool same_kernel_object(const KernelObject &a, const KernelObject &b)
{
  return same_bits(a.tfm.x, b.tfm.x) && same_bits(a.tfm.y, b.tfm.y) &&
         same_bits(a.tfm.z, b.tfm.z) && same_bits(a.itfm.x, b.itfm.x) &&
         same_bits(a.itfm.y, b.itfm.y) && same_bits(a.itfm.z, b.itfm.z) &&
         same_bits(a.volume_density, b.volume_density) && same_bits(a.pass_id, b.pass_id) &&
         same_bits(a.random_number, b.random_number) && same_bits(a.color, b.color) &&
         same_bits(a.alpha, b.alpha) && a.particle_index == b.particle_index &&
         same_bits(a.dupli_generated, b.dupli_generated) && same_bits(a.dupli_uv, b.dupli_uv) &&
         a.num_geom_steps == b.num_geom_steps && a.num_tfm_steps == b.num_tfm_steps &&
         a.numverts == b.numverts && a.numprims == b.numprims &&
         a.attribute_map_offset == b.attribute_map_offset && a.motion_offset == b.motion_offset &&
         a.position_offset == b.position_offset && a.normal_offset == b.normal_offset &&
         same_bits(a.cryptomatte_object, b.cryptomatte_object) &&
         same_bits(a.cryptomatte_asset, b.cryptomatte_asset) &&
         same_bits(a.shadow_terminator_shading_offset, b.shadow_terminator_shading_offset) &&
         same_bits(a.shadow_terminator_geometry_offset, b.shadow_terminator_geometry_offset) &&
         same_bits(a.ao_distance, b.ao_distance) && a.lightgroup == b.lightgroup &&
         a.visibility == b.visibility && a.primitive_type == b.primitive_type &&
         same_bits(a.velocity_scale, b.velocity_scale) &&
         a.light_set_membership == b.light_set_membership &&
         a.receiver_light_set == b.receiver_light_set &&
         a.shadow_set_membership == b.shadow_set_membership &&
         a.blocker_shadow_set == b.blocker_shadow_set;
}

}  // namespace

TEST_CASE("cycles shader manager: a node material gets its shader id and its jump entry")
{
  PainterlyScene scene;
  const float3 color = make_float3(0.5f, 0.25f, 0.125f);
  const int shader = scene.add_shader(diffuse_graph(color));
  const int material = scene.add_node_material(shader);
  CHECK(shader == 0);
  CHECK(material == 0);

  PainterlyDeviceScene ds;
  scene.device_update(ds);

  /* The Cycles shader id is the shader's index (sd->shader); a node material's index is its own.
   */
  REQUIRE(ds.materials.size() == 1u);
  CHECK(ds.materials[0].cycles_shader == 0);
  CHECK(ds.materials[0].num_lobes == 0);

  /* The jump table holds one entry per shader, and the SVM starts at word id * jump_node_size
   * (shader_manager.h:181, :202). SVMNodeShaderJump is three ints (kernel/svm/node_types.h:24-31),
   * so the entry is 1 + 3 words. */
  const DeviceScene &cycles = ds.cycles_device_scene();
  const int jump_node_size = 1 + int(sizeof(SVMNodeShaderJump) / sizeof(int));
  CHECK(jump_node_size == 4);
  REQUIRE(cycles.svm_nodes.size() > size_t(jump_node_size));
  const int *svm_nodes = cycles.svm_nodes.data();
  CHECK(svm_nodes[ds.materials[0].cycles_shader * jump_node_size] == NODE_SHADER_JUMP);

  /* The lobe the collector reads at that shader id is the authored colour, exactly. */
  const PainterlySvmMaterial evaluated = evaluate_material(
      cycles, ds.cycles_globals(), ds.materials[0].cycles_shader);
  REQUIRE(evaluated.num_lobes == 1);
  CHECK(evaluated.lobes[0].kind == LOBE_DIFFUSE);
  CHECK(evaluated.lobes[0].weight.x == double(color.x));
  CHECK(evaluated.lobes[0].weight.y == double(color.y));
  CHECK(evaluated.lobes[0].weight.z == double(color.z));
}

TEST_CASE("cycles shader manager: the lookup tables are uploaded where KernelTables points")
{
  PainterlyScene scene;
  scene.add_node_material(scene.add_shader(diffuse_graph(make_float3(1.0f))));

  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const DeviceScene &cycles = ds.cycles_device_scene();

  /* The ten tables of ShaderManager::device_update_lookup_tables, in its order, each placed by
   * LookupTables::add_table at the next free multiple of TABLE_CHUNK_SIZE = 256 (add_table.inc:9,
   * 15-32). Sizes: 1024, 32, 4096, 256, 4096, 256, 3072, 4096, 4096 and 6 * 512 = 3072 floats.
   * Derived by .cache/b2-derive.py (step 1 of the card). */
  const KernelTables &tables = cycles.data.tables;
  CHECK(tables.ggx_E == 0);
  CHECK(tables.ggx_Eavg == 1024);
  CHECK(tables.ggx_glass_E == 1280);
  CHECK(tables.ggx_glass_Eavg == 5376);
  CHECK(tables.ggx_glass_inv_E == 5632);
  CHECK(tables.ggx_glass_inv_Eavg == 9728);
  CHECK(tables.sheen_ltc == 9984);
  CHECK(tables.ggx_gen_schlick_ior_s == 13056);
  CHECK(tables.ggx_gen_schlick_s == 17152);
  CHECK(tables.thin_film_table == 21248);
  CHECK(cycles.lookup_table.size() == 24320);

  /* KernelGlobalsCPU points at the same array, with the same width. */
  const KernelGlobalsCPU &globals = ds.cycles_globals();
  CHECK(globals.lookup_table.data == cycles.lookup_table.data());
  CHECK(globals.lookup_table.width == 24320);
  CHECK(globals.data.tables.thin_film_table == 21248);
}

TEST_CASE("cycles shader manager: two node materials share one jump table")
{
  /* The second entry's program starts after the first program's words. The first program's size is
   * the svm_nodes size of a scene with only that shader, referenced as in the two-shader scene
   * (Cycles compiles only a referenced shader): a jump entry, then its program
   * (shader_manager.h:191-212), which is shader_svm_nodes[0].size(). */
  const float3 first_color = make_float3(0.5f, 0.25f, 0.125f);
  const float3 second_color = make_float3(0.25f, 0.5f, 0.75f);
  int first_size = 0;
  {
    PainterlyScene alone;
    alone.add_node_material(alone.add_shader(diffuse_graph(first_color)));
    PainterlyDeviceScene ds;
    alone.device_update(ds);
    first_size = int(ds.cycles_device_scene().svm_nodes.size());
  }

  PainterlyScene scene;
  const int first = scene.add_shader(diffuse_graph(first_color));
  const int second = scene.add_shader(diffuse_graph(second_color));
  const int first_material = scene.add_node_material(first);
  const int second_material = scene.add_node_material(second);
  CHECK(first_material == 0);
  CHECK(second_material == 1);

  PainterlyDeviceScene ds;
  scene.device_update(ds);
  CHECK(ds.materials[0].cycles_shader == 0);
  CHECK(ds.materials[1].cycles_shader == 1);

  const DeviceScene &cycles = ds.cycles_device_scene();
  const int jump_node_size = 4;
  const int *svm_nodes = cycles.svm_nodes.data();
  CHECK(svm_nodes[0] == NODE_SHADER_JUMP);
  CHECK(svm_nodes[jump_node_size] == NODE_SHADER_JUMP);

  /* Both entries sit in the table's first two slots, then the first program. The second entry's
   * surface offset is 2 * jump_node_size + (first_size - jump_node_size): the first program's
   * words follow the table, and a diffuse surface starts at its own jump entry's end. */
  const SVMNodeShaderJump *second_jump = reinterpret_cast<const SVMNodeShaderJump *>(
      &svm_nodes[jump_node_size + 1]);
  CHECK(second_jump->offset_surface == 2 * jump_node_size + first_size - jump_node_size);

  /* Each shader evaluates its own colour through its own entry. */
  const KernelGlobalsCPU &globals = ds.cycles_globals();
  const PainterlySvmMaterial first_lobe = evaluate_material(cycles, globals, 0);
  const PainterlySvmMaterial second_lobe = evaluate_material(cycles, globals, 1);
  REQUIRE(first_lobe.num_lobes == 1);
  REQUIRE(second_lobe.num_lobes == 1);
  CHECK(first_lobe.lobes[0].weight.x == double(first_color.x));
  CHECK(second_lobe.lobes[0].weight.x == double(second_color.x));
  CHECK(second_lobe.lobes[0].weight.y == double(second_color.y));
  CHECK(second_lobe.lobes[0].weight.z == double(second_color.z));
}

TEST_CASE(
    "cycles shader manager: a throwing device update leaves the previous device scene bit for bit "
    "unchanged")
{
  /* The strong guarantee of device_scene.cpp:94-97, with the shader manager as the step that
   * throws. The first update compiles the node material, so ds holds the manager's arrays. The
   * second update adds a shader without a graph: the manager's entry point throws
   * std::runtime_error (TQ.4 F5) after every painterly check and before the commit, so ds must
   * still be the one the first update wrote. */
  PainterlyScene scene;
  const int shader = scene.add_shader(diffuse_graph(make_float3(0.5f, 0.25f, 0.125f)));
  const int node_material = scene.add_node_material(shader);
  const int constant_material = scene.add_material({diffuse_lobe()}, make_double3(0.0));
  scene.add_plane(make_double3(0.0, 0.0, 1.0), 1.0, constant_material, -1);
  const int mesh = add_triangle(scene, node_material);
  scene.add_object(mesh, IDENTITY_3X4, -1);

  PainterlyDeviceScene ds;
  scene.device_update(ds);
  CHECK(ds.cycles_device_scene().svm_nodes.size() > 0u);

  /* The state every throwing path must leave untouched: every painterly array, the kernel data,
   * the three Cycles arrays with their data pointers, and the Cycles KernelData (card acceptance
   * 2, case 4). */
  const std::vector<KernelPainterlyAnalytic> analytic = ds.analytic;
  const std::vector<KernelPainterlyMaterial> materials = ds.materials;
  const std::vector<KernelPainterlyLobe> lobes = ds.lobes;
  const std::vector<KernelPainterlySun> suns = ds.suns;
  const std::vector<KernelPainterlyObject> objects = ds.objects;
  const std::vector<KernelPainterlyMesh> meshes = ds.meshes;
  const std::vector<int> tri_material = ds.tri_material;
  const std::vector<float> tri_corner_normals = ds.tri_corner_normals;
  const std::vector<KernelObject> cycles_objects = ds.cycles_objects;
  const std::vector<uint> cycles_object_flag = ds.cycles_object_flag;
  const std::vector<packed_uint3> cycles_tri_vindex = ds.cycles_tri_vindex;
  const std::vector<packed_float3> cycles_tri_verts = ds.cycles_tri_verts;
  const std::vector<AttributeMap> cycles_attributes_map = ds.cycles_attributes_map;
  const std::vector<float2> cycles_attributes_float2 = ds.cycles_attributes_float2;
  const std::vector<packed_float3> cycles_attributes_float3 = ds.cycles_attributes_float3;
  const KernelPainterlyData data = ds.data;
  const DeviceScene &cycles_before = ds.cycles_device_scene();
  const std::vector<int> svm_nodes(cycles_before.svm_nodes.data(),
                                   cycles_before.svm_nodes.data() +
                                       cycles_before.svm_nodes.size());
  const std::vector<KernelShader> shaders(
      cycles_before.shaders.data(), cycles_before.shaders.data() + cycles_before.shaders.size());
  const std::vector<float> lookup_table(cycles_before.lookup_table.data(),
                                        cycles_before.lookup_table.data() +
                                            cycles_before.lookup_table.size());
  const KernelData cycles_data = cycles_before.data;
  const uint *svm_nodes_pointer = ds.cycles_globals().svm_nodes.data;
  const KernelShader *shaders_pointer = cycles_before.shaders.data();
  const float *lookup_table_pointer = cycles_before.lookup_table.data();

  /* Shader 1 has no graph, so the manager's entry point throws before pre runs. Every material
   * still names shader 0, which is valid. */
  scene.add_shader(nullptr);
  CHECK_THROWS_WITH_AS(scene.device_update(ds),
                       "PainterlyShaderManager: shader 1 has no graph",
                       std::runtime_error);

  /* Padded element types (analytic, materials, lobes, cycles_objects) compare field by field;
   * the rest are padding-free and compare as bytes. */
  CHECK(same_elements(ds.analytic, analytic, same_analytic));
  CHECK(same_elements(ds.materials, materials, same_material));
  CHECK(same_elements(ds.lobes, lobes, same_lobe));
  CHECK(same_bytes(ds.suns, suns));
  CHECK(same_bytes(ds.objects, objects));
  CHECK(same_bytes(ds.meshes, meshes));
  CHECK(same_bytes(ds.tri_material, tri_material));
  CHECK(same_bytes(ds.tri_corner_normals, tri_corner_normals));
  CHECK(same_elements(ds.cycles_objects, cycles_objects, same_kernel_object));
  CHECK(same_bytes(ds.cycles_object_flag, cycles_object_flag));
  CHECK(same_bytes(ds.cycles_tri_vindex, cycles_tri_vindex));
  CHECK(same_bytes(ds.cycles_tri_verts, cycles_tri_verts));
  CHECK(same_bytes(ds.cycles_attributes_map, cycles_attributes_map));
  CHECK(same_bytes(ds.cycles_attributes_float2, cycles_attributes_float2));
  CHECK(same_bytes(ds.cycles_attributes_float3, cycles_attributes_float3));
  CHECK(std::memcmp(&ds.data, &data, sizeof(data)) == 0);

  const DeviceScene &cycles = ds.cycles_device_scene();
  CHECK(cycles.svm_nodes.size() == svm_nodes.size());
  CHECK(std::memcmp(cycles.svm_nodes.data(), svm_nodes.data(), svm_nodes.size() * sizeof(int)) ==
        0);
  CHECK(cycles.shaders.size() == shaders.size());
  CHECK(std::memcmp(
            cycles.shaders.data(), shaders.data(), shaders.size() * sizeof(KernelShader)) == 0);
  CHECK(cycles.lookup_table.size() == lookup_table.size());
  CHECK(std::memcmp(cycles.lookup_table.data(),
                    lookup_table.data(),
                    lookup_table.size() * sizeof(float)) == 0);
  CHECK(std::memcmp(&cycles.data, &cycles_data, sizeof(cycles_data)) == 0);
  /* The pointers still point into the device scene's own arrays. */
  CHECK(ds.cycles_globals().svm_nodes.data == svm_nodes_pointer);
  CHECK(cycles.shaders.data() == shaders_pointer);
  CHECK(cycles.lookup_table.data() == lookup_table_pointer);
  CHECK(ds.cycles_globals().svm_nodes.data ==
        reinterpret_cast<const uint *>(cycles.svm_nodes.data()));
}

TEST_CASE("cycles shader manager: a scene of constant materials compiles no shader")
{
  PainterlyScene scene;
  const int material = scene.add_material({diffuse_lobe()}, make_double3(0.0));
  scene.add_plane(make_double3(0.0, 0.0, 1.0), 1.0, material, -1);
  /* A triangle object and a sun, so that the mesh, object and sun arrays are not empty: an empty
   * array compares equal after any update, so the byte comparison below needs content in each
   * array. Neither adds a shader. */
  const int mesh = add_triangle(scene, material);
  scene.add_object(mesh, IDENTITY_3X4, -1);
  scene.add_sun(make_double3(0.0, 0.0, 1.0), 1.0, make_double3(1.0, 2.0, 4.0));

  PainterlyDeviceScene ds;
  scene.device_update(ds);

  /* Every material keeps cycles_shader == -1 (BRIEF.md:30-34). */
  REQUIRE(ds.materials.size() == 1u);
  CHECK(ds.materials[0].cycles_shader == -1);

  /* No shader: the three Cycles arrays are empty, with null pointers (B1's test, cycles_globals).
   */
  const DeviceScene &cycles = ds.cycles_device_scene();
  CHECK(cycles.svm_nodes.size() == 0u);
  CHECK(cycles.shaders.size() == 0u);
  CHECK(cycles.lookup_table.size() == 0u);
  CHECK(ds.cycles_globals().svm_nodes.width == 0);
  CHECK(ds.cycles_globals().svm_nodes.data == nullptr);
  CHECK(ds.cycles_globals().shaders.width == 0);
  CHECK(ds.cycles_globals().shaders.data == nullptr);
  CHECK(ds.cycles_globals().lookup_table.width == 0);
  CHECK(ds.cycles_globals().lookup_table.data == nullptr);

  /* A second update leaves every painterly array byte-identical (card step 13, as case 4 does). */
  const std::vector<KernelPainterlyAnalytic> analytic = ds.analytic;
  const std::vector<KernelPainterlyMaterial> materials = ds.materials;
  const std::vector<KernelPainterlyLobe> lobes = ds.lobes;
  const std::vector<KernelPainterlySun> suns = ds.suns;
  const std::vector<KernelPainterlyObject> objects = ds.objects;
  const std::vector<KernelPainterlyMesh> meshes = ds.meshes;
  const std::vector<int> tri_material = ds.tri_material;
  const std::vector<float> tri_corner_normals = ds.tri_corner_normals;
  const std::vector<KernelObject> cycles_objects = ds.cycles_objects;
  const std::vector<uint> cycles_object_flag = ds.cycles_object_flag;
  const std::vector<packed_uint3> cycles_tri_vindex = ds.cycles_tri_vindex;
  const std::vector<packed_float3> cycles_tri_verts = ds.cycles_tri_verts;
  const std::vector<AttributeMap> cycles_attributes_map = ds.cycles_attributes_map;
  const std::vector<float2> cycles_attributes_float2 = ds.cycles_attributes_float2;
  const std::vector<packed_float3> cycles_attributes_float3 = ds.cycles_attributes_float3;
  const KernelPainterlyData data = ds.data;
  scene.device_update(ds);
  /* The second update rebuilds every array, so each padded element is a fresh object whose
   * padding is not guaranteed equal to the first one's: they compare field by field. */
  CHECK(same_elements(ds.analytic, analytic, same_analytic));
  CHECK(same_elements(ds.materials, materials, same_material));
  CHECK(same_elements(ds.lobes, lobes, same_lobe));
  CHECK(same_bytes(ds.suns, suns));
  CHECK(same_bytes(ds.objects, objects));
  CHECK(same_bytes(ds.meshes, meshes));
  CHECK(same_bytes(ds.tri_material, tri_material));
  CHECK(same_bytes(ds.tri_corner_normals, tri_corner_normals));
  CHECK(same_elements(ds.cycles_objects, cycles_objects, same_kernel_object));
  CHECK(same_bytes(ds.cycles_object_flag, cycles_object_flag));
  CHECK(same_bytes(ds.cycles_tri_vindex, cycles_tri_vindex));
  CHECK(same_bytes(ds.cycles_tri_verts, cycles_tri_verts));
  CHECK(same_bytes(ds.cycles_attributes_map, cycles_attributes_map));
  CHECK(same_bytes(ds.cycles_attributes_float2, cycles_attributes_float2));
  CHECK(same_bytes(ds.cycles_attributes_float3, cycles_attributes_float3));
  CHECK(std::memcmp(&ds.data, &data, sizeof(data)) == 0);
  CHECK(ds.cycles_device_scene().svm_nodes.size() == 0u);
  CHECK(ds.cycles_device_scene().lookup_table.size() == 0u);
}

TEST_CASE("cycles shader manager: a null graph or a wrong shader id is an error, not an assert")
{
  /* A null graph: the scene keeps the shader, and the entry point reports it. */
  PainterlyScene scene;
  scene.add_shader(nullptr);
  PainterlyDeviceScene ds;
  CHECK_THROWS_WITH_AS(scene.device_update(ds),
                       "PainterlyShaderManager: shader 0 has no graph",
                       std::runtime_error);

  /* The material's shader index must name a shader of the scene: add_node_material's range check
   * (painterly/scene/scene.cpp) throws for an index past the last shader and for a negative one.
   */
  CHECK_THROWS_AS(scene.add_node_material(1), std::invalid_argument);
  CHECK_THROWS_AS(scene.add_node_material(-1), std::invalid_argument);

  /* device_update's own check (device_scene.cpp:169) catches the same index when it reaches the
   * scene without add_node_material, as an edit of the public `materials` list does. */
  PainterlyScene edited;
  edited.add_shader(diffuse_graph(make_float3(1.0f)));
  PainterlyMaterial stray;
  stray.shader = 1;
  edited.materials.push_back(stray);
  PainterlyDeviceScene edited_ds;
  CHECK_THROWS_AS(edited.device_update(edited_ds), std::invalid_argument);

  /* A wrong id: a shader the manager has not numbered (its id is ~0u) reaches device_update_post,
   * which throws before it can index the jump table (TQ.4 F5). */
  struct ExposedManager : PainterlyShaderManager {
    using PainterlyShaderManager::device_update_post;
  };
  unique_ptr<Scene> cycles = make_scene();
  cycles->shader_manager = make_unique<ExposedManager>();
  unique_ptr<ShaderGraph> graph = diffuse_graph(make_float3(1.0f));
  add_shader_graph(*cycles, std::move(graph));
  Progress progress;
  ExposedManager &manager = static_cast<ExposedManager &>(*cycles->shader_manager);
  CHECK_THROWS_AS(manager.device_update_post(nullptr, &cycles->dscene, cycles.get(), progress),
                  std::runtime_error);
}

TEST_CASE(
    "cycles shader manager: the one entry point runs pre, post and the table upload in order")
{
  unique_ptr<Scene> scene = make_scene();
  unique_ptr<ShaderGraph> graph = diffuse_graph(make_float3(0.5f, 0.25f, 0.125f));
  add_shader_graph(*scene, std::move(graph));
  Progress progress;
  shader_manager(*scene).device_update(&scene->dscene, scene.get(), progress);

  /* Pre numbered the shader: its id is its index. */
  CHECK(scene->shaders[0]->id == 0);
  /* Post compiled the program and wrote the jump table. */
  CHECK(scene->dscene.svm_nodes.size() > 0u);
  CHECK(scene->dscene.svm_nodes.data()[0] == NODE_SHADER_JUMP);
  /* KernelShader::flags: the default volume sampling and bump-map correction
   * (test_cycles_svm_compiler.cpp:195, default_shader_flags). */
  REQUIRE(scene->dscene.shaders.size() == 1u);
  CHECK(scene->dscene.shaders[0].flags == (SD_VOLUME_MIS | SD_USE_BUMP_MAP_CORRECTION));
  /* The tables were uploaded after them: the first table is at 0, and the array has 24320 floats.
   */
  CHECK(scene->dscene.data.tables.ggx_E == 0);
  CHECK(scene->dscene.lookup_table.size() == 24320u);
}

TEST_CASE("cycles shader manager: KernelData carries the film and closure members the SVM reads")
{
  /* A scene whose only material is constant: the early-return path of device_update_common, which
   * the KernelData writes precede (TQ.4 F4). */
  PainterlyScene scene;
  const int material = scene.add_material({diffuse_lobe()}, make_double3(0.0));
  scene.add_plane(make_double3(0.0, 0.0, 1.0), 1.0, material, -1);
  PainterlyDeviceScene ds;
  scene.device_update(ds);

  /* The Rec.709 working space: is_rec709 and the identity rec709_to_* rows (lin_rec709_scene,
   * scene/shader.cpp:1001-1007). */
  const KernelFilm &film = ds.cycles_device_scene().data.film;
  CHECK(film.is_rec709 == 1);
  CHECK(film.rec709_to_r.x == 1.0f);
  CHECK(film.rec709_to_r.y == 0.0f);
  CHECK(film.rec709_to_r.z == 0.0f);
  CHECK(film.rec709_to_g.x == 0.0f);
  CHECK(film.rec709_to_g.y == 1.0f);
  CHECK(film.rec709_to_g.z == 0.0f);
  CHECK(film.rec709_to_b.x == 0.0f);
  CHECK(film.rec709_to_b.y == 0.0f);
  CHECK(film.rec709_to_b.z == 1.0f);

  /* xyz_to_r is the first row of the matrix that the shim's constructor builds (shader.cpp:60-71):
   * the sRGB XYZ-to-linear matrix, written out here so that the test shares no code with the
   * constructor. */
  CHECK(film.xyz_to_r.x == 3.2404542f);
  CHECK(film.xyz_to_r.y == -1.5371385f);
  CHECK(film.xyz_to_r.z == -0.4985314f);

  /* The closure budget that the SVM reads (collect.h:17-18, MAX_CLOSURE from kernel/types.h). */
  CHECK(ds.cycles_device_scene().data.max_closures == MAX_CLOSURE);
  CHECK(ds.cycles_globals().data.max_closures == MAX_CLOSURE);
}

namespace {

/* V1X-COLOUR-ROWS: a float from its IEEE 754 bit pattern. */
float colour_bits(const uint32_t bits)
{
  return std::bit_cast<float>(bits);
}

/* The add-on's rows under Linear Rec.2020 (tests/blender/test_sync_colour.py,
 * EXPECTED_XYZ_TO_RGB and EXPECTED_REC709_TO_RGB), which reproduce Blender 5.2.2's Cycles float32
 * rows bit for bit. Neither matrix is symmetric, so a transposed copy changes the film. */
constexpr uint32_t REC2020_XYZ_TO_RGB_BITS[9] = {0x3fdbbb3e,
                                                 0xbeb61a9c,
                                                 0xbe81b94e,
                                                 0xbf2aabd4,
                                                 0x3fcee8d8,
                                                 0x3c812c1c,
                                                 0x3c90812a,
                                                 0xbd2f2fd3,
                                                 0x3f712da5};
constexpr uint32_t REC2020_REC709_TO_RGB_BITS[9] = {0x3f20a414,
                                                    0x3ea896b3,
                                                    0x3d315d88,
                                                    0x3d8d8895,
                                                    0x3f6b6595,
                                                    0x3c3a1bbb,
                                                    0x3c864cdc,
                                                    0x3db43f5a,
                                                    0x3f65379d};
/* Blender 5.2.2's Cycles rgb_to_y under Linear Rec.2020: the Y row of its own float32 inverse of
 * the rows above (transform_inverse_cpu_avx2, which multiplies by 1/det), 0.26270029,
 * 0.67799842, 0.05930224. The shim divides by det instead; for these rows the Y row is the same
 * float32 values. */
constexpr uint32_t REC2020_RGB_TO_Y_BITS[3] = {0x3e8680a7, 0x3f2d914e, 0x3d72e6e9};

void colour_matrix(const uint32_t bits[9], float out[9])
{
  for (int i = 0; i < 9; i++) {
    out[i] = colour_bits(bits[i]);
  }
}

/* A row-major 3x3 as a Cycles Transform (rows x, y, z; zero translation). */
Transform colour_transform(const float m[9])
{
  return make_transform(m[0], m[1], m[2], 0.0f, m[3], m[4], m[5], 0.0f, m[6], m[7], m[8], 0.0f);
}

/* util/colorspace.cpp:687-703, get_xyz_to_rec709(): the rows of a scene without set_colour_rows
 * (the shim's reset_xyz_transforms). */
Transform textbook_xyz_to_rec709()
{
  return make_transform(3.2404542f,
                        -1.5371385f,
                        -0.4985314f,
                        0.0f,
                        -0.9692660f,
                        1.8760108f,
                        0.0415560f,
                        0.0f,
                        0.0556434f,
                        -0.2040259f,
                        1.0572252f,
                        0.0f);
}

/* Every entry of the three film rows equals the row-major m, bit for bit. */
void check_film_rows(const float4 &r, const float4 &g, const float4 &b, const float m[9])
{
  const float4 rows[3] = {r, g, b};
  for (int i = 0; i < 3; i++) {
    CHECK(rows[i].x == m[3 * i + 0]);
    CHECK(rows[i].y == m[3 * i + 1]);
    CHECK(rows[i].z == m[3 * i + 2]);
  }
}

/* rgb_to_y and white_xyz of the film are the Y row of the vendored transform_inverse of `xyz`
 * and the XYZ of RGB white, as Cycles derives them (scene/shader.cpp:1018-1021). */
void check_film_derived(const KernelFilm &film, const Transform &xyz)
{
  const Transform rgb_to_xyz = transform_inverse(xyz);
  const float3 white = transform_direction(&rgb_to_xyz, one_float3());
  CHECK(film.rgb_to_y.x == rgb_to_xyz.y.x);
  CHECK(film.rgb_to_y.y == rgb_to_xyz.y.y);
  CHECK(film.rgb_to_y.z == rgb_to_xyz.y.z);
  CHECK(film.white_xyz.x == white.x);
  CHECK(film.white_xyz.y == white.y);
  CHECK(film.white_xyz.z == white.z);
}

/* The film of a scene without set_colour_rows, or after clear(): the textbook Linear Rec.709
 * rows, the identity rec709 rows and is_rec709 (scene/shader.cpp:1001-1005). */
void check_textbook_film(const KernelFilm &film)
{
  const Transform xyz = textbook_xyz_to_rec709();
  const float xyz_rows[9] = {
      xyz.x.x, xyz.x.y, xyz.x.z, xyz.y.x, xyz.y.y, xyz.y.z, xyz.z.x, xyz.z.y, xyz.z.z};
  const float identity[9] = {1.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 1.0f};
  CHECK(film.is_rec709 == 1);
  check_film_rows(film.xyz_to_r, film.xyz_to_g, film.xyz_to_b, xyz_rows);
  check_film_rows(film.rec709_to_r, film.rec709_to_g, film.rec709_to_b, identity);
  check_film_derived(film, xyz);
}

}  // namespace

TEST_CASE("cycles shader manager: set_colour_rows sets the film's colour rows (V1X-COLOUR-ROWS)")
{
  float xyz[9];
  float rec709[9];
  colour_matrix(REC2020_XYZ_TO_RGB_BITS, xyz);
  colour_matrix(REC2020_REC709_TO_RGB_BITS, rec709);
  PainterlyScene scene;
  const int material = scene.add_material({diffuse_lobe()}, make_double3(0.0));
  scene.add_plane(make_double3(0.0, 0.0, 1.0), 1.0, material, -1);
  scene.set_colour_rows(xyz, rec709);
  PainterlyDeviceScene ds;
  scene.device_update(ds);

  const KernelFilm &film = ds.cycles_device_scene().data.film;
  check_film_rows(film.xyz_to_r, film.xyz_to_g, film.xyz_to_b, xyz);
  check_film_rows(film.rec709_to_r, film.rec709_to_g, film.rec709_to_b, rec709);
  CHECK(film.is_rec709 == 0);
  check_film_derived(film, colour_transform(xyz));
  /* And Cycles' own rgb_to_y under Linear Rec.2020, bit for bit. */
  CHECK(film.rgb_to_y.x == colour_bits(REC2020_RGB_TO_Y_BITS[0]));
  CHECK(film.rgb_to_y.y == colour_bits(REC2020_RGB_TO_Y_BITS[1]));
  CHECK(film.rgb_to_y.z == colour_bits(REC2020_RGB_TO_Y_BITS[2]));
}

TEST_CASE("cycles shader manager: without colour rows, the film keeps the textbook Rec.709 values")
{
  PainterlyScene scene;
  const int material = scene.add_material({diffuse_lobe()}, make_double3(0.0));
  scene.add_plane(make_double3(0.0, 0.0, 1.0), 1.0, material, -1);
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  check_textbook_film(ds.cycles_device_scene().data.film);
}

TEST_CASE("painterly scene: set_colour_rows is applied at device_update and clear() resets it")
{
  /* V1X-COLOUR-ROWS: the rows the scene was given reach the kernel film at device_update, and a
   * clear() puts the textbook Linear Rec.709 rows back (binding-revision-1, decision 5). */
  float xyz[9];
  float rec709[9];
  colour_matrix(REC2020_XYZ_TO_RGB_BITS, xyz);
  colour_matrix(REC2020_REC709_TO_RGB_BITS, rec709);
  PainterlyScene scene;
  scene.set_colour_rows(xyz, rec709);
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  CHECK(ds.cycles_device_scene().data.film.is_rec709 == 0);
  CHECK(ds.cycles_device_scene().data.film.rgb_to_y.y == colour_bits(REC2020_RGB_TO_Y_BITS[1]));

  scene.clear();
  PainterlyDeviceScene after_clear;
  scene.device_update(after_clear);
  check_textbook_film(after_clear.cycles_device_scene().data.film);
}

TEST_CASE("cycles shader manager: the closure budget comes from kernel_data.max_closures")
{
  /* The helper's budget is globals.data.max_closures (kernel/closure/alloc.h:19-21). A zero budget
   * gives num_closure_left == 0, and closure_alloc returns null; the helper's own globals give
   * MAX_CLOSURE and a closure. */
  KernelGlobalsCPU zero_budget = painterly_svm_test_globals();
  zero_budget.data.max_closures = 0;
  ShaderData none = painterly_svm_test_shader_data(zero_budget, 0);
  CHECK(none.num_closure_left == 0);
  CHECK(closure_alloc(&none, sizeof(ShaderClosure), CLOSURE_HOLDOUT_ID, make_float3(1.0f)) ==
        nullptr);

  const KernelGlobalsCPU globals = painterly_svm_test_globals();
  ShaderData sd = painterly_svm_test_shader_data(globals, 0);
  CHECK(sd.num_closure_left == MAX_CLOSURE);
  CHECK(closure_alloc(&sd, sizeof(ShaderClosure), CLOSURE_HOLDOUT_ID, make_float3(1.0f)) !=
        nullptr);
}

/* CORE-3 and CORE-4 (M6b-FIX-TQ7a). */

namespace {

/* The side of the smallpaint camera of the reference-count cases. */
constexpr int REFERENCE_SIDE = 8;

/* A graph that the SVM refuses: 2 * SVM_STACK_SIZE values stay live at once (the live-values graph
 * of test_cycles_svm_unsupported.cpp), so the compiler logs a stack error and device_update
 * throws, whatever the Cycles scheduler does. A refused world shader is the premise of the case
 * below. (V1X-VECTRANSFORM: Vector Transform has a case now. NODE_AOV_START cannot stand in: no
 * AOV Output node type is vendored, so no graph emits it. NODE_ENTER_BUMP_EVAL needs a shader's
 * displacement method, which PainterlyScene keeps private.) */
unique_ptr<ShaderGraph> unsupported_graph()
{
  const int n = 2 * SVM_STACK_SIZE;
  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  ShaderNode *geometry = create_node_by_name(*graph, "geometry");
  ShaderNode *split = create_node_by_name(*graph, "separate_xyz");
  graph->connect(geometry->output("Position"), split->input("Vector"));

  /* Math's default operation is Add, so each node adds 1 to the previous value. */
  std::vector<ShaderNode *> values;
  ShaderOutput *previous = split->output("X");
  for (int i = 0; i < n; i++) {
    ShaderNode *add = create_node_by_name(*graph, "math");
    graph->connect(previous, add->input("Value1"));
    add->input("Value2")->set(1.0f);
    values.push_back(add);
    previous = add->output("Value");
  }

  ShaderOutput *acc = values[n - 1]->output("Value");
  for (int i = n - 2; i >= 0; i--) {
    ShaderNode *add = create_node_by_name(*graph, "math");
    graph->connect(acc, add->input("Value1"));
    graph->connect(values[i]->output("Value"), add->input("Value2"));
    acc = add->output("Value");
  }

  ShaderNode *emission = create_node_by_name(*graph, "emission");
  graph->connect(acc, emission->input("Strength"));
  graph->connect(emission->output("Emission"), graph->output()->input("Surface"));
  return graph;
}

}  // namespace

TEST_CASE("cycles shader manager: a replaced world shader is dereferenced and no longer compiled")
{
  /* CORE-3: set_background_shader dereferences the shader it replaces, and unbinding dereferences
   * too. The unsupported world is refused while it is referenced, so the rebind must release it
   * before device_update runs. Under the mutant that never dereferences, the second update throws.
   */
  PainterlyScene scene;
  scene.set_camera_smallpaint(REFERENCE_SIDE, REFERENCE_SIDE);
  const int unsupported = scene.add_shader(unsupported_graph());
  const int supported = scene.add_shader(diffuse_graph(make_float3(0.5f)));

  scene.set_background_shader(unsupported);
  PainterlyDeviceScene ds;
  /* The premise: a referenced unsupported world shader is refused. */
  CHECK_THROWS_AS(scene.device_update(ds), std::runtime_error);

  scene.set_background_shader(supported);
  CHECK_NOTHROW(scene.device_update(ds));
  CHECK(ds.data.background.cycles_shader == supported);

  /* Bound again and unbound: each change balances its reference, so the unsupported graph is
   * referenced again only while it is bound, and an unbound world compiles nothing that refuses.
   */
  scene.set_background_shader(unsupported);
  scene.set_background_shader(-1);
  CHECK_NOTHROW(scene.device_update(ds));
  CHECK(ds.data.background.cycles_shader == -1);
}

TEST_CASE(
    "cycles shader manager: an unreferenced shader named by a material or the world is an error")
{
  /* CORE-4: Cycles compiles only a referenced shader, so a material that names an unreferenced one
   * would render black with no error. add_shader does not reference, so an edit of the public
   * `materials` list that names it is the case the check catches. */
  PainterlyScene scene;
  scene.set_camera_smallpaint(REFERENCE_SIDE, REFERENCE_SIDE);
  const int shader = scene.add_shader(diffuse_graph(make_float3(1.0f)));
  PainterlyMaterial stray;
  stray.shader = shader;
  scene.materials.push_back(stray);
  PainterlyDeviceScene ds;
  CHECK_THROWS_WITH_AS(scene.device_update(ds),
                       "PainterlyScene::device_update: material shader 0 is not referenced "
                       "(its reference_count() is 0)",
                       std::invalid_argument);

  /* add_node_material references the shader, and then the same update succeeds. */
  scene.add_node_material(shader);
  CHECK_NOTHROW(scene.device_update(ds));

  /* The world is public too: an unreferenced index written to it is refused as a material's is. */
  PainterlyScene world;
  world.set_camera_smallpaint(REFERENCE_SIDE, REFERENCE_SIDE);
  world.add_shader(diffuse_graph(make_float3(1.0f)));
  world.background.cycles_shader = 0;
  PainterlyDeviceScene world_ds;
  CHECK_THROWS_WITH_AS(world.device_update(world_ds),
                       "PainterlyScene::device_update: background shader 0 is not referenced "
                       "(its reference_count() is 0)",
                       std::invalid_argument);
}

TEST_CASE("cycles shader manager: Object Info's pass index reaches KernelShader.pass_id (R10)")
{
  PainterlyScene scene;
  const int marked = scene.add_shader(diffuse_graph(make_float3(0.5f)), 7);
  const int negative = scene.add_shader(diffuse_graph(make_float3(0.5f)), -3);
  const int plain = scene.add_shader(diffuse_graph(make_float3(0.5f)));
  scene.add_node_material(marked);
  scene.add_node_material(negative);
  scene.add_node_material(plain);

  PainterlyDeviceScene ds;
  scene.device_update(ds);

  /* KernelShader.pass_id is the shader's pass index, signed, and 0 for a shader added without one
   * (Cycles' Shader::pass_id, scene/shader.cpp:79, and shader.cpp:704). */
  const DeviceScene &cycles = ds.cycles_device_scene();
  REQUIRE(cycles.shaders.size() == 3u);
  CHECK(cycles.shaders.data()[marked].pass_id == 7);
  CHECK(cycles.shaders.data()[negative].pass_id == -3);
  CHECK(cycles.shaders.data()[plain].pass_id == 0);
}

TEST_CASE("cycles shader manager: the lookup tables survive a second device_update")
{
  /* The viewport re-syncs the same PainterlyScene after every edit: device_update runs again on
   * the scene object, and the host scratch dscene's lookup_table was stolen by the first update.
   * A Principled material reads the GGX multiscatter and sheen tables (kernel_data.tables), so
   * after the second update the table bytes, the offsets and the closure must match the first. */
  PainterlyScene scene;
  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  ShaderNode *principled = create_node_by_name(*graph, "principled_bsdf");
  principled->input("Roughness")->set(0.5f);
  principled->input("Metallic")->set(0.25f);
  principled->input("Sheen Weight")->set(0.5f);
  graph->connect(principled->output("BSDF"), graph->output()->input("Surface"));
  const int shader = scene.add_shader(std::move(graph));
  const int node_material = scene.add_node_material(shader);
  const int constant_material = scene.add_material({diffuse_lobe()}, make_double3(0.0));
  const int mesh = add_triangle(scene, node_material);
  scene.add_object(mesh, IDENTITY_3X4, -1);

  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const DeviceScene &first = ds.cycles_device_scene();
  REQUIRE(first.lookup_table.size() == 24320u);
  const std::vector<float> table_first(first.lookup_table.data(),
                                       first.lookup_table.data() + first.lookup_table.size());
  /* The tables hold data: a zero-filled array would evaluate every albedo lookup to 0. */
  CHECK(std::count_if(table_first.begin(), table_first.end(), [](float v) { return v != 0.0f; }) >
        0);
  const KernelTables tables_first = first.data.tables;
  const PainterlySvmMaterial material_first = evaluate_material(first, ds.cycles_globals(), 0);
  REQUIRE(material_first.num_lobes >= 1);

  /* An edit between the two updates: a plane of the constant material, as a viewport edit adds
   * one object. The node material and its shader are unchanged. */
  scene.add_plane(make_double3(0.0, 0.0, 1.0), 1.0, constant_material, -1);
  scene.device_update(ds);

  const DeviceScene &second = ds.cycles_device_scene();
  REQUIRE(second.lookup_table.size() == table_first.size());
  const KernelTables &tables = second.data.tables;
  /* The table data, range by range: the padding of each table up to TABLE_CHUNK_SIZE (256 floats,
   * scene/tables.h:16) is never written by LookupTables::add_table (scene/tables.cpp), so it is
   * not compared. The ten lengths are the array sizes of scene/shader.tables (ggx_Eavg 32 floats
   * is padded to 256, the others are multiples of 256), and thin_film_table is 512 rows of 6. */
  const std::pair<int, size_t> ranges[] = {
      {tables.ggx_E, 1024},
      {tables.ggx_Eavg, 32},
      {tables.ggx_glass_E, 4096},
      {tables.ggx_glass_Eavg, 256},
      {tables.ggx_glass_inv_E, 4096},
      {tables.ggx_glass_inv_Eavg, 256},
      {tables.sheen_ltc, 3072},
      {tables.ggx_gen_schlick_ior_s, 4096},
      {tables.ggx_gen_schlick_s, 4096},
      {tables.thin_film_table, 512 * 6},
  };
  for (const auto &[offset, length] : ranges) {
    REQUIRE(offset >= 0);
    REQUIRE(size_t(offset) + length <= second.lookup_table.size());
    CHECK(std::memcmp(second.lookup_table.data() + offset,
                      table_first.data() + offset,
                      length * sizeof(float)) == 0);
  }
  CHECK(tables.ggx_E == tables_first.ggx_E);
  CHECK(tables.ggx_Eavg == tables_first.ggx_Eavg);
  CHECK(tables.ggx_glass_E == tables_first.ggx_glass_E);
  CHECK(tables.ggx_glass_Eavg == tables_first.ggx_glass_Eavg);
  CHECK(tables.ggx_glass_inv_E == tables_first.ggx_glass_inv_E);
  CHECK(tables.ggx_glass_inv_Eavg == tables_first.ggx_glass_inv_Eavg);
  CHECK(tables.sheen_ltc == tables_first.sheen_ltc);
  CHECK(tables.ggx_gen_schlick_ior_s == tables_first.ggx_gen_schlick_ior_s);
  CHECK(tables.ggx_gen_schlick_s == tables_first.ggx_gen_schlick_s);
  CHECK(tables.thin_film_table == tables_first.thin_film_table);
  /* The closure reads the same lobes, with the same weights and roughness, bit for bit. */
  const PainterlySvmMaterial material_second = evaluate_material(second, ds.cycles_globals(), 0);
  CHECK(material_second.num_lobes == material_first.num_lobes);
  for (int k = 0; k < material_first.num_lobes; k++) {
    CHECK(same_lobe(material_second.lobes[k], material_first.lobes[k]));
    CHECK(same_bits(material_second.select_weight[k], material_first.select_weight[k]));
    CHECK(same_bits(material_second.roughness_squared[k], material_first.roughness_squared[k]));
  }
}

CCL_NAMESPACE_END
