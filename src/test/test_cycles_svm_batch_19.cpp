/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* The tangent-space paths of node batch 19 (V1X-NORMALMAP, R10, M1): NODE_NORMAL_MAP in tangent
 * space (kernel/svm/tex_coord.h:237-296) and NODE_TANGENT in UV Map mode (tex_coord.h:353-375),
 * run through the generated svm_eval_nodes() on hand-encoded byte code (cycles_svm_test_support.h,
 * T6.3). The scene is local to this file: two triangles with one UV map, whose tangents are the
 * corner attributes ATTR_STD_UV_TANGENT and ATTR_STD_UV_TANGENT_SIGN (and their undisplaced twins,
 * which the Normal Map reads when its base is Original, the default).
 *
 * Triangle 0 has tangent +X and sign +1 at its corners; triangle 1 is mirrored, with tangent -X
 * and sign -1. The hit is at barycentrics (u, v) = (0.25, 0.5), so an interpolated corner value of
 * a constant attribute is exact (0.25 + 0.25 + 0.5 = 1 for dyadic values), and the flat normal is
 * Ng = (0, 0, 1) with no smooth-normal flag.
 *
 * Every expected value is derived by hand in its comment or is a reference function here that
 * repeats the kernel's operations in the kernel's order; every comparison is exact. */

#include "cycles_svm_test_scene.h"

#include <cmath>

#include <doctest/doctest.h>

CCL_NAMESPACE_BEGIN

namespace {

/* The kernel data of the two triangles: one object at the identity, with the render map's tangent
 * and sign and their undisplaced twins. Each attribute owns two map slots (ATTR_PRIM_TYPES), the
 * second zero, and the map ends with a terminator (scene/geometry_attributes.cpp:90-133). */
struct TangentScene {
  KernelObject objects[1] = {};
  uint object_flag[1] = {0};
  AttributeMap attributes_map[10] = {};
  /* The sign of each corner: corner k of triangle t is entry 3t + k. */
  float attributes_float[6];
  /* The tangent of each corner, in the same layout. */
  packed_float3 attributes_float3[6];
  packed_uint3 tri_vindex[2];

  TangentScene()
  {
    objects[0].tfm = transform_identity();
    objects[0].itfm = transform_identity();
    objects[0].attribute_map_offset = 0;

    attributes_map[0] = AttributeMap{
        ATTR_STD_UV_TANGENT, 0, ATTR_ELEMENT_CORNER, NODE_ATTR_FLOAT3, 0};
    attributes_map[2] = AttributeMap{
        ATTR_STD_UV_TANGENT_UNDISPLACED, 0, ATTR_ELEMENT_CORNER, NODE_ATTR_FLOAT3, 0};
    attributes_map[4] = AttributeMap{
        ATTR_STD_UV_TANGENT_SIGN, 0, ATTR_ELEMENT_CORNER, NODE_ATTR_FLOAT, 0};
    attributes_map[6] = AttributeMap{
        ATTR_STD_UV_TANGENT_SIGN_UNDISPLACED, 0, ATTR_ELEMENT_CORNER, NODE_ATTR_FLOAT, 0};

    for (int k = 0; k < 3; k++) {
      attributes_float3[k] = make_float3(1.0f, 0.0f, 0.0f);
      attributes_float[k] = 1.0f;
      attributes_float3[3 + k] = make_float3(-1.0f, 0.0f, 0.0f);
      attributes_float[3 + k] = -1.0f;
    }

    tri_vindex[0] = packed_uint3(0, 1, 2);
    tri_vindex[1] = packed_uint3(3, 1, 2);
  }

  void bind(KernelGlobalsCPU &globals) const
  {
    globals.objects.data = objects;
    globals.objects.width = 1;
    globals.object_flag.data = object_flag;
    globals.object_flag.width = 1;
    globals.attributes_map.data = attributes_map;
    globals.attributes_map.width = 10;
    globals.attributes_float.data = attributes_float;
    globals.attributes_float.width = 6;
    globals.attributes_float3.data = attributes_float3;
    globals.attributes_float3.width = 6;
    globals.tri_vindex.data = tri_vindex;
    globals.tri_vindex.width = 2;
  }

