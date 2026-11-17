/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* The back-face convention of the SVM (V1X-BACKFACE, SPEC §6 "Back faces", ruling R3). On a
 * triangle hit with dot(Ng, wi) < 0, painterly_svm_shader_setup() sets SD_BACKFACING and negates N
 * and Ng, as Cycles does (kernel/geom/shader_data.h:116-121). Analytic hits never do. The lobes
 * keep their convention: the glass lobe takes the authored IOR, which the collector recovers from
 * the IOR the SVM inverts on a back face (painterly/kernel/svm/collect.h;
 * kernel/svm/closure.h:816).
 *
 * The scene is the quad of test_svm_shader_data.cpp, translated by (1, 2, 4). Triangle 1 has the
 * world corners (2, 3, 4), (2, 2, 4), (1, 3, 4) and Ng = (0, 0, -1). A ray from z = 8 along -z
 * reaches it from the +z side: wi = (0, 0, 1), dot(Ng, wi) = -1, a back face. A ray from z = 0
 * along +z is a front face. Every expected value is exact, except the documented IOR round trip.
 */

#include <doctest/doctest.h>

#include <cmath>
#include <cstdio>
#include <vector>

#include "cycles_svm_test_scene.h"

#include "painterly/kernel/svm/collect.h"
#include "painterly/kernel/svm/shader_data.h"
#include "painterly/scene/device_scene.h"
#include "painterly/scene/scene.h"
#include "painterly/util/math_double3.h"

CCL_NAMESPACE_BEGIN

