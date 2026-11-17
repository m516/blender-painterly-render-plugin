/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* V1X-VECTRANSFORM (node batch 24): the NODE_VECTOR_TRANSFORM SVM case (kernel/svm/svm.h:545-547,
 * kernel/svm/vector_transform.h:16-140).
 *
 * All 27 combinations of Type (point, vector, normal) and Convert From and Convert To (world,
 * object, camera) run on one fixed triangle hit whose object and camera are not the identity. The
 * expected value of each is built from the vendored primitives the case itself calls
 * (transform_point, transform_direction, transform_direction_transposed, normalize,
 * safe_normalize), one conversion at a time through world space: a from-to pair that differs goes
 * from its space to world, then from world to its target. The same space gives the input
 * unchanged, as the case does. Every comparison is exact.
 *
 * The object's transform is fetched from the objects array, so these cases read an array other
 * than svm_nodes; the checks are the stack's values and the fetched svm_nodes words. */

#include "cycles_svm_test_support.h"

#include <doctest/doctest.h>

CCL_NAMESPACE_BEGIN

namespace {

/* The spaces of one scene: the camera's two transforms and the object's two transforms. */
struct Spaces {
  Transform cameratoworld;
  Transform worldtocamera;
  Transform object;
  Transform object_inverse;
};

Spaces make_spaces()
{
  Spaces s;
  s.cameratoworld = transform_translate(make_float3(0.5f, -1.0f, 2.0f)) *
                    transform_rotate(0.6f, normalize(make_float3(1.0f, 2.0f, 3.0f)));
  s.worldtocamera = transform_inverse(s.cameratoworld);
  s.object = transform_translate(make_float3(0.25f, -0.5f, 1.0f)) *
             transform_rotate(0.4f, normalize(make_float3(0.0f, 1.0f, 1.0f)));
  s.object_inverse = transform_inverse(s.object);
  return s;
}

/* The expected value: the input converted to world space, then to the target space. The same
 * conversion as the case, through the same primitives. */
float3 world_of(const Spaces &s,
                const NodeVectorTransformType type,
                const NodeVectorTransformConvertSpace from,
                const float3 in)
{
  if (from == NODE_VECTOR_TRANSFORM_CONVERT_SPACE_WORLD) {
    return in;
  }
  const bool normal = type == NODE_VECTOR_TRANSFORM_TYPE_NORMAL;
  const bool direction = type == NODE_VECTOR_TRANSFORM_TYPE_VECTOR;
  if (from == NODE_VECTOR_TRANSFORM_CONVERT_SPACE_OBJECT) {
    if (normal) {
      return normalize(transform_direction_transposed(&s.object_inverse, in));
    }
    return direction ? transform_direction(&s.object, in) : transform_point(&s.object, in);
  }
  /* From camera. */
  if (normal) {
    return normalize(transform_direction_transposed(&s.worldtocamera, in));
  }
  return direction ? transform_direction(&s.cameratoworld, in) :
                     transform_point(&s.cameratoworld, in);
}

float3 expected_value(const Spaces &s,
                      const NodeVectorTransformType type,
                      const NodeVectorTransformConvertSpace from,
                      const NodeVectorTransformConvertSpace to,
                      const float3 in)
{
  if (from == to) {
    return in;
  }
  const float3 world = world_of(s, type, from, in);
  if (to == NODE_VECTOR_TRANSFORM_CONVERT_SPACE_WORLD) {
    return world;
  }
  const bool normal = type == NODE_VECTOR_TRANSFORM_TYPE_NORMAL;
  const bool direction = type == NODE_VECTOR_TRANSFORM_TYPE_VECTOR;
  if (to == NODE_VECTOR_TRANSFORM_CONVERT_SPACE_OBJECT) {
    if (normal) {
      return safe_normalize(transform_direction_transposed(&s.object, world));
    }
    return direction ? transform_direction(&s.object_inverse, world) :
                       transform_point(&s.object_inverse, world);
  }
  /* To camera. */
  if (normal) {
    return normalize(transform_direction_transposed(&s.cameratoworld, world));
  }
  return direction ? transform_direction(&s.worldtocamera, world) :
                     transform_point(&s.worldtocamera, world);
}

SVMInputFloat3 c3(const float3 v)
{
  return painterly_svm_input_constant3(v.x, v.y, v.z);
}

const char *type_name(const NodeVectorTransformType type)
{
  switch (type) {
    case NODE_VECTOR_TRANSFORM_TYPE_POINT:
      return "point";
    case NODE_VECTOR_TRANSFORM_TYPE_VECTOR:
      return "vector";
    case NODE_VECTOR_TRANSFORM_TYPE_NORMAL:
      return "normal";
  }
  return "?";
}

const char *space_name(const NodeVectorTransformConvertSpace space)
{
  switch (space) {
    case NODE_VECTOR_TRANSFORM_CONVERT_SPACE_WORLD:
      return "world";
    case NODE_VECTOR_TRANSFORM_CONVERT_SPACE_OBJECT:
      return "object";
    case NODE_VECTOR_TRANSFORM_CONVERT_SPACE_CAMERA:
      return "camera";
  }
  return "?";
}

/* One combination: the case's output at stack slot 1 is checked against the expected value. The
 * scene's camera and object are bound through `globals`; sd is on object 0, a triangle hit. */
void check_combination(const Spaces &s,
                       const NodeVectorTransformType type,
                       const NodeVectorTransformConvertSpace from,
                       const NodeVectorTransformConvertSpace to)
{
  const float3 in = make_float3(0.3f, -0.7f, 0.5f);
  const float3 expected = expected_value(s, type, from, to, in);

  KernelObject object{};
  object.tfm = s.object;
  object.itfm = s.object_inverse;
  KernelGlobalsCPU globals = painterly_svm_test_globals();
  globals.data.cam.cameratoworld = s.cameratoworld;
  globals.data.cam.worldtocamera = s.worldtocamera;
  globals.objects.data = &object;
  globals.objects.width = 1;

  PainterlySvmTestProgram program;
  const int start = program.size();
  program.set_jump(0, start, start, start);
  program.add_node(NODE_VECTOR_TRANSFORM,
                   SVMNodeVectorTransform{.transform_type = type,
                                          .convert_from = from,
                                          .convert_to = to,
                                          .vector_in = c3(in),
                                          .vector_out_offset = 1});
  program.check_equal3(1, expected, "vector");
  program.add_node(NODE_END);

  globals.svm_nodes.data = program.words().data();
  globals.svm_nodes.width = program.size();
  ShaderData sd = painterly_svm_test_shader_data(globals, 0);
  sd.P = make_float3(0.5f, 0.5f, 0.0f);
  sd.N = make_float3(0.0f, 0.0f, 1.0f);
  sd.Ng = sd.N;
  sd.type = PRIMITIVE_TRIANGLE;
  sd.object = 0;
  painterly_svm_trace() = PainterlySvmTrace{};
  const KernelGlobals kg = &globals;
  svm_eval_nodes<painterly_svm_test_node_feature_mask, SHADER_TYPE_SURFACE>(
      kg, nullptr, &sd, nullptr, PathRayVisibility(0), uint32_t(0));
  const PainterlySvmTrace trace = painterly_svm_trace();

  INFO("type " << type_name(type) << ", from " << space_name(from) << ", to " << space_name(to));
  CHECK(program.fetched_trace(trace.svm_nodes) == program.expected_trace(0));
  CHECK(program.failed_checks(trace.svm_nodes) == "");
}

}  // namespace