  /* A surface hit on triangle `prim` at (u, v) = (0.25, 0.5), with the flat normal (0, 0, 1). */
  ShaderData surface(const KernelGlobalsCPU &globals, const int prim) const
  {
    ShaderData sd = painterly_svm_test_shader_data(globals, 0);
    sd.P = make_float3(0.5f, 0.5f, 0.0f);
    sd.N = make_float3(0.0f, 0.0f, 1.0f);
    sd.Ng = sd.N;
    sd.wi = make_float3(0.5f, 0.0f, 0.5f);
    sd.type = PRIMITIVE_TRIANGLE;
    sd.object = 0;
    sd.prim = prim;
    sd.u = 0.25f;
    sd.v = 0.5f;
    return sd;
  }
};

SVMInputFloat c(const float x)
{
  return painterly_svm_input_constant(x);
}

SVMInputFloat3 c3(const float x, const float y, const float z)
{
  return painterly_svm_input_constant3(x, y, z);
}

PainterlySvmTestProgram new_program()
{
  PainterlySvmTestProgram program;
  const int start = program.size();
  program.set_jump(0, start, start, start);
  return program;
}

void run_and_check(KernelGlobalsCPU &globals, PainterlySvmTestProgram &program, ShaderData &sd)
{
  program.add_node(NODE_END);
  const PainterlySvmTrace trace = painterly_svm_test_run_shader_data(globals, program, sd);
  CHECK(program.fetched_trace(trace.svm_nodes) == program.expected_trace(0));
  CHECK(program.failed_checks(trace.svm_nodes) == "");
}

float3 cross_reference(const float3 a, const float3 b)
{
  return make_float3(a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x);
}

/* svm_node_normal_map() in tangent space with Strength `strength` and the OpenGL convention, on a
 * flat triangle: normal = Ng (tex_coord.h:237-296), B = sign * cross(normal, tangent) (:293),
 * N = safe_normalize(to_global(color, tangent, B, normal)) (:294), with color = 2 * (c - 0.5),
 * the Strength scaling of x and y, and z = mix(1, z, saturate(strength)) (:285-290). The
 * arguments are exact in float32, so only the square root and the reciprocal round. */
float3 normal_map_reference(const float3 tangent,
                            const float sign,
                            const float3 colour,
                            const float strength)
{
  const float3 normal = make_float3(0.0f, 0.0f, 1.0f);
  float3 color = make_float3(
      2.0f * (colour.x - 0.5f), 2.0f * (colour.y - 0.5f), 2.0f * (colour.z - 0.5f));
  color.x *= strength;
  color.y *= strength;
  color.z = (1.0f - strength) * 1.0f + strength * color.z;
  const float3 bitangent = sign * cross_reference(normal, tangent);
  const float3 global = tangent * color.x + bitangent * color.y + normal * color.z;
  /* object_normal_transform() (geom/object.h:201-212) divides by the length again after the
   * identity transform (normalize(), util/math_float3.h:332-338), so the result is normalized
   * twice, the second time by division. */
  return normalize(safe_normalize(global));
}

}  // namespace