namespace {

const std::vector<float> QUAD_VERTICES = {
    0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 1.0f, 1.0f, 0.0f};
const std::vector<uint32_t> QUAD_TRIANGLES = {0, 1, 2, 3, 1, 2};
/* object_to_world: the translation (1, 2, 4), row-major 3x4. */
const float TRANSLATE_1_2_4[12] = {
    1.0f, 0.0f, 0.0f, 1.0f, 0.0f, 1.0f, 0.0f, 2.0f, 0.0f, 0.0f, 1.0f, 4.0f};
const double3 TRANSLATION_1_2_4 = make_double3(1.0, 2.0, 4.0);

KernelPainterlyLobe diffuse_lobe()
{
  KernelPainterlyLobe lobe{};
  lobe.kind = LOBE_DIFFUSE;
  lobe.weight = make_double3(1.0);
  return lobe;
}

/* The painterly globals of `ds` with its Cycles globals replaced by a copy whose shader table
 * holds one shader with `flags` (as test_svm_shader_data.cpp's globals_with_shader). */
PainterlyGlobalsCPU globals_with_shader(const PainterlyDeviceScene &ds,
                                        KernelGlobalsCPU &cycles,
                                        KernelShader &shader,
                                        const int flags)
{
  cycles = ds.cycles_globals();
  shader = KernelShader{};
  shader.flags = flags;
  cycles.shaders.data = &shader;
  cycles.shaders.width = 1;
  PainterlyGlobalsCPU view = ds.globals();
  view.cycles = &cycles;
  return view;
}

/* The world corners of triangle 1 (vertices 3, 1, 2): (2, 3, 4), (2, 2, 4), (1, 3, 4). Their
 * geometric normal (c1 - c0) x (c2 - c0) is (0, 0, -1). */
double3 quad_ng()
{
  const double3 c0 = make_double3(2.0, 3.0, 4.0);
  const double3 c1 = make_double3(2.0, 2.0, 4.0);
  const double3 c2 = make_double3(1.0, 3.0, 4.0);
  return cross(c1 - c0, c2 - c0);
}

/* The hit on triangle 1 at (u, v) = (0.25, 0.5): the object point (0.5, 0.75, 0), so the world
 * point is (1.5, 2.75, 4) for every ray below, which all have t = 4. */
PainterlyIntersection quad_hit()
{
  PainterlyIntersection isect;
  isect.t = 4.0;
  isect.kind = HIT_TRIANGLE;
  isect.index = 0;
  isect.prim = 1;
  isect.u = 0.25f;
  isect.v = 0.5f;
  isect.Ng = quad_ng();
  return isect;
}

/* A scene of the quad, one object, and its device arrays. */
struct QuadScene {
  PainterlyScene scene;
  PainterlyDeviceScene ds;
  QuadScene()
  {
    const int material = scene.add_material({diffuse_lobe()}, make_double3(0.0));
    const int mesh = scene.add_mesh(
        QUAD_VERTICES, QUAD_TRIANGLES, {material, material}, {}, {}, {});
    scene.add_object(mesh, TRANSLATE_1_2_4, -1);
    scene.device_update(ds);
  }
};

/* Fresnel's reference: fresnel_dielectric_cos() (kernel/closure/bsdf_util.h:111-124), operation by
 * operation, as test_cycles_svm_batch_18.cpp writes it. */
float fresnel_reference(const float cosi_in, const float eta_in)
{
  volatile float copy_cos = cosi_in;
  volatile float copy_eta = eta_in;
  const float cosi = copy_cos;
  const float eta = copy_eta;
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

TEST_CASE("painterly backface: a front-face triangle hit keeps the authored normal and flag")
{
  QuadScene quad;
  KernelGlobalsCPU cycles;
  KernelShader shader;
  const PainterlyGlobalsCPU globals = globals_with_shader(quad.ds, cycles, shader, SD_BSDF);

  /* The ray from z = 0 along +z: wi = (0, 0, -1), dot(Ng, wi) = +1, a front face. The values are
   * those of main's setup, which set N = Ng = normalize(Ng) with no flag (the table below). */
  const PainterlyRay ray{make_double3(1.5, 2.75, 0.0), make_double3(0.0, 0.0, 1.0)};
  const PainterlyIntersection isect = quad_hit();
  ShaderData sd = {};
  painterly_svm_shader_setup(&globals, ray, isect, 0, &sd);

  CHECK(sd.wi.z == -1.0f);
  CHECK(sd.N.x == 0.0f);
  CHECK(sd.N.y == 0.0f);
  CHECK(sd.N.z == -1.0f);
  CHECK(sd.Ng.x == 0.0f);
  CHECK(sd.Ng.y == 0.0f);
  CHECK(sd.Ng.z == -1.0f);
  CHECK(sd.flag == SD_BSDF);
  CHECK((sd.flag & SD_BACKFACING) == 0);
}

TEST_CASE("painterly backface: a back-face triangle hit sets SD_BACKFACING and negates N and Ng")
{
  QuadScene quad;
  KernelGlobalsCPU cycles;
  KernelShader shader;
  const PainterlyGlobalsCPU globals = globals_with_shader(quad.ds, cycles, shader, SD_BSDF);

  /* The same hit from z = 8 along -z: wi = (0, 0, 1), dot(Ng, wi) = -1 < 0. */
  const PainterlyRay ray{make_double3(1.5, 2.75, 8.0), make_double3(0.0, 0.0, -1.0)};
  const PainterlyIntersection isect = quad_hit();
  ShaderData sd = {};
  painterly_svm_shader_setup(&globals, ray, isect, 0, &sd);

  CHECK(sd.wi.z == 1.0f);
  CHECK(sd.N.x == 0.0f);
  CHECK(sd.N.y == 0.0f);
  CHECK(sd.N.z == 1.0f);
  CHECK(sd.Ng.x == 0.0f);
  CHECK(sd.Ng.y == 0.0f);
  CHECK(sd.Ng.z == 1.0f);
  CHECK(sd.flag == (SD_BSDF | SD_BACKFACING));
  /* The SVM sees the same N it would see from the front, negated: N_back = -N_front bit for bit.
   */
  CHECK(sd.N.z == -float(normalize(quad_ng()).z));
}

TEST_CASE("painterly backface: Fresnel on a back face uses the flipped N and the inverted IOR")
{
  QuadScene quad;
  KernelGlobalsCPU cycles;
  KernelShader shader;
  const PainterlyGlobalsCPU globals = globals_with_shader(quad.ds, cycles, shader, SD_BSDF);

  /* A slanted ray, so that cos = dot(N, wi) is not 1: o = (3.5, 2.75, 8) and d = (-0.5, 0, -1)
   * give P = o + 4 d = (1.5, 2.75, 4), the same hit, from the +z side: a back face. */
  const PainterlyRay ray{make_double3(3.5, 2.75, 8.0), make_double3(-0.5, 0.0, -1.0)};
  const PainterlyIntersection isect = quad_hit();
  ShaderData sd = {};
  painterly_svm_shader_setup(&globals, ray, isect, 0, &sd);
  CHECK(sd.flag == (SD_BSDF | SD_BACKFACING));

  /* NODE_FRESNEL with IOR 1.45 and an unlinked Normal (sd->N), in the vendored SVM. The cosine
   * is dot(sd->N, sd->wi) read from the ShaderData the setup wrote, and eta is the inverse IOR on
   * a back face (kernel/svm/fresnel.h). */
  PainterlySvmTestProgram program;
  const int start = program.size();
  program.set_jump(0, start, start, start);
  program.add_node(NODE_FRESNEL,
                   SVMNodeFresnel{.ior = painterly_svm_input_constant(1.45f),
                                  .normal_offset = SVM_STACK_INVALID,
                                  .out_offset = 20});
  const float cosi = dot(sd.N, sd.wi);
  CHECK(cosi > 0.0f);
  program.check_equal(20, fresnel_reference(cosi, 1.0f / 1.45f), "Fac back, flipped N");
  program.add_node(NODE_END);
  const PainterlySvmTrace trace = painterly_svm_test_run_shader_data(cycles, program, sd);
  CHECK(program.fetched_trace(trace.svm_nodes) == program.expected_trace(0));
  CHECK(program.failed_checks(trace.svm_nodes) == "");
}

TEST_CASE("painterly backface: Layer Weight on a back face uses the flipped N and the flag")
{
  QuadScene quad;
  KernelGlobalsCPU cycles;
  KernelShader shader;
  const PainterlyGlobalsCPU globals = globals_with_shader(quad.ds, cycles, shader, SD_BSDF);

  /* The same slanted back-face hit as the Fresnel case above. */
  const PainterlyRay ray{make_double3(3.5, 2.75, 8.0), make_double3(-0.5, 0.0, -1.0)};
  const PainterlyIntersection isect = quad_hit();
  ShaderData sd = {};
  painterly_svm_shader_setup(&globals, ray, isect, 0, &sd);
  CHECK(sd.flag == (SD_BSDF | SD_BACKFACING));
  const float cosi = dot(sd.N, sd.wi);
  CHECK(cosi > 0.0f);

  /* Layer Weight Fresnel (fresnel.h): eta = max(1 - blend, 1e-5), not inverted on a back face.
   * Facing (fresnel.h): 1 - |dot(wi, N)| at blend 0.5, where no powf is taken. */
  PainterlySvmTestProgram program;
  const int start = program.size();
  program.set_jump(0, start, start, start);
  program.add_node(NODE_LAYER_WEIGHT,
                   SVMNodeLayerWeight{.weight_type = NODE_LAYER_WEIGHT_FRESNEL,
                                      .blend = painterly_svm_input_constant(0.2f),
                                      .normal_offset = SVM_STACK_INVALID,
                                      .out_offset = 20});
  program.check_equal(20, fresnel_reference(cosi, fmaxf(1.0f - 0.2f, 1e-5f)), "LW Fresnel back");
  program.add_node(NODE_LAYER_WEIGHT,
                   SVMNodeLayerWeight{.weight_type = NODE_LAYER_WEIGHT_FACING,
                                      .blend = painterly_svm_input_constant(0.5f),
                                      .normal_offset = SVM_STACK_INVALID,
                                      .out_offset = 21});
  program.check_equal(21, 1.0f - fabsf(cosi), "LW Facing back");
  program.add_node(NODE_END);
  const PainterlySvmTrace trace = painterly_svm_test_run_shader_data(cycles, program, sd);
  CHECK(program.fetched_trace(trace.svm_nodes) == program.expected_trace(0));
  CHECK(program.failed_checks(trace.svm_nodes) == "");
}

TEST_CASE("painterly backface: the glass lobe takes the authored IOR on a back face")
{
  QuadScene quad;
  KernelGlobalsCPU cycles;
  KernelShader shader;
  const PainterlyGlobalsCPU globals = globals_with_shader(quad.ds, cycles, shader, SD_BSDF);

  /* The back-face hit of the second case, and a glass closure as the SVM leaves it on a back face:
   * the IOR inverted in float (kernel/svm/closure.h:816). The collector maps it to LOBE_GLASS with
   * the authored IOR eta = 1.45f, to within one float rounding. */
  const PainterlyRay ray{make_double3(1.5, 2.75, 8.0), make_double3(0.0, 0.0, -1.0)};
  const PainterlyIntersection isect = quad_hit();
  ShaderData sd = {};
  painterly_svm_shader_setup(&globals, ray, isect, 0, &sd);
  CHECK(sd.flag == (SD_BSDF | SD_BACKFACING));

  const float eta = 1.45f;
  ccl_private MicrofacetBsdf *bsdf = (ccl_private MicrofacetBsdf *)bsdf_alloc(
      &sd, sizeof(MicrofacetBsdf), one_spectrum());
  REQUIRE(bsdf != nullptr);
  bsdf->type = CLOSURE_BSDF_MICROFACET_GGX_GLASS_ID;
  bsdf->fresnel_type = MicrofacetFresnel::NONE;
  bsdf->fresnel = nullptr;
  bsdf->ior = 1.0f / eta; /* what the SVM stores on a back face (closure.h:816) */

  PainterlySvmMaterial material;
  painterly_svm_collect(&sd, &material);
  REQUIRE(material.num_lobes == 1);
  CHECK(material.lobes[0].kind == LOBE_GLASS);
  const double authored = double(eta);
  CHECK(std::fabs(material.lobes[0].ior - authored) / authored <= 0x1p-23);
}

TEST_CASE("painterly backface: the glass lobe's IOR round trip over 1000 IORs")
{
  QuadScene quad;
  KernelGlobalsCPU cycles;
  KernelShader shader;
  const PainterlyGlobalsCPU globals = globals_with_shader(quad.ds, cycles, shader, SD_BSDF);
  const PainterlyRay ray{make_double3(1.5, 2.75, 8.0), make_double3(0.0, 0.0, -1.0)};
  const PainterlyIntersection isect = quad_hit();

  /* The collector's back-face IOR: the SVM stores 1.0f / f (closure.h:816) and the collector
   * recovers the authored float through painterly_svm_authored_ior() (collect.h). Each IOR is
   * checked on the same back-face ShaderData the setup wrote. */
  auto collect_back_ior = [&](const float eta) -> double {
    ShaderData sd = {};
    painterly_svm_shader_setup(&globals, ray, isect, 0, &sd);
    REQUIRE((sd.flag & SD_BACKFACING) != 0);
    ccl_private MicrofacetBsdf *bsdf = (ccl_private MicrofacetBsdf *)bsdf_alloc(
        &sd, sizeof(MicrofacetBsdf), one_spectrum());
    REQUIRE(bsdf != nullptr);
    bsdf->type = CLOSURE_BSDF_MICROFACET_GGX_GLASS_ID;
    bsdf->fresnel_type = MicrofacetFresnel::NONE;
    bsdf->fresnel = nullptr;
    bsdf->ior = 1.0f / eta;
    PainterlySvmMaterial material;
    painterly_svm_collect(&sd, &material);
    REQUIRE(material.num_lobes == 1);
    return material.lobes[0].ior;
  };

  /* Named IORs must come back exactly: the authored float, as double. */
  const float named[6] = {1.5f, 1.45f, 1.33f, 1.7f, 2.0f, 2.4f};
  for (const float eta : named) {
    CHECK(collect_back_ior(eta) == double(eta));
  }

  /* 1000 IORs equally spaced in [1.01, 3]: ior_i = 1.01 + (3 - 1.01) i / 999 in double, then
   * rounded to float. The bound per IOR is one float ulp of the authored value: the stored float
   * 1.0f / eta is rounded once, and painterly_svm_authored_ior() searches the neighbours of the
   * rounded quotient for the one whose inverse is the stored float. A few IORs have no such
   * neighbour (1.0f / c is not injective there), and for those the result is the nearest float.
   * The count of inexact IORs and the worst relative difference are printed. */
  int inexact = 0;
  double worst = 0.0;
  for (int i = 0; i < 1000; i++) {
    const float eta = float(1.01 + (3.0 - 1.01) * double(i) / 999.0);
    const double result = collect_back_ior(eta);
    const double authored = double(eta);
    const double ulp = std::nextafter(eta, INFINITY) - double(eta);
    CHECK(std::fabs(result - authored) <= ulp);
    if (result != authored) {
      inexact++;
      const double difference = std::fabs(result - authored) / authored;
      if (difference > worst) {
        worst = difference;
      }
    }
  }
  std::printf(
      "backface: IOR round trip over 1000 IORs in [1.01, 3]: %d not exactly restored, "
      "worst relative difference %.17g (one-ulp bound per IOR)\n",
      inexact,
      worst);
  MESSAGE("non-exact IOR count over 1000: " << inexact << ", worst relative " << worst);
}

TEST_CASE("painterly backface: a front-face glass closure keeps its IOR bit for bit")
{
  QuadScene quad;
  KernelGlobalsCPU cycles;
  KernelShader shader;
  const PainterlyGlobalsCPU globals = globals_with_shader(quad.ds, cycles, shader, SD_BSDF);
  const PainterlyRay ray{make_double3(1.5, 2.75, 0.0), make_double3(0.0, 0.0, 1.0)};
  const PainterlyIntersection isect = quad_hit();
  ShaderData sd = {};
  painterly_svm_shader_setup(&globals, ray, isect, 0, &sd);
  CHECK((sd.flag & SD_BACKFACING) == 0);

  const float eta = 1.45f;
  ccl_private MicrofacetBsdf *bsdf = (ccl_private MicrofacetBsdf *)bsdf_alloc(
      &sd, sizeof(MicrofacetBsdf), one_spectrum());
  REQUIRE(bsdf != nullptr);
  bsdf->type = CLOSURE_BSDF_MICROFACET_GGX_GLASS_ID;
  bsdf->fresnel_type = MicrofacetFresnel::NONE;
  bsdf->fresnel = nullptr;
  bsdf->ior = eta;

  PainterlySvmMaterial material;
  painterly_svm_collect(&sd, &material);
  REQUIRE(material.num_lobes == 1);
  CHECK(material.lobes[0].ior == double(eta));
}

CCL_NAMESPACE_END