TEST_CASE("cycles svm batch 24: NODE_VECTOR_TRANSFORM, all 27 type and space combinations")
{
  const Spaces s = make_spaces();
  for (const NodeVectorTransformType type : {NODE_VECTOR_TRANSFORM_TYPE_POINT,
                                             NODE_VECTOR_TRANSFORM_TYPE_VECTOR,
                                             NODE_VECTOR_TRANSFORM_TYPE_NORMAL})
  {
    for (const NodeVectorTransformConvertSpace from : {NODE_VECTOR_TRANSFORM_CONVERT_SPACE_WORLD,
                                                       NODE_VECTOR_TRANSFORM_CONVERT_SPACE_OBJECT,
                                                       NODE_VECTOR_TRANSFORM_CONVERT_SPACE_CAMERA})
    {
      for (const NodeVectorTransformConvertSpace to : {NODE_VECTOR_TRANSFORM_CONVERT_SPACE_WORLD,
                                                       NODE_VECTOR_TRANSFORM_CONVERT_SPACE_OBJECT,
                                                       NODE_VECTOR_TRANSFORM_CONVERT_SPACE_CAMERA})
      {
        check_combination(s, type, from, to);
      }
    }
  }
}

TEST_CASE("cycles svm batch 24: the object and camera transforms are not the identity")
{
  /* The scene of the combinations above must make each space differ from the others, or a
   * mutant that swaps two spaces would pass. */
  const Spaces s = make_spaces();
  const float3 p = make_float3(0.3f, -0.7f, 0.5f);
  CHECK(transform_point(&s.object, p) != p);
  CHECK(transform_point(&s.cameratoworld, p) != p);
  CHECK(expected_value(s,
                       NODE_VECTOR_TRANSFORM_TYPE_POINT,
                       NODE_VECTOR_TRANSFORM_CONVERT_SPACE_WORLD,
                       NODE_VECTOR_TRANSFORM_CONVERT_SPACE_OBJECT,
                       p) != expected_value(s,
                                            NODE_VECTOR_TRANSFORM_TYPE_POINT,
                                            NODE_VECTOR_TRANSFORM_CONVERT_SPACE_WORLD,
                                            NODE_VECTOR_TRANSFORM_CONVERT_SPACE_CAMERA,
                                            p));
}

CCL_NAMESPACE_END
