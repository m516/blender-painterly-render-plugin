/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* V1X-N25 (node batch 25): the two SVM cases this batch adds, NODE_WIREFRAME and
 * NODE_PARTICLE_INFO (kernel/svm/svm.h:402-405, :547-550). Wireframe reads the triangle's vertices
 * through the objects, tri_vindex and tri_verts arrays (kernel/geom/triangle.h:100-110) and the
 * object transform (kernel/geom/object.h:134-150); Particle Info reads the object's particle_index
 * and the particles array (kernel/svm/geometry.h:129-185).
 *
 * Every expected value is either a literal or the vendored function the case calls (wireframe()
 * of kernel/svm/wireframe.h, hash_uint2_to_float of util/hash.h), evaluated on the same inputs.
 * Every comparison is exact. The arrays of the scene are written here, not taken from
 * PainterlyDeviceScene: the device scene's particles array (one zeroed entry) is checked by
 * test_svm_shader_data.cpp. */

#include "cycles_svm_test_scene.h"

#include <doctest/doctest.h>

CCL_NAMESPACE_BEGIN

namespace {

SVMInputFloat c(const float x)
{
  return painterly_svm_input_constant(x);
}

PainterlySvmTestProgram new_program()
{
  PainterlySvmTestProgram program;
  const int start = program.size();
  program.set_jump(0, start, start, start);
  return program;
}

/* The scene of cycles_svm_test_scene.h with a tri_verts array: triangle 0 of object 0 is
 * (0, 0, 0), (2, 0, 0), (0, 2, 0) in object space; object 1 is translated by (1, 2, 4), so its
 * triangle 0 is at (1, 2, 4), (3, 2, 4), (1, 4, 4) in world space. The vertices are not baked:
 * object_flag is 0 (device_scene.cpp: an instance keeps object space), so the wireframe transforms
 * them by the object's tfm. */
struct WireframeScene {
  PainterlySvmTestScene scene;
  packed_float3 tri_verts[4];
  KernelParticle particles[1] = {};

  WireframeScene()
  {
    tri_verts[0] = packed_float3(make_float3(0.0f, 0.0f, 0.0f));
    tri_verts[1] = packed_float3(make_float3(2.0f, 0.0f, 0.0f));
    tri_verts[2] = packed_float3(make_float3(0.0f, 2.0f, 0.0f));
    tri_verts[3] = packed_float3(make_float3(0.0f, 0.0f, 2.0f));
  }

