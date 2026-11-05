/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* V1X-N17 (node batch 17): the three SVM cases this batch adds to svm_eval_nodes()
 * (NODE_BLACKBODY, NODE_WAVELENGTH, NODE_VECTOR_ROTATE; kernel/svm/svm.h:542-556) and the constant
 * folds of BlackbodyNode and RGBToBWNode (scene/shader_nodes.cpp:6533-6540, :1898-1904), which
 * read Scene::shader_manager. RGB to BW's SVM case is NODE_CONVERT's CF, which
 * test_cycles_svm_stack_nodes.cpp's "convert" case already reaches.
 *
 * Every expected value is either a literal of the vendored tables (kernel/tables.h,
 * kernel/svm/math_util.h) or the vendored function the case calls, evaluated on the same float
 * inputs; every comparison is exact. */

#include "cycles_svm_test_support.h"

#include "kernel/svm/math_util.h"
#include "kernel/tables.h"

#include "cycles/shader_node_registry.h"
#include "cycles_scene_fixture.h"
#include "graph/node_type.h"
#include "scene/shader_graph.h"
#include "scene/shader_nodes.h"
#include "util/transform.h"

#include <string>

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

/* Appends NODE_END, runs the program and makes the three checks of
 * test_cycles_svm_stack_nodes.cpp's run_program_and_check: the fetch trace, no other kernel array
 * read, and no failed in-VM check. */
void run_program_and_check(KernelGlobalsCPU &globals, PainterlySvmTestProgram &program)
{
  program.add_node(NODE_END);
  const PainterlySvmTrace trace = painterly_svm_test_run(globals, program);
  CHECK(program.fetched_trace(trace.svm_nodes) == program.expected_trace(0));
  CHECK(trace.other_arrays == 0);
  CHECK(program.failed_checks(trace.svm_nodes) == "");
}

PainterlySvmTestProgram new_program()
{
  PainterlySvmTestProgram program;
  const int start = program.size();
  program.set_jump(0, start, start, start);
  return program;
}

/* Film rows the test chooses: dyadic scales, so each product is exact and a case that skipped the
 * rows (or read the wrong ones) gives another value. */
void set_film_rows(KernelGlobalsCPU &globals)
{
  globals.data.film.is_rec709 = 0;
  globals.data.film.rec709_to_r = make_float4(0.5f, 0.0f, 0.0f, 0.0f);
  globals.data.film.rec709_to_g = make_float4(0.0f, 0.25f, 0.0f, 0.0f);
  globals.data.film.rec709_to_b = make_float4(0.0f, 0.0f, 2.0f, 0.0f);
  globals.data.film.xyz_to_r = make_float4(1.0f, 0.0f, 0.0f, 0.0f);
  globals.data.film.xyz_to_g = make_float4(0.0f, 1.0f, 0.0f, 0.0f);
  globals.data.film.xyz_to_b = make_float4(0.0f, 0.0f, 1.0f, 0.0f);
}

/* rec709_to_rgb (kernel/util/colorspace.h:25-32) with set_film_rows' diagonal, then the case's
 * clamp at zero (kernel/svm/blackbody.h:28-29). */
float3 blackbody_expected(const float3 rec709)
{
  return max(make_float3(rec709.x * 0.5f, rec709.y * 0.25f, rec709.z * 2.0f), zero_float3());
}

/* kernel/svm/wavelength.h:24-31 with the identity xyz_to_* rows of set_film_rows. */
float3 wavelength_expected(const float3 xyz)
{
  return max(xyz * (1.0f / 2.52f), zero_float3());
}

ShaderNode *create_node_by_name(ShaderGraph &graph, const char *type_name)
{
  const NodeType *type = NodeType::find(ustring(type_name));
  REQUIRE(type != nullptr);
  return graph.create_node(type);
}

}  // namespace

TEST_CASE("cycles svm batch 17: NODE_BLACKBODY")
{
  KernelGlobalsCPU globals = painterly_svm_test_globals();
  set_film_rows(globals);
  PainterlySvmTestProgram program = new_program();

  /* Above 12000 K and below 800 K the colour is the constant of math_util.h:219-225. Below 800 K
   * its green and blue are negative, so the clamp sets them to zero. */
  program.add_node(NODE_BLACKBODY,
                   SVMNodeBlackbody{.temperature = c(13000.0f), .color_offset = 1});
  program.check_equal3(1,
                       blackbody_expected(make_float3(
                           0.8262954810464208f, 0.9945080501520986f, 1.566307710274283f)),
                       "13000 K");
  program.add_node(NODE_BLACKBODY, SVMNodeBlackbody{.temperature = c(500.0f), .color_offset = 4});
  program.check_equal3(4, make_float3(5.413294490189271f * 0.5f, 0.0f, 0.0f), "500 K");

  /* Inside the table, one temperature per segment of math_util.h:228-234. */
  const float temperatures[] = {900.0f, 1000.0f, 1200.0f, 1500.0f, 2500.0f, 4000.0f, 6500.0f};
  SVMStackOffset slot = 7;
  for (const float t : temperatures) {
    program.add_node(NODE_BLACKBODY, SVMNodeBlackbody{.temperature = c(t), .color_offset = slot});
    program.check_equal3(slot,
                         blackbody_expected(svm_math_blackbody_color_rec709(t)),
                         std::to_string(int(t)) + " K");
    slot = SVMStackOffset(slot + 3);
  }
  run_program_and_check(globals, program);
}

