/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* V1X-N21 (node batch 21): the six SVM cases this batch adds to svm_eval_nodes()
 * (NODE_HAIR_INFO, NODE_POINT_INFO, NODE_TEX_GABOR, NODE_NORMAL, NODE_LIGHT_FALLOFF and
 * NODE_RADIAL_TILING; kernel/svm/svm.h:406-415, :463-509). Float Curve's NODE_FLOAT_CURVE and Mix
 * (Legacy)'s NODE_MIX are reached by test_cycles_svm_stack_nodes.cpp already; Volume Info emits
 * only NODE_ATTR.
 *
 * Every expected value is either a literal or the vendored function the case calls, evaluated on
 * the same float inputs; every comparison is exact. */

#include "cycles_svm_test_support.h"

#include <doctest/doctest.h>

CCL_NAMESPACE_BEGIN

namespace {

SVMInputFloat c(const float x)
{
  return painterly_svm_input_constant(x);
}
SVMInputFloat3 c3(const float3 v)
{
  return painterly_svm_input_constant3(v.x, v.y, v.z);
}

PainterlySvmTestProgram new_program()
{
  PainterlySvmTestProgram program;
  const int start = program.size();
  program.set_jump(0, start, start, start);
  return program;
}

/* painterly_svm_test_run() with the ShaderData's `type` and `ray_length` set: the two fields the
 * Info and Light Falloff cases read (kernel/svm/geometry.h:199-217, kernel/svm/light_path.h:116).
 * Every other field is painterly_svm_test_shader_data()'s. */
PainterlySvmTrace run_with(KernelGlobalsCPU &globals,
                           const PainterlySvmTestProgram &program,
                           const int primitive_type,
                           const float ray_length)
{
  globals.svm_nodes.data = program.words().data();
  globals.svm_nodes.width = program.size();
  ShaderData sd = painterly_svm_test_shader_data(globals, 0);
  sd.type = primitive_type;
  sd.ray_length = ray_length;
  painterly_svm_trace() = PainterlySvmTrace{};
  const KernelGlobals kg = &globals;
  svm_eval_nodes<painterly_svm_test_node_feature_mask, SHADER_TYPE_SURFACE>(
      kg, nullptr, &sd, nullptr, PathRayVisibility(0), uint32_t(0));
  return painterly_svm_trace();
}

/* Appends NODE_END, runs the program and makes test_cycles_svm_stack_nodes.cpp's three checks:
 * the fetch trace, no other kernel array read, and no failed in-VM check. */
void run_and_check(KernelGlobalsCPU &globals,
                   PainterlySvmTestProgram &program,
                   const int primitive_type = PRIMITIVE_TRIANGLE,
                   const float ray_length = 0.0f)
{
  program.add_node(NODE_END);
  const PainterlySvmTrace trace = run_with(globals, program, primitive_type, ray_length);
  CHECK(program.fetched_trace(trace.svm_nodes) == program.expected_trace(0));
  CHECK(trace.other_arrays == 0);
  CHECK(program.failed_checks(trace.svm_nodes) == "");
}

/* A float output slot filled with a marker first, so an output of zero is a store and not the
 * stack's initial zero. */
constexpr float marker = 7.0f;

void fill(PainterlySvmTestProgram &program, const SVMStackOffset slot)
{
  program.add_node(NODE_VALUE_F, SVMNodeValueF{.value = marker, .out_offset = slot});
}

void fill3(PainterlySvmTestProgram &program, const SVMStackOffset slot)
{
  program.add_node(
      NODE_VALUE_V,
      SVMNodeValueV{.out_offset = slot, .value = make_float3(marker, marker, marker)});
}

}  // namespace

