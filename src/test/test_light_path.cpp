/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* V1X-LIGHTPATH (SPEC §6 "Path state"; ruling R2): the Light Path node sees the path state of the
 * ray that made the hit. The fifteen outputs of NODE_LIGHT_PATH (kernel/svm/light_path.h, run
 * through the generated svm_eval_nodes() of cycles_svm, cycles_svm_test_support.h) are checked at
 * depth 0 and after each lobe kind. Each expected value is written from Cycles' labels and
 * counters: kernel/integrator/path_state.h:59-60 (the camera ray) and :110-242
 * (path_state_next), with the labels of kernel/closure/bsdf_diffuse.h:72,
 * bsdf_microfacet.h:919-920 and :1355-1363, and bsdf_transparent.h:85. The node gets the path's
 * visibility unmasked and its flag, as Cycles' surface shader does
 * (kernel/integrator/shade_surface.h:774-789). The state is painterly's PainterlyPathState
 * (painterly/kernel/integrator/path_state.h), passed as svm_eval_nodes()'s state argument. */

#include "cycles_svm_test_scene.h"

#include <doctest/doctest.h>

CCL_NAMESPACE_BEGIN

namespace {

/* The fifteen outputs in NODE_DEFINE order (scene/shader_nodes.cpp:4392-4412). */
struct LightPathOutputs {
  float camera;
  float shadow;
  float diffuse;
  float glossy;
  float singular;
  float reflection;
  float transmission;
  float volume_scatter;
  float ray_length;
  float ray_depth;
  float diffuse_depth;
  float glossy_depth;
  float transparent_depth;
  float transmission_depth;
  float portal_depth;
};

/* The ray length of the hit that the test sets on its ShaderData (shader_data.h:92). */
constexpr float TEST_RAY_LENGTH = 3.5f;

/* Evaluates a program with the fifteen Light Path outputs in slots 20 to 34, for the path state
 * `path` (nullptr for no path), and checks each slot against `want` with exact equality. */
void check_light_path(const PainterlyPathState *path,
                      const LightPathOutputs &want,
                      const char *what)
{
  KernelGlobalsCPU globals = painterly_svm_test_globals();
  const PainterlySvmTestScene scene;
  scene.bind(globals);
  ShaderData sd = scene.surface(globals, 0, 0);
  sd.ray_length = TEST_RAY_LENGTH;

  PainterlySvmTestProgram program;
  const int start = program.size();
  program.set_jump(0, start, start, start);
  const NodeLightPath types[] = {
      NODE_LP_camera,
      NODE_LP_shadow,
      NODE_LP_diffuse,
      NODE_LP_glossy,
      NODE_LP_singular,
      NODE_LP_reflection,
      NODE_LP_transmission,
      NODE_LP_volume_scatter,
      NODE_LP_ray_length,
      NODE_LP_ray_depth,
      NODE_LP_ray_diffuse,
      NODE_LP_ray_glossy,
      NODE_LP_ray_transparent,
      NODE_LP_ray_transmission,
      NODE_LP_ray_portal,
  };
  const float expected[] = {
      want.camera,
      want.shadow,
      want.diffuse,
      want.glossy,
      want.singular,
      want.reflection,
      want.transmission,
      want.volume_scatter,
      want.ray_length,
      want.ray_depth,
      want.diffuse_depth,
      want.glossy_depth,
      want.transparent_depth,
      want.transmission_depth,
      want.portal_depth,
  };
  const char *labels[] = {"camera",
                          "shadow",
                          "diffuse",
                          "glossy",
                          "singular",
                          "reflection",
                          "transmission",
                          "volume",
                          "length",
                          "depth",
                          "diffuse depth",
                          "glossy depth",
                          "transparent depth",
                          "transmission depth",
                          "portal depth"};
  for (int i = 0; i < 15; i++) {
    SVMNodeLightPath node{};
    node.path_type = types[i];
    node.out_offset = SVMStackOffset(20 + i);
    program.add_node(NODE_LIGHT_PATH, node);
    program.check_equal(SVMStackOffset(20 + i), expected[i], std::string(what) + ": " + labels[i]);
  }
  program.add_node(NODE_END);

  globals.svm_nodes.data = program.words().data();
  globals.svm_nodes.width = program.size();
  painterly_svm_trace() = PainterlySvmTrace{};
  const KernelGlobals kg = &globals;
  const PathRayVisibility visibility = path ? path->visibility : PathRayVisibility(0);
  svm_eval_nodes<painterly_svm_test_node_feature_mask, SHADER_TYPE_SURFACE>(
      kg, path, &sd, nullptr, visibility, path ? path->flag : uint32_t(0));
  const PainterlySvmTrace trace = painterly_svm_trace();
  CHECK(program.failed_checks(trace.svm_nodes) == "");
}

/* The outputs at a camera ray's first hit: Is Camera Ray 1, every other flag and depth 0, and the
 * ray length of the hit. */
LightPathOutputs camera_hit()
{
  return LightPathOutputs{1.0f,
                          0.0f,
                          0.0f,
                          0.0f,
                          0.0f,
                          0.0f,
                          0.0f,
                          0.0f,
                          TEST_RAY_LENGTH,
                          0.0f,
                          0.0f,
                          0.0f,
                          0.0f,
                          0.0f,
                          0.0f};
}

}  // namespace

TEST_CASE("light path: depth 0, the camera ray, with no bounce yet")
{
  const PainterlyPathState camera = painterly_path_state_camera();
  check_light_path(&camera, camera_hit(), "camera");
}