TEST_CASE("cycles svm batch 17: NODE_WAVELENGTH")
{
  KernelGlobalsCPU globals = painterly_svm_test_globals();
  set_film_rows(globals);
  PainterlySvmTestProgram program = new_program();

  /* On a table row the interpolation weight is zero, so the colour is that row's first three
   * entries (math_util.h:266-277): 380 nm is row 0 and 700 nm row 64. */
  program.add_node(NODE_WAVELENGTH, SVMNodeWavelength{.wavelength = c(380.0f), .color_offset = 1});
  program.check_equal3(1,
                       wavelength_expected(make_float3(
                           cie_color_match[0][0], cie_color_match[0][1], cie_color_match[0][2])),
                       "380 nm");
  program.add_node(NODE_WAVELENGTH, SVMNodeWavelength{.wavelength = c(700.0f), .color_offset = 4});
  program.check_equal3(
      4,
      wavelength_expected(
          make_float3(cie_color_match[64][0], cie_color_match[64][1], cie_color_match[64][2])),
      "700 nm");
  /* Outside [380, 780) nm the colour is black (math_util.h:269-271). */
  program.add_node(NODE_WAVELENGTH, SVMNodeWavelength{.wavelength = c(300.0f), .color_offset = 7});
  program.check_equal3(7, zero_float3(), "300 nm");
  program.add_node(NODE_WAVELENGTH,
                   SVMNodeWavelength{.wavelength = c(780.0f), .color_offset = 10});
  program.check_equal3(10, zero_float3(), "780 nm");
  /* Between rows: the vendored interpolation, then the case's rows, scale and clamp. */
  program.add_node(NODE_WAVELENGTH,
                   SVMNodeWavelength{.wavelength = c(555.5f), .color_offset = 13});
  program.check_equal3(13, wavelength_expected(svm_math_wavelength_color_xyz(555.5f)), "555.5 nm");
  run_program_and_check(globals, program);
}

TEST_CASE("cycles svm batch 17: NODE_VECTOR_ROTATE")
{
  KernelGlobalsCPU globals = painterly_svm_test_globals();
  PainterlySvmTestProgram program = new_program();
  const float3 vector = make_float3(0.75f, 0.25f, 0.5f);
  const float3 center = make_float3(0.5f, 0.5f, 0.5f);
  const float3 axis = make_float3(0.0f, 2.0f, 0.0f);
  const float3 rotation = make_float3(0.25f, 0.5f, 0.75f);
  const float angle = 0.5f;

  struct Row {
    NodeVectorRotateType type;
    bool invert;
    float3 expected;
    std::string label;
  };
  /* kernel/svm/vector_rotate.h:22-58: the axis is normalized by its length (2 here), the fixed
   * axes have length 1, Invert negates the angle, and Euler XYZ uses euler_to_transform and its
   * transpose for Invert. */
  const Row rows[] = {
      {NODE_VECTOR_ROTATE_TYPE_AXIS,
       false,
       rotate_around_axis(vector - center, axis / 2.0f, angle) + center,
       "axis"},
      {NODE_VECTOR_ROTATE_TYPE_AXIS,
       true,
       rotate_around_axis(vector - center, axis / 2.0f, -angle) + center,
       "axis inverted"},
      {NODE_VECTOR_ROTATE_TYPE_AXIS_X,
       false,
       rotate_around_axis(vector - center, make_float3(1.0f, 0.0f, 0.0f), angle) + center,
       "x axis"},
      {NODE_VECTOR_ROTATE_TYPE_AXIS_Y,
       false,
       rotate_around_axis(vector - center, make_float3(0.0f, 1.0f, 0.0f), angle) + center,
       "y axis"},
      {NODE_VECTOR_ROTATE_TYPE_AXIS_Z,
       false,
       rotate_around_axis(vector - center, make_float3(0.0f, 0.0f, 1.0f), angle) + center,
       "z axis"},
  };
  SVMStackOffset slot = 1;
  for (const Row &row : rows) {
    program.add_node(NODE_VECTOR_ROTATE,
                     SVMNodeVectorRotate{.rotate_type = row.type,
                                         .vector = c3(vector),
                                         .center = c3(center),
                                         .axis = c3(axis),
                                         .rotation = c3(rotation),
                                         .angle = c(angle),
                                         .invert = row.invert,
                                         .result_offset = slot});
    program.check_equal3(slot, row.expected, row.label);
    slot = SVMStackOffset(slot + 3);
  }

  const Transform euler = euler_to_transform(rotation);
  program.add_node(NODE_VECTOR_ROTATE,
                   SVMNodeVectorRotate{.rotate_type = NODE_VECTOR_ROTATE_TYPE_EULER_XYZ,
                                       .vector = c3(vector),
                                       .center = c3(center),
                                       .axis = c3(axis),
                                       .rotation = c3(rotation),
                                       .angle = c(angle),
                                       .invert = false,
                                       .result_offset = slot});
  program.check_equal3(slot, transform_direction(&euler, vector - center) + center, "euler xyz");
  slot = SVMStackOffset(slot + 3);
  program.add_node(NODE_VECTOR_ROTATE,
                   SVMNodeVectorRotate{.rotate_type = NODE_VECTOR_ROTATE_TYPE_EULER_XYZ,
                                       .vector = c3(vector),
                                       .center = c3(center),
                                       .axis = c3(axis),
                                       .rotation = c3(rotation),
                                       .angle = c(angle),
                                       .invert = true,
                                       .result_offset = slot});
  program.check_equal3(slot,
                       transform_direction_transposed(&euler, vector - center) + center,
                       "euler xyz inverted");
  slot = SVMStackOffset(slot + 3);

  /* A zero axis returns the vector unchanged (vector_rotate.h:54-56). */
  program.add_node(NODE_VECTOR_ROTATE,
                   SVMNodeVectorRotate{.rotate_type = NODE_VECTOR_ROTATE_TYPE_AXIS,
                                       .vector = c3(vector),
                                       .center = c3(center),
                                       .axis = c3(zero_float3()),
                                       .rotation = c3(rotation),
                                       .angle = c(angle),
                                       .invert = false,
                                       .result_offset = slot});
  program.check_equal3(slot, vector, "zero axis");
  run_program_and_check(globals, program);
}

