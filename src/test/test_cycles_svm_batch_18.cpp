/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* The SVM cases of node batch 18 (V1X-N18): NODE_FRESNEL and NODE_LAYER_WEIGHT
 * (kernel/svm/fresnel.h), NODE_OBJECT_INFO (kernel/svm/geometry.h) and NODE_CAMERA
 * (kernel/svm/camera.h), run through the generated svm_eval_nodes() of cycles_svm on hand-encoded
 * byte code (cycles_svm_test_support.h, T6.3), with test_cycles_svm_textures.cpp's conventions:
 * every expected value is either exact by hand (derived in its comment) or a reference function
 * here that repeats the upstream formula operation by operation, with its inputs taken through
 * opaque() and no kernel/svm/ or kernel/closure/ call. check_equal() compares with exact equality
 * inside the VM.
 *
 * The hit is PainterlySvmTestScene::surface(): N = (0, 0, 1), wi = (0.5, 0, 0.5), so
 * dot(wi, N) = 0.5 exactly; P = (1.5, 2.25, 4.125); the camera's worldtocamera is a translation by
 * (0, 0, -8). */

#include "cycles_svm_test_scene.h"

#include <cmath>

#include <doctest/doctest.h>

CCL_NAMESPACE_BEGIN

namespace {

void run_and_check(KernelGlobalsCPU &globals,
                   PainterlySvmTestProgram &program,
                   ShaderData &sd,
                   const int other_arrays)
{
  program.add_node(NODE_END);
  const PainterlySvmTrace trace = painterly_svm_test_run_shader_data(globals, program, sd);
  CHECK(program.fetched_trace(trace.svm_nodes) == program.expected_trace(0));
  CHECK(trace.other_arrays == other_arrays);
  CHECK(program.failed_checks(trace.svm_nodes) == "");
}

PainterlySvmTestProgram new_program()
{
  PainterlySvmTestProgram program;
  const int start = program.size();
  program.set_jump(0, start, start, start);
  return program;
}

SVMInputFloat c(const float value)
{
  return painterly_svm_input_constant(value);
}

float opaque(const float x)
{
  volatile float copy = x;
  return copy;
}

/* fresnel_dielectric_cos() (kernel/closure/bsdf_util.h:111-124), operation by operation. */
float fresnel_reference(const float cosi_in, const float eta_in)
{
  const float cosi = opaque(cosi_in);
  const float eta = opaque(eta_in);
  const float cc = fabsf(cosi);
  float g = eta * eta - 1 + cc * cc;
  if (g > 0) {
    g = sqrtf(g);
    const float A = (g - cc) / (g + cc);
    const float B = (cc * (g + cc) - 1) / (cc * (g - cc) + 1);
    return 0.5f * A * A * (1 + B * B);
  }
  return 1.0f;
}

}  // namespace

TEST_CASE("cycles svm batch 18: Fresnel, front and back face, default and linked normal")
{
  KernelGlobalsCPU globals = painterly_svm_test_globals();
  const PainterlySvmTestScene scene;
  scene.bind(globals);

  /* Front face, Normal unlinked: sd->N (fresnel.h, stack_load_float3_default), cos 0.5. */
  {
    PainterlySvmTestProgram program = new_program();
    program.add_node(
        NODE_FRESNEL,
        SVMNodeFresnel{.ior = c(1.45f), .normal_offset = SVM_STACK_INVALID, .out_offset = 20});
    program.check_equal(20, fresnel_reference(0.5f, 1.45f), "Fac front");
    ShaderData sd = scene.surface(globals, 0, 0);
    run_and_check(globals, program, sd, 0);
  }
  /* Back face: eta becomes 1 / eta (fresnel.h). */
  {
    PainterlySvmTestProgram program = new_program();
    program.add_node(
        NODE_FRESNEL,
        SVMNodeFresnel{.ior = c(1.45f), .normal_offset = SVM_STACK_INVALID, .out_offset = 20});
    program.check_equal(20, fresnel_reference(0.5f, 1.0f / opaque(1.45f)), "Fac back");
    ShaderData sd = scene.surface(globals, 0, 0);
    sd.flag |= SD_BACKFACING;
    run_and_check(globals, program, sd, 0);
  }
  /* Normal linked to (0, 0, 0.5) in slots 10-12: dot(wi, normal) = 0.25. */
  {
    PainterlySvmTestProgram program = new_program();
    program.add_node(NODE_VALUE_V,
                     SVMNodeValueV{.out_offset = 10, .value = make_float3(0.0f, 0.0f, 0.5f)});
    program.add_node(NODE_FRESNEL,
                     SVMNodeFresnel{.ior = c(1.45f), .normal_offset = 10, .out_offset = 20});
    program.check_equal(20, fresnel_reference(0.25f, 1.45f), "Fac linked normal");
    ShaderData sd = scene.surface(globals, 0, 0);
    run_and_check(globals, program, sd, 0);
  }
}