TEST_CASE("cycles svm batch 21: NODE_NORMAL")
{
  KernelGlobalsCPU globals = painterly_svm_test_globals();
  PainterlySvmTestProgram program = new_program();
  /* kernel/svm/normal.h:12-27: the direction is normalized, and Dot is its dot product with the
   * normalized input. (0, 3, 4) has length 5, so the direction is (0, 0.6, 0.8). */
  const float3 direction = make_float3(0.0f, 3.0f, 4.0f);
  const float3 normal_in = make_float3(1.0f, 2.0f, 2.0f);
  program.add_node(NODE_NORMAL,
                   SVMNodeNormal{.in_normal = c3(normal_in),
                                 .out_normal_offset = 1,
                                 .out_dot_offset = 4,
                                 .direction_x = direction.x,
                                 .direction_y = direction.y,
                                 .direction_z = direction.z});
  program.check_equal3(1, normalize(direction), "normal");
  program.check_equal(4, dot(normalize(direction), normalize(normal_in)), "dot");
  run_and_check(globals, program);
}

TEST_CASE("cycles svm batch 21: NODE_LIGHT_FALLOFF")
{
  KernelGlobalsCPU globals = painterly_svm_test_globals();
  PainterlySvmTestProgram program = new_program();
  /* kernel/svm/light_path.h:110-140 at ray_length 2.5: Quadratic is the strength, Linear times
   * 2.5, Constant times 2.5^2; Smooth s multiplies by L^2 / (s + L^2). Dyadic inputs, so the
   * expected values are the same float operations in the same order. */
  const float length = 2.5f;
  const float strength = 0.75f;
  const float smooth = 0.5f;
  const float squared = length * length;
  program.add_node(NODE_LIGHT_FALLOFF,
                   SVMNodeLightFalloff{.falloff_type = NODE_LIGHT_FALLOFF_QUADRATIC,
                                       .strength = c(strength),
                                       .smooth = c(0.0f),
                                       .out_offset = 1});
  program.check_equal(1, strength, "quadratic");
  program.add_node(NODE_LIGHT_FALLOFF,
                   SVMNodeLightFalloff{.falloff_type = NODE_LIGHT_FALLOFF_LINEAR,
                                       .strength = c(strength),
                                       .smooth = c(0.0f),
                                       .out_offset = 2});
  program.check_equal(2, strength * length, "linear");
  program.add_node(NODE_LIGHT_FALLOFF,
                   SVMNodeLightFalloff{.falloff_type = NODE_LIGHT_FALLOFF_CONSTANT,
                                       .strength = c(strength),
                                       .smooth = c(smooth),
                                       .out_offset = 3});
  program.check_equal(
      3, (strength * (length * length)) * (squared / (smooth + squared)), "constant smooth");
  run_and_check(globals, program, PRIMITIVE_TRIANGLE, length);
}

TEST_CASE("cycles svm batch 21: NODE_LIGHT_FALLOFF at a ray length of FLT_MAX")
{
  KernelGlobalsCPU globals = painterly_svm_test_globals();
  PainterlySvmTestProgram program = new_program();
  /* light_path.h:116-121: a background hit (ray_length FLT_MAX) passes the strength through. */
  program.add_node(NODE_LIGHT_FALLOFF,
                   SVMNodeLightFalloff{.falloff_type = NODE_LIGHT_FALLOFF_CONSTANT,
                                       .strength = c(0.75f),
                                       .smooth = c(0.5f),
                                       .out_offset = 1});
  program.check_equal(1, 0.75f, "background");
  run_and_check(globals, program, PRIMITIVE_TRIANGLE, FLT_MAX);
}