TEST_CASE("light path: a lobe that a diffuse bounce sampled")
{
  PainterlyPathState path = painterly_path_state_camera();
  painterly_path_state_next(&path, LOBE_DIFFUSE);
  /* DIFFUSE|REFLECT: Is Diffuse, Is Reflection, Ray Depth 1 and Diffuse Depth 1
   * (path_state.h:176-194, :212-215). The camera bit is gone (the visibility is reset, :148). */
  check_light_path(&path,
                   LightPathOutputs{0, 0, 1, 0, 0, 1, 0, 0, TEST_RAY_LENGTH, 1, 1, 0, 0, 0, 0},
                   "diffuse");
}

TEST_CASE("light path: a mirror bounce is glossy and singular")
{
  PainterlyPathState path = painterly_path_state_camera();
  painterly_path_state_next(&path, LOBE_MIRROR);
  /* REFLECT|SINGULAR: glossy visibility and SINGULAR (path_state.h:219-223), Glossy Depth 1. */
  check_light_path(&path,
                   LightPathOutputs{0, 0, 0, 1, 1, 1, 0, 0, TEST_RAY_LENGTH, 1, 0, 1, 0, 0, 0},
                   "mirror");
}

TEST_CASE("light path: a glass refraction is transmission, glossy and singular")
{
  PainterlyPathState path = painterly_path_state_camera();
  painterly_path_state_next(&path, LOBE_GLASS);
  /* TRANSMIT|SINGULAR: path_state_next gives TRANSMIT visibility (path_state.h:198), and GLOSSY
   * visibility and the SINGULAR flag for the singular label (:219-223). The shader reads the
   * visibility unmasked (shade_surface.h:774-789; path_state_ray_visibility() is for intersection
   * only, intersect_closest.h:362), so Is Glossy Ray, Is Singular Ray and Is Transmission Ray are
   * 1; Ray Depth 1 and Transmission Depth 1. */
  check_light_path(
      &path, LightPathOutputs{0, 0, 0, 1, 1, 0, 1, 0, TEST_RAY_LENGTH, 1, 0, 0, 0, 1, 0}, "glass");
}

TEST_CASE("light path: a transparent hop changes no ray depth, only the transparent depth")
{
  PainterlyPathState path = painterly_path_state_camera();
  painterly_path_state_next(&path, LOBE_TRANSPARENT);
  /* LABEL_TRANSPARENT keeps the previous visibility and flags (path_state.h:118-141): Is Camera
   * Ray stays 1, Ray Depth stays 0, and Transparent Depth is 1. */
  check_light_path(&path,
                   LightPathOutputs{1, 0, 0, 0, 0, 0, 0, 0, TEST_RAY_LENGTH, 0, 0, 0, 1, 0, 0},
                   "transparent");
}

TEST_CASE("light path: camera, diffuse, diffuse gives Ray Depth 1 then 2")
{
  PainterlyPathState path = painterly_path_state_camera();
  painterly_path_state_next(&path, LOBE_DIFFUSE);
  check_light_path(&path,
                   LightPathOutputs{0, 0, 1, 0, 0, 1, 0, 0, TEST_RAY_LENGTH, 1, 1, 0, 0, 0, 0},
                   "first diffuse");
  painterly_path_state_next(&path, LOBE_DIFFUSE);
  check_light_path(&path,
                   LightPathOutputs{0, 0, 1, 0, 0, 1, 0, 0, TEST_RAY_LENGTH, 2, 2, 0, 0, 0, 0},
                   "second diffuse");
}

TEST_CASE("light path: a transparent hop between two diffuse bounces counts apart")
{
  PainterlyPathState path = painterly_path_state_camera();
  painterly_path_state_next(&path, LOBE_DIFFUSE);
  painterly_path_state_next(&path, LOBE_TRANSPARENT);
  check_light_path(&path,
                   LightPathOutputs{0, 0, 1, 0, 0, 1, 0, 0, TEST_RAY_LENGTH, 1, 1, 0, 1, 0, 0},
                   "diffuse then transparent");
  painterly_path_state_next(&path, LOBE_DIFFUSE);
  check_light_path(&path,
                   LightPathOutputs{0, 0, 1, 0, 0, 1, 0, 0, TEST_RAY_LENGTH, 2, 2, 0, 1, 0, 0},
                   "diffuse after transparent");
}

TEST_CASE("light path: Is Shadow Ray and Is Volume Scatter Ray are 0 for every state")
{
  /* Painterly traces no shadow rays and has no volumes (SPEC §6): the outputs are 0 whatever the
   * lobe, because the visibility never holds the shadow or volume bits. */
  PainterlyPathState path = painterly_path_state_camera();
  check_light_path(&path, camera_hit(), "camera shadow");
  painterly_path_state_next(&path, LOBE_MIRROR);
  check_light_path(&path,
                   LightPathOutputs{0, 0, 0, 1, 1, 1, 0, 0, TEST_RAY_LENGTH, 1, 0, 1, 0, 0, 0},
                   "mirror shadow");
}

TEST_CASE("light path: no path (the evaluations that pass nullptr) gives every depth 0")
{
  check_light_path(nullptr,
                   LightPathOutputs{0, 0, 0, 0, 0, 0, 0, 0, TEST_RAY_LENGTH, 0, 0, 0, 0, 0, 0},
                   "no path");
}

CCL_NAMESPACE_END