TEST_CASE("cycles svm batch 17: a constant Blackbody folds through rec709_to_scene_linear")
{
  /* BlackbodyNode::constant_fold (scene/shader_nodes.cpp:6533-6540) calls the shim's
   * ShaderManager::rec709_to_scene_linear, whose rows are the identity (lin_rec709_scene,
   * scene/shader.cpp:1001-1007), then clamps at zero. 13000 K is the constant of
   * math_util.h:219-221, so the folded colour is that literal. */
  const unique_ptr<Scene> scene = painterly_test_scene();
  ShaderGraph graph;
  ShaderNode *blackbody = create_node_by_name(graph, "blackbody");
  ShaderNode *emission = create_node_by_name(graph, "emission");
  blackbody->input("Temperature")->set(13000.0f);
  graph.connect(blackbody->output("Color"), emission->input("Color"));
  graph.connect(emission->output("Emission"), graph.output()->input("Surface"));
  REQUIRE(graph.nodes.size() == 3);

  graph.simplify(scene.get());

  REQUIRE(graph.nodes.size() == 2);
  CHECK(graph.nodes[1] == emission);
  CHECK(emission->input("Color")->link == nullptr);
  const float3 color = static_cast<const EmissionNode *>(emission)->get_color();
  CHECK(color.x == 0.8262954810464208f);
  CHECK(color.y == 0.9945080501520986f);
  CHECK(color.z == 1.566307710274283f);
  CHECK(scene->shader_manager->rec709_to_scene_linear(make_float3(0.5f, 0.25f, 0.125f)) ==
        make_float3(0.5f, 0.25f, 0.125f));
}

TEST_CASE("cycles svm batch 17: a constant RGB to BW folds through linear_rgb_to_gray")
{
  /* RGBToBWNode::constant_fold (scene/shader_nodes.cpp:1898-1904). */
  const unique_ptr<Scene> scene = painterly_test_scene();
  ShaderGraph graph;
  ShaderNode *rgb_to_bw = create_node_by_name(graph, "rgb_to_bw");
  ShaderNode *emission = create_node_by_name(graph, "emission");
  const float3 rgb = make_float3(0.5f, 0.25f, 0.125f);
  rgb_to_bw->input("Color")->set(rgb);
  graph.connect(rgb_to_bw->output("Val"), emission->input("Strength"));
  graph.connect(emission->output("Emission"), graph.output()->input("Surface"));
  REQUIRE(graph.nodes.size() == 3);

  graph.simplify(scene.get());

  REQUIRE(graph.nodes.size() == 2);
  CHECK(graph.nodes[1] == emission);
  CHECK(static_cast<const EmissionNode *>(emission)->get_strength() ==
        scene->shader_manager->linear_rgb_to_gray(rgb));
}

CCL_NAMESPACE_END