TEST_CASE("cycles svm batch 21: NODE_RADIAL_TILING")
{
  KernelGlobalsCPU globals = painterly_svm_test_globals();
  PainterlySvmTestProgram program = new_program();
  /* kernel/svm/radial_tiling.h:21-60: the outputs are calculate_out_variables' (y, x, 0), z and w,
   * and calculate_out_segment_id, of the clamped sides and roundness and the vector's x and y. */
  const float3 vector = make_float3(0.375f, -0.625f, 0.5f);
  const float sides = 5.0f;
  const float roundness = 0.25f;
  for (const bool normalize_parameter : {false, true}) {
    PainterlySvmTestProgram case_program = new_program();
    case_program.add_node(NODE_RADIAL_TILING,
                          SVMNodeRadialTiling{.vector = c3(vector),
                                              .r_gon_sides = c(sides),
                                              .r_gon_roundness = c(roundness),
                                              .normalize_r_gon_parameter = normalize_parameter,
                                              .segment_coordinates_offset = 1,
                                              .segment_id_offset = 4,
                                              .max_unit_parameter_offset = 5,
                                              .x_axis_A_angle_bisector_offset = 6});
    const float4 out = calculate_out_variables(
        true, true, normalize_parameter, sides, roundness, make_float2(vector.x, vector.y));
    case_program.check_equal3(1, make_float3(out.y, out.x, 0.0f), "segment coordinates");
    case_program.check_equal(
        4, calculate_out_segment_id(sides, make_float2(vector.x, vector.y)), "segment id");
    case_program.check_equal(5, out.z, "segment width");
    case_program.check_equal(6, out.w, "segment rotation");
    run_and_check(globals, case_program);
  }
  /* Sides below 2 are clamped to 2, roundness above 1 to 1 (radial_tiling.h:40-41). */
  program.add_node(NODE_RADIAL_TILING,
                   SVMNodeRadialTiling{.vector = c3(vector),
                                       .r_gon_sides = c(1.0f),
                                       .r_gon_roundness = c(2.0f),
                                       .normalize_r_gon_parameter = 0,
                                       .segment_coordinates_offset = 1,
                                       .segment_id_offset = 4,
                                       .max_unit_parameter_offset = 5,
                                       .x_axis_A_angle_bisector_offset = 6});
  const float4 clamped = calculate_out_variables(
      true, true, false, 2.0f, 1.0f, make_float2(vector.x, vector.y));
  program.check_equal3(1, make_float3(clamped.y, clamped.x, 0.0f), "clamped coordinates");
  program.check_equal(
      4, calculate_out_segment_id(2.0f, make_float2(vector.x, vector.y)), "clamped id");
  program.check_equal(5, clamped.z, "clamped width");
  program.check_equal(6, clamped.w, "clamped rotation");
  run_and_check(globals, program);
}

TEST_CASE("cycles svm batch 21: NODE_TEX_GABOR")
{
  KernelGlobalsCPU globals = painterly_svm_test_globals();
  /* kernel/svm/gabor.h:305-357 at Blender's defaults (GaborTextureNode.inc:13-17) on one point. */
  const float3 coordinates = make_float3(0.3125f, 0.6875f, 0.5f);
  const float scale = 5.0f;
  const float frequency = 2.0f;
  const float anisotropy = 1.0f;
  const float orientation_2d = M_PI_F / 4.0f;
  const float3 orientation_3d = make_float3(M_SQRT2_F, M_SQRT2_F, 0.0f);
  const float3 scaled = coordinates * scale;
  const float isotropy = 1.0f - clamp(anisotropy, 0.0f, 1.0f);

  struct Row {
    NodeGaborType type;
    float2 phasor;
    float standard_deviation;
    const char *label;
  };
  const Row rows[] = {
      {NODE_GABOR_TYPE_2D,
       compute_2d_gabor_noise(
           make_float2(scaled.x, scaled.y), frequency, isotropy, orientation_2d),
       compute_2d_gabor_standard_deviation(),
       "2D"},
      {NODE_GABOR_TYPE_3D,
       compute_3d_gabor_noise(scaled, frequency, isotropy, normalize(orientation_3d)),
       compute_3d_gabor_standard_deviation(),
       "3D"},
  };
  for (const Row &row : rows) {
    PainterlySvmTestProgram program = new_program();
    program.add_node(NODE_VALUE_V, SVMNodeValueV{.out_offset = 1, .value = coordinates});
    program.add_node(NODE_TEX_GABOR,
                     SVMNodeTexGabor{.gabor_type = row.type,
                                     .orientation_3d = c3(orientation_3d),
                                     .scale = c(scale),
                                     .frequency = c(frequency),
                                     .anisotropy = c(anisotropy),
                                     .orientation_2d = c(orientation_2d),
                                     .coordinates = 1,
                                     .value_offset = 4,
                                     .phase_offset = 5,
                                     .intensity_offset = 6});
    const float normalization = 6.0f * row.standard_deviation;
    const std::string label = row.label;
    program.check_equal(4, (row.phasor.y / normalization) * 0.5f + 0.5f, label + " value");
    program.check_equal(
        5, (atan2f(row.phasor.y, row.phasor.x) + M_PI_F) / (2.0f * M_PI_F), label + " phase");
    program.check_equal(6, len(row.phasor) / normalization, label + " intensity");
    run_and_check(globals, program);
  }
}