TEST_CASE("cycles svm batch 18: Layer Weight, Fresnel and Facing")
{
  KernelGlobalsCPU globals = painterly_svm_test_globals();
  const PainterlySvmTestScene scene;
  scene.bind(globals);
  PainterlySvmTestProgram program = new_program();

  program.add_node(NODE_LAYER_WEIGHT,
                   SVMNodeLayerWeight{.weight_type = NODE_LAYER_WEIGHT_FRESNEL,
                                      .blend = c(0.2f),
                                      .normal_offset = SVM_STACK_INVALID,
                                      .out_offset = 20});
  program.add_node(NODE_LAYER_WEIGHT,
                   SVMNodeLayerWeight{.weight_type = NODE_LAYER_WEIGHT_FACING,
                                      .blend = c(0.5f),
                                      .normal_offset = SVM_STACK_INVALID,
                                      .out_offset = 21});
  program.add_node(NODE_LAYER_WEIGHT,
                   SVMNodeLayerWeight{.weight_type = NODE_LAYER_WEIGHT_FACING,
                                      .blend = c(0.25f),
                                      .normal_offset = SVM_STACK_INVALID,
                                      .out_offset = 22});

  /* Fresnel: eta = 1 / max(1 - blend, 1e-5) on a front face (fresnel.h). */
  program.check_equal(
      20, fresnel_reference(0.5f, 1.0f / fmaxf(1.0f - opaque(0.2f), 1e-5f)), "Fresnel");
  /* Facing at blend 0.5: 1 - |0.5| = 0.5, no powf (blend == 0.5). */
  program.check_equal(21, 0.5f, "Facing blend 0.5");
  /* Facing at blend 0.25: exponent 2 * 0.25 = 0.5, so 1 - powf(0.5, 0.5). */
  program.check_equal(22, 1.0f - powf(opaque(0.5f), opaque(0.5f)), "Facing blend 0.25");

  ShaderData sd = scene.surface(globals, 0, 0);
  run_and_check(globals, program, sd, 0);
}

TEST_CASE("cycles svm batch 18: Object Info Location of a translated object and of no object")
{
  KernelGlobalsCPU globals = painterly_svm_test_globals();
  const PainterlySvmTestScene scene;
  scene.bind(globals);

  /* Object 1 is translated by (1, 2, 4): object_location() is the transform's last column
   * (kernel/geom/object.h:259-273), one fetch of the objects array. */
  {
    PainterlySvmTestProgram program = new_program();
    program.add_node(NODE_OBJECT_INFO,
                     SVMNodeObjectInfo{.info_type = NODE_INFO_OB_LOCATION, .out_offset = 20});
    program.check_equal3(20, make_float3(1.0f, 2.0f, 4.0f), "Location");
    ShaderData sd = scene.surface(globals, 1, 0);
    run_and_check(globals, program, sd, 1);
  }
  /* No object (the background, or a Painterly analytic primitive): zero, no fetch. */
  {
    PainterlySvmTestProgram program = new_program();
    program.add_node(NODE_OBJECT_INFO,
                     SVMNodeObjectInfo{.info_type = NODE_INFO_OB_LOCATION, .out_offset = 20});
    program.check_equal3(20, make_float3(0.0f, 0.0f, 0.0f), "Location without object");
    ShaderData sd = scene.background(globals);
    run_and_check(globals, program, sd, 0);
  }
}