TEST_CASE("cycles svm batch 19: tangent-space Normal Map uses the UV tangent and its sign")
{
  KernelGlobalsCPU globals = painterly_svm_test_globals();
  const TangentScene scene;
  scene.bind(globals);
  /* The Color (0.75, 0.25, 1) maps to (0.5, -0.5, 1) before the normalization. */
  const float3 colour = make_float3(0.75f, 0.25f, 1.0f);

  auto normal_map_program = [](const float strength) {
    PainterlySvmTestProgram program = new_program();
    program.add_node(NODE_NORMAL_MAP,
                     SVMNodeNormalMap{.space = NODE_NORMAL_MAP_TANGENT,
                                      .invert_green = 0,
                                      .use_original_base = 1,
                                      .attr = ATTR_STD_UV_TANGENT_UNDISPLACED,
                                      .attr_sign = ATTR_STD_UV_TANGENT_SIGN_UNDISPLACED,
                                      .color = c3(0.75f, 0.25f, 1.0f),
                                      .strength = c(strength),
                                      .normal_offset = 20});
    return program;
  };

  /* Triangle 0: tangent +X, sign +1, so B = +Y and N = normalize((0.5, -0.5, 1)). */
  {
    PainterlySvmTestProgram program = normal_map_program(1.0f);
    program.check_equal3(20,
                         normal_map_reference(make_float3(1.0f, 0.0f, 0.0f), 1.0f, colour, 1.0f),
                         "Normal triangle 0");
    ShaderData sd = scene.surface(globals, 0);
    run_and_check(globals, program, sd);
  }
  /* Triangle 1 (mirrored): tangent -X, sign -1, so B = +Y again and N = normalize((-0.5, -0.5,
   * 1)). An ignored sign would give B = -Y and N = normalize((-0.5, 0.5, 1)) instead. */
  {
    PainterlySvmTestProgram program = normal_map_program(1.0f);
    const float3 expected = normal_map_reference(
        make_float3(-1.0f, 0.0f, 0.0f), -1.0f, colour, 1.0f);
    CHECK(expected.y < 0.0f);
    program.check_equal3(20, expected, "Normal triangle 1");
    ShaderData sd = scene.surface(globals, 1);
    run_and_check(globals, program, sd);
  }
  /* Strength 0.5 on triangle 0: x and y scale by 0.5 and z stays 1 (tex_coord.h:285-290). */
  {
    PainterlySvmTestProgram program = normal_map_program(0.5f);
    program.check_equal3(20,
                         normal_map_reference(make_float3(1.0f, 0.0f, 0.0f), 1.0f, colour, 0.5f),
                         "Normal triangle 0, Strength 0.5");
    ShaderData sd = scene.surface(globals, 0);
    run_and_check(globals, program, sd);
  }
}

TEST_CASE("cycles svm batch 19: tangent-space Normal Map without a tangent is unperturbed")
{
  KernelGlobalsCPU globals = painterly_svm_test_globals();
  const TangentScene scene;
  scene.bind(globals);
  PainterlySvmTestProgram program = new_program();
  /* NODE_NORMAL_MAP_TANGENT with an attribute the mesh does not carry (ATTR_STD_GENERATED is not
   * in its map): the kernel falls back to sd->N (tex_coord.h:249-252). */
  program.add_node(NODE_NORMAL_MAP,
                   SVMNodeNormalMap{.space = NODE_NORMAL_MAP_TANGENT,
                                    .invert_green = 0,
                                    .use_original_base = 1,
                                    .attr = ATTR_STD_GENERATED,
                                    .attr_sign = ATTR_STD_GENERATED,
                                    .color = c3(0.75f, 0.25f, 1.0f),
                                    .strength = c(1.0f),
                                    .normal_offset = 20});
  program.check_equal3(20, make_float3(0.0f, 0.0f, 1.0f), "Unperturbed normal");
  ShaderData sd = scene.surface(globals, 1);
  run_and_check(globals, program, sd);
}

TEST_CASE("cycles svm batch 19: Tangent in UV Map mode reads the render map's tangent")
{
  KernelGlobalsCPU globals = painterly_svm_test_globals();
  const TangentScene scene;
  scene.bind(globals);

  /* The corner tangent, interpolated (tex_coord.h:353-363): +X on triangle 0, -X on triangle 1. */
  {
    PainterlySvmTestProgram program = new_program();
    program.add_node(NODE_TANGENT,
                     SVMNodeTangent{.direction_type = NODE_TANGENT_UVMAP,
                                    .axis = NODE_TANGENT_AXIS_X,
                                    .attr = ATTR_STD_UV_TANGENT,
                                    .tangent_offset = 20});
    program.check_equal3(20, make_float3(1.0f, 0.0f, 0.0f), "UV tangent triangle 0");
    ShaderData sd = scene.surface(globals, 0);
    run_and_check(globals, program, sd);
  }
  {
    PainterlySvmTestProgram program = new_program();
    program.add_node(NODE_TANGENT,
                     SVMNodeTangent{.direction_type = NODE_TANGENT_UVMAP,
                                    .axis = NODE_TANGENT_AXIS_X,
                                    .attr = ATTR_STD_UV_TANGENT,
                                    .tangent_offset = 20});
    program.check_equal3(20, make_float3(-1.0f, 0.0f, 0.0f), "UV tangent triangle 1");
    ShaderData sd = scene.surface(globals, 1);
    run_and_check(globals, program, sd);
  }
}

CCL_NAMESPACE_END