TEST_CASE("cycles svm batch 21: NODE_HAIR_INFO and NODE_POINT_INFO on a triangle")
{
  KernelGlobalsCPU globals = painterly_svm_test_globals();
  PainterlySvmTestProgram program = new_program();
  /* On a triangle (no PRIMITIVE_CURVE or PRIMITIVE_POINT bit) every output these cases store is
   * zero: Is Strand (geometry.h:199-201), curve_thickness (geom/curve.h:94-95),
   * curve_tangent_normal (curve.h:158-174), point_position and point_radius (geom/point.h:37-52,
   * :58-75). None reads a kernel array. Intercept, Length and Random are NODE_ATTR, and the
   * cases store nothing for them (geometry.h:203-208, :240-241). */
  const NodeHairInfo hair_floats[] = {NODE_INFO_CURVE_IS_STRAND, NODE_INFO_CURVE_THICKNESS};
  SVMStackOffset slot = 1;
  for (const NodeHairInfo info : hair_floats) {
    fill(program, slot);
    program.add_node(NODE_HAIR_INFO, SVMNodeHairInfo{.info_type = info, .out_offset = slot});
    program.check_equal(slot, 0.0f, "hair " + std::to_string(int(info)));
    slot = SVMStackOffset(slot + 1);
  }
  fill3(program, slot);
  program.add_node(
      NODE_HAIR_INFO,
      SVMNodeHairInfo{.info_type = NODE_INFO_CURVE_TANGENT_NORMAL, .out_offset = slot});
  program.check_equal3(slot, zero_float3(), "hair tangent normal");
  slot = SVMStackOffset(slot + 3);
  fill(program, slot);
  program.add_node(NODE_HAIR_INFO,
                   SVMNodeHairInfo{.info_type = NODE_INFO_CURVE_RANDOM, .out_offset = slot});
  program.check_equal(slot, marker, "hair random is an attribute");
  slot = SVMStackOffset(slot + 1);

  fill3(program, slot);
  program.add_node(NODE_POINT_INFO,
                   SVMNodePointInfo{.info_type = NODE_INFO_POINT_POSITION, .out_offset = slot});
  program.check_equal3(slot, zero_float3(), "point position");
  slot = SVMStackOffset(slot + 3);
  fill(program, slot);
  program.add_node(NODE_POINT_INFO,
                   SVMNodePointInfo{.info_type = NODE_INFO_POINT_RADIUS, .out_offset = slot});
  program.check_equal(slot, 0.0f, "point radius");
  slot = SVMStackOffset(slot + 1);
  fill(program, slot);
  program.add_node(NODE_POINT_INFO,
                   SVMNodePointInfo{.info_type = NODE_INFO_POINT_RANDOM, .out_offset = slot});
  program.check_equal(slot, marker, "point random is an attribute");
  run_and_check(globals, program);
}

CCL_NAMESPACE_END