TEST_CASE("cycles svm batch 18: Camera Data")
{
  KernelGlobalsCPU globals = painterly_svm_test_globals();
  const PainterlySvmTestScene scene;
  scene.bind(globals);
  PainterlySvmTestProgram program = new_program();

  program.add_node(NODE_CAMERA,
                   SVMNodeCamera{.vector_offset = 20, .zdepth_offset = 23, .distance_offset = 24});

  /* P through worldtocamera: (1.5, 2.25, 4.125 - 8) = (1.5, 2.25, -3.875), exact. */
  const float x = opaque(1.5f);
  const float y = opaque(2.25f);
  const float z = opaque(-3.875f);
  /* len() and normalize() of util/math_float3.h: sqrtf(dot), then v / len. */
  const float length = sqrtf(x * x + y * y + z * z);
  program.check_equal3(20, make_float3(x / length, y / length, z / length), "View Vector");
  program.check_equal(23, -3.875f, "View Z Depth");
  program.check_equal(24, length, "View Distance");

  ShaderData sd = scene.surface(globals, 0, 0);
  run_and_check(globals, program, sd, 0);
}

TEST_CASE(
    "cycles svm batch 18: Object Info's Color, Alpha, Object Index, Random and Material Index")
{
  KernelGlobalsCPU globals = painterly_svm_test_globals();
  PainterlySvmTestScene scene;
  /* The values device_update writes for the objects of a Painterly add_object (device_scene.cpp):
   * object 0 has colour (0.25, 0.5, 0.75), alpha 0.5, pass_index 3 and random_id 2^30, whose
   * random_number is 2^30 * 2^-32 = 0.25 exactly; object 1 has other values, so each object must
   * read its own. */
  scene.objects[0].color[0] = 0.25f;
  scene.objects[0].color[1] = 0.5f;
  scene.objects[0].color[2] = 0.75f;
  scene.objects[0].alpha = 0.5f;
  scene.objects[0].pass_id = 3.0f;
  scene.objects[0].random_number = 0.25f;
  scene.objects[1].color[0] = 0.125f;
  scene.objects[1].color[1] = 0.375f;
  scene.objects[1].color[2] = 0.625f;
  scene.objects[1].alpha = 1.0f;
  scene.objects[1].pass_id = 7.0f;
  scene.objects[1].random_number = 0.75f;
  /* Shader 0 has pass_id 5 (KernelShader::pass_id, device_update) and shader 1 has -2, the
   * signed pass index of Blender's Material.pass_index. */
  KernelShader shaders[2] = {};
  shaders[0].pass_id = 5;
  shaders[1].pass_id = -2;
  globals.shaders.data = shaders;
  globals.shaders.width = 2;
  scene.bind(globals);

  /* Object 0, shader 0: Color, Alpha, Object Index and Random read the object (one fetch each
   * from the objects array), Material Index reads the shader (one fetch from shaders). */
  {
    PainterlySvmTestProgram program = new_program();
    program.add_node(NODE_OBJECT_INFO,
                     SVMNodeObjectInfo{.info_type = NODE_INFO_OB_COLOR, .out_offset = 20});
    program.add_node(NODE_OBJECT_INFO,
                     SVMNodeObjectInfo{.info_type = NODE_INFO_OB_ALPHA, .out_offset = 23});
    program.add_node(NODE_OBJECT_INFO,
                     SVMNodeObjectInfo{.info_type = NODE_INFO_OB_INDEX, .out_offset = 24});
    program.add_node(NODE_OBJECT_INFO,
                     SVMNodeObjectInfo{.info_type = NODE_INFO_MAT_INDEX, .out_offset = 25});
    program.add_node(NODE_OBJECT_INFO,
                     SVMNodeObjectInfo{.info_type = NODE_INFO_OB_RANDOM, .out_offset = 26});
    program.check_equal3(20, make_float3(0.25f, 0.5f, 0.75f), "Color of object 0");
    program.check_equal(23, 0.5f, "Alpha of object 0");
    program.check_equal(24, 3.0f, "Object Index of object 0");
    program.check_equal(25, 5.0f, "Material Index of shader 0");
    program.check_equal(26, 0.25f, "Random of object 0");
    ShaderData sd = scene.surface(globals, 0, 0);
    run_and_check(globals, program, sd, 5);
  }
  /* Object 1, shader 1: the other object's values and the negative shader pass index. The
   * program needs a jump entry for shader 1 (PainterlySvmTestProgram(2), cycles_svm_test_support.h
   * :142), or svm_eval_nodes() jumps outside the table and runs nothing. */
  {
    PainterlySvmTestProgram program(2);
    const int start = program.size();
    program.set_jump(0, start, start, start);
    program.set_jump(1, start, start, start);
    program.add_node(NODE_OBJECT_INFO,
                     SVMNodeObjectInfo{.info_type = NODE_INFO_OB_COLOR, .out_offset = 20});
    program.add_node(NODE_OBJECT_INFO,
                     SVMNodeObjectInfo{.info_type = NODE_INFO_OB_ALPHA, .out_offset = 23});
    program.add_node(NODE_OBJECT_INFO,
                     SVMNodeObjectInfo{.info_type = NODE_INFO_OB_INDEX, .out_offset = 24});
    program.add_node(NODE_OBJECT_INFO,
                     SVMNodeObjectInfo{.info_type = NODE_INFO_MAT_INDEX, .out_offset = 25});
    program.add_node(NODE_OBJECT_INFO,
                     SVMNodeObjectInfo{.info_type = NODE_INFO_OB_RANDOM, .out_offset = 26});
    program.check_equal3(20, make_float3(0.125f, 0.375f, 0.625f), "Color of object 1");
    program.check_equal(23, 1.0f, "Alpha of object 1");
    program.check_equal(24, 7.0f, "Object Index of object 1");
    program.check_equal(25, -2.0f, "Material Index of shader 1");
    program.check_equal(26, 0.75f, "Random of object 1");
    program.add_node(NODE_END);
    ShaderData sd = scene.surface(globals, 1, 0);
    sd.shader = 1;
    const PainterlySvmTrace trace = painterly_svm_test_run_shader_data(globals, program, sd);
    CHECK(program.fetched_trace(trace.svm_nodes) == program.expected_trace(1));
    CHECK(trace.other_arrays == 5);
    CHECK(program.failed_checks(trace.svm_nodes) == "");
  }
  /* No object (the background): the object's values are zero and read no object; the shader's
   * pass index still applies (shader 0). */
  {
    PainterlySvmTestProgram program = new_program();
    program.add_node(NODE_OBJECT_INFO,
                     SVMNodeObjectInfo{.info_type = NODE_INFO_OB_COLOR, .out_offset = 20});
    program.add_node(NODE_OBJECT_INFO,
                     SVMNodeObjectInfo{.info_type = NODE_INFO_OB_ALPHA, .out_offset = 23});
    program.add_node(NODE_OBJECT_INFO,
                     SVMNodeObjectInfo{.info_type = NODE_INFO_OB_INDEX, .out_offset = 24});
    program.add_node(NODE_OBJECT_INFO,
                     SVMNodeObjectInfo{.info_type = NODE_INFO_MAT_INDEX, .out_offset = 25});
    program.add_node(NODE_OBJECT_INFO,
                     SVMNodeObjectInfo{.info_type = NODE_INFO_OB_RANDOM, .out_offset = 26});
    program.check_equal3(20, make_float3(0.0f, 0.0f, 0.0f), "Color without object");
    program.check_equal(23, 0.0f, "Alpha without object");
    program.check_equal(24, 0.0f, "Object Index without object");
    program.check_equal(25, 5.0f, "Material Index of shader 0 without object");
    program.check_equal(26, 0.0f, "Random without object");
    ShaderData sd = scene.background(globals);
    run_and_check(globals, program, sd, 1);
  }
}

CCL_NAMESPACE_END