  void bind(KernelGlobalsCPU &globals)
  {
    scene.bind(globals);
    globals.tri_verts.data = tri_verts;
    globals.tri_verts.width = 4;
    /* The particles array holds the dummy particle, zeroed (scene/particles.cpp:49-57). */
    globals.particles.data = particles;
    globals.particles.width = 1;
  }
};

/* Appends NODE_END and runs the program on `sd`, then checks its fetch trace of svm_nodes and its
 * in-VM checks. The other kernel arrays are read by the cases themselves, so they are not counted.
 */
void run_surface(KernelGlobalsCPU &globals, PainterlySvmTestProgram &program, ShaderData &sd)
{
  program.add_node(NODE_END);
  const PainterlySvmTrace trace = painterly_svm_test_run_shader_data(globals, program, sd);
  CHECK(program.fetched_trace(trace.svm_nodes) == program.expected_trace(0));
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

TEST_CASE("cycles svm batch 25: NODE_WIREFRAME is the vendored wireframe() at five hit points")
{
  KernelGlobalsCPU globals = painterly_svm_test_globals();
  WireframeScene fixture;
  fixture.bind(globals);
  /* The Size of the node, and the hit points: on an edge, near an edge, interior, and on the
   * translated object 1 near its edge (world space (2, 2.2, 4) is 0.2 from the edge that runs from
   * (1, 2, 4) to (3, 2, 4) in object space, and 2.2 from that edge's line in object space). */
  const float size = 0.5f;
  struct Hit {
    int object;
    float3 P;
    float expected;
    const char *label;
  };
  const Hit hits[] = {
      {0, make_float3(1.0f, 0.0f, 0.0f), 1.0f, "on an edge"},
      {0, make_float3(1.0f, 0.2f, 0.0f), 1.0f, "near an edge"},
      {0, make_float3(0.5f, 0.5f, 0.0f), 0.0f, "interior"},
      {0, make_float3(0.3f, 0.5f, 0.0f), 0.0f, "interior near the x edge"},
      {1, make_float3(2.0f, 2.2f, 4.0f), 1.0f, "object 1 near an edge"},
  };
  for (const Hit &hit : hits) {
    for (const int pixel_size : {0, 1}) {
      ShaderData sd = fixture.scene.surface(globals, hit.object, 0);
      sd.P = hit.P;
      /* A compact dP of 0.25 (the ray differentials of a hit, shader_data.h:54-58), with the
       * shading normal of surface() as Ng. Pixel Size reads it; the other mode ignores it. */
      sd.dP = 0.25f;

      /* The vendored function on the same inputs (kernel/svm/wireframe.h:22-80). */
      ShaderData expected_sd = sd;
      float3 expected_P = hit.P;
      const differential3 dP = differential_from_compact(expected_sd.Ng, expected_sd.dP);
      const float vendored = wireframe(&globals, &expected_sd, dP, size, pixel_size, &expected_P);
      /* The literal expectation is the non-pixel mode's; Pixel Size's footprint is the vendored
       * value alone. */
      if (pixel_size == 0) {
        CHECK(vendored == hit.expected);
      }

      PainterlySvmTestProgram program = new_program();
      program.add_node(NODE_WIREFRAME,
                       SVMNodeWireframe{.in_size = c(size),
                                        .bump_filter_width = 0.0f,
                                        .use_pixel_size = uint8_t(pixel_size),
                                        .bump_offset = NODE_BUMP_OFFSET_CENTER,
                                        .out_fac_offset = 1});
      program.check_equal(
          1, vendored, std::string(hit.label) + " pixel size " + std::to_string(pixel_size));
      run_surface(globals, program, sd);
    }
  }
}

TEST_CASE("cycles svm batch 25: NODE_PARTICLE_INFO on a mesh hit reads the dummy particle")
{
  KernelGlobalsCPU globals = painterly_svm_test_globals();
  WireframeScene fixture;
  fixture.bind(globals);
  /* The eight outputs of the node (scene/shader_nodes.cpp:4730-4747), each stored into its own
   * slot. The dummy particle is all zero, and Random is hash_uint2_to_float(index 0, 0), so it is
   * not zero (geometry.h:141-145). */
  for (const int object : {0, 1}) {
    ShaderData sd = fixture.scene.surface(globals, object, 0);
    PainterlySvmTestProgram program = new_program();
    SVMStackOffset slot = 1;
    const NodeParticleInfo infos[] = {
        NODE_INFO_PAR_INDEX,
        NODE_INFO_PAR_RANDOM,
        NODE_INFO_PAR_AGE,
        NODE_INFO_PAR_LIFETIME,
        NODE_INFO_PAR_LOCATION,
        NODE_INFO_PAR_SIZE,
        NODE_INFO_PAR_VELOCITY,
        NODE_INFO_PAR_ANGULAR_VELOCITY,
    };
    for (const NodeParticleInfo info : infos) {
      const bool is_vector = info == NODE_INFO_PAR_LOCATION || info == NODE_INFO_PAR_VELOCITY ||
                             info == NODE_INFO_PAR_ANGULAR_VELOCITY;
      if (is_vector) {
        fill3(program, slot);
      }
      else {
        fill(program, slot);
      }
      program.add_node(NODE_PARTICLE_INFO,
                       SVMNodeParticleInfo{.info_type = info, .out_offset = slot});
      slot = SVMStackOffset(slot + (is_vector ? 3 : 1));
    }
    /* The checks, in the same slot order. */
    program.check_equal(1, 0.0f, "index");
    program.check_equal(2, hash_uint2_to_float(0u, 0u), "random");
    program.check_equal(3, 0.0f, "age");
    program.check_equal(4, 0.0f, "lifetime");
    program.check_equal3(5, zero_float3(), "location");
    program.check_equal(8, 0.0f, "size");
    program.check_equal3(9, zero_float3(), "velocity");
    program.check_equal3(12, zero_float3(), "angular velocity");
    run_surface(globals, program, sd);
  }
}

CCL_NAMESPACE_END
