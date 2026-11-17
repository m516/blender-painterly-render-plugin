/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* The sheen LTC table through Painterly's kernel data (the sheen gap E of V1X-SHEENTOON; SPEC §4
 * "Shaped closures"). Cycles' sheen closure (kernel/closure/bsdf_sheen.h:27-60) reads three 32 by
 * 32 grids from kernel_data.tables.sheen_ltc with lookup_table_read_2D
 * (kernel/util/lookup_table.h): transformA at offset, transformB at offset + 1024 and the albedo
 * at offset + 2048. The tables are read at cos(N, wi) along x and at the roughness along y.
 *
 * This test checks that the table reaches the kernel data where the closure reads it, and that the
 * closure's setup and sampler read it as Cycles does:
 * - the uploaded slice at kernel_data.tables.sheen_ltc equals the vendored scene/shader.tables
 *   entries, element for element (exact);
 * - bsdf_sheen_setup, run on Painterly's kernel globals, gives transformA, transformB and albedo
 *   equal to values computed here from the raw vendored table by the operations of
 *   lookup_table_read_2D (exact up to 1e-6 relative), at roughnesses 0.05, 0.3, 0.7, 1 and cos
 *   values from 1 to 0.02;
 * - bsdf_sheen_eval's pdf at several directions equals the formula of bsdf_sheen_eval
 *   (bsdf_sheen.h:72-82) evaluated with those reference transforms;
 * - a missing or mis-offset table fails: the slice check and the value checks are CHECKs, and the
 *   reads require lookup_table to be non-empty. */

#include "cycles_svm_test_support.h"

#include "cycles/shader_node_registry.h"
#include "painterly/scene/svm/shader_manager.h"

#include "graph/node_type.h"
#include "scene/scene.h"
#include "scene/shader.h"
#include "scene/shader_graph.h"
#include "scene/shader_nodes.h"

#include "util/array.h"
#include "util/progress.h"

#include <doctest/doctest.h>

#include <cmath>
#include <cstring>
#include <memory>
#include <vector>

#include "scene/shader.tables"

CCL_NAMESPACE_BEGIN

namespace {

/* The layout of the table: three 32 by 32 grids (bsdf_sheen.h:38-40). */
constexpr int SHEEN_SIZE = 32;
constexpr int SHEEN_GRID = SHEEN_SIZE * SHEEN_SIZE;

/* lookup_table_read (kernel/util/lookup_table.h:14-29), on the raw table `t`, operation by
 * operation. */
float reference_read_1D(const float *t, const float x, const int size)
{
  const float xs = saturatef(x) * (size - 1);
  const int index = min(float_to_int(xs), size - 1);
  const int nindex = min(index + 1, size - 1);
  const float frac = xs - index;
  const float data0 = t[index];
  if (frac == 0.0f) {
    return data0;
  }
  const float data1 = t[nindex];
  return (1.0f - frac) * data0 + frac * data1;
}

/* lookup_table_read_2D (kernel/util/lookup_table.h:31-50) with xsize = ysize = 32, on the raw
 * table `t`: the row `index` is read at x, and the two rows around y are blended. */
float reference_read_2D(const float *t, const float x, const float y)
{
  const float ys = saturatef(y) * (SHEEN_SIZE - 1);
  const int index = min(float_to_int(ys), SHEEN_SIZE - 1);
  const int nindex = min(index + 1, SHEEN_SIZE - 1);
  const float frac = ys - index;
  const float data0 = reference_read_1D(t + SHEEN_SIZE * index, x, SHEEN_SIZE);
  if (frac == 0.0f) {
    return data0;
  }
  const float data1 = reference_read_1D(t + SHEEN_SIZE * nindex, x, SHEEN_SIZE);
  return (1.0f - frac) * data0 + frac * data1;
}

/* Three reference values of the closure at (cos, roughness): transformA, transformB and albedo,
 * each read from its own grid of the vendored table (bsdf_sheen.h:38-40). The roughness is clamped
 * as bsdf_sheen_setup clamps it (bsdf_sheen.h:34). */
struct ReferenceTransform {
  float a, b, albedo;
};

ReferenceTransform reference_transform(const float cos_ni, const float roughness)
{
  const float r = clamp(roughness, 1e-3f, 1.0f);
  return {reference_read_2D(table_sheen_ltc, cos_ni, r),
          reference_read_2D(table_sheen_ltc + SHEEN_GRID, cos_ni, r),
          reference_read_2D(table_sheen_ltc + 2 * SHEEN_GRID, cos_ni, r)};
}

/* A Scene whose shader_manager is a PainterlySvmTestShaderManager (card T6.5), with one diffuse
 * surface, so that device_update_lookup_tables uploads the BSDF tables (as the other shader
 * manager tests do). */
unique_ptr<Scene> make_compiled_scene()
{
  painterly_cycles_shader_node_types();
  unique_ptr<Scene> scene = make_unique<Scene>();
  scene->shader_manager = make_unique<PainterlySvmTestShaderManager>();

  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  const NodeType *type = NodeType::find(ustring("diffuse_bsdf"));
  REQUIRE(type != nullptr);
  ShaderNode *diffuse = graph->create_node(type);
  graph->connect(diffuse->output("BSDF"), graph->output()->input("Surface"));
  unique_ptr<Shader> shader = make_unique<Shader>();
  shader->set_graph(std::move(graph));
  shader->reference();
  scene->shaders.push_back(std::move(shader));

  Progress progress;
  PainterlySvmTestShaderManager &manager = static_cast<PainterlySvmTestShaderManager &>(
      *scene->shader_manager);
  manager.device_update_pre(nullptr, &scene->dscene, scene.get(), progress);
  manager.device_update_post(nullptr, &scene->dscene, scene.get(), progress);
  manager.device_update_lookup_tables(&scene->dscene, scene.get());
  return scene;
}

/* The sheen closure at `wi` (N = +Z), set up by bsdf_sheen_setup on `kg` as the SVM does
 * (svm/closure.h). The globals are kept by the caller, because the closure reads them. */
struct SheenClosure {
  ShaderData sd;
  ccl_private SheenBsdf *bsdf = nullptr;
};

void setup_sheen(KernelGlobals kg, const float3 wi, const float roughness, SheenClosure &out)
{
  out.sd = painterly_svm_test_shader_data(*kg, 0);
  out.sd.flag = 0;
  out.sd.num_closure = 0;
  out.sd.N = make_float3(0.0f, 0.0f, 1.0f);
  out.sd.Ng = out.sd.N;
  out.sd.wi = wi;
  out.sd.type = PRIMITIVE_TRIANGLE;
  out.bsdf = (ccl_private SheenBsdf *)bsdf_alloc(&out.sd, sizeof(SheenBsdf), make_spectrum(1.0f));
  REQUIRE(out.bsdf != nullptr);
  out.bsdf->N = out.sd.N;
  out.bsdf->roughness = roughness;
  out.sd.flag |= bsdf_sheen_setup(kg, &out.sd, out.bsdf);
}

}  // namespace

TEST_CASE("sheen table: the uploaded slice is the vendored table at kernel_data.tables.sheen_ltc")
{
  const unique_ptr<Scene> scene = make_compiled_scene();
  const KernelTables &tables = scene->dscene.data.tables;
  REQUIRE(scene->dscene.lookup_table.size() >=
          size_t(tables.sheen_ltc) + sizeof(table_sheen_ltc) / sizeof(float));
  REQUIRE(scene->dscene.lookup_table.data() != nullptr);
  CHECK(tables.sheen_ltc == 9984);

  const float *uploaded = scene->dscene.lookup_table.data();
  CHECK(std::memcmp(uploaded + tables.sheen_ltc, table_sheen_ltc, sizeof(table_sheen_ltc)) == 0);
}

TEST_CASE(
    "sheen table: bsdf_sheen_setup on Painterly's kernel data reads the table as Cycles does")
{
  const unique_ptr<Scene> scene = make_compiled_scene();
  KernelGlobalsCPU globals = painterly_svm_test_globals();
  PainterlyShaderManager::bind_kernel_globals(scene->dscene, globals);
  REQUIRE(globals.lookup_table.data != nullptr);
  REQUIRE(globals.lookup_table.width == int(scene->dscene.lookup_table.size()));
  REQUIRE(globals.data.tables.sheen_ltc == scene->dscene.data.tables.sheen_ltc);

  const float roughnesses[] = {0.05f, 0.3f, 0.7f, 1.0f};
  const float cosines[] = {1.0f, 0.95f, 0.5f, 0.1f, 0.02f};
  for (const float roughness : roughnesses) {
    for (const float cosine : cosines) {
      const float sin_theta = std::sqrt(1.0f - cosine * cosine);
      const float3 wi = make_float3(sin_theta, 0.0f, cosine);
      SheenClosure closure;
      setup_sheen(&globals, wi, roughness, closure);
      REQUIRE(closure.bsdf != nullptr);

      /* The reference: the same reads on the vendored table. cos(N, wi) = cosine is the x of the
       * read (bsdf_sheen.h:30). */
      const ReferenceTransform ref = reference_transform(cosine, roughness);
      INFO("roughness " << roughness << " cos " << cosine);
      CHECK(std::fabs(closure.bsdf->transformA - ref.a) <=
            1e-6f * std::max(1.0f, std::fabs(ref.a)));
      CHECK(std::fabs(closure.bsdf->transformB - ref.b) <=
            1e-6f * std::max(1.0f, std::fabs(ref.b)));
      /* bsdf_sheen_setup drops the closure when the LTC is invalid (bsdf_sheen.h:43-48): then
       * its type is CLOSURE_NONE_ID and the weight is untouched. Otherwise the weight is scaled
       * by the albedo. */
      const bool dropped = std::fabs(ref.a) < 1e-5f || ref.albedo < 1e-5f;
      if (dropped) {
        CHECK(closure.bsdf->type == CLOSURE_NONE_ID);
      }
      else {
        CHECK(closure.bsdf->type == CLOSURE_BSDF_SHEEN_ID);
        CHECK(closure.bsdf->weight.x == doctest::Approx(ref.albedo).epsilon(1e-6));
      }
    }
  }
}

TEST_CASE(
    "sheen table: bsdf_sheen_eval's pdf is the formula of bsdf_sheen.h on the reference transform")
{
  const unique_ptr<Scene> scene = make_compiled_scene();
  KernelGlobalsCPU globals = painterly_svm_test_globals();
  PainterlyShaderManager::bind_kernel_globals(scene->dscene, globals);

  const float roughnesses[] = {0.3f, 0.7f};
  const float cosines[] = {0.95f, 0.5f, 0.1f};
  const float3 directions[] = {
      make_float3(0.0f, 0.0f, 1.0f),
      make_float3(0.3f, -0.2f, 0.9f),
      make_float3(-0.6f, 0.4f, 0.5f),
  };
  for (const float roughness : roughnesses) {
    for (const float cosine : cosines) {
      const float sin_theta = std::sqrt(1.0f - cosine * cosine);
      SheenClosure closure;
      setup_sheen(&globals, make_float3(sin_theta, 0.0f, cosine), roughness, closure);
      REQUIRE(closure.bsdf != nullptr);
      const ReferenceTransform ref = reference_transform(cosine, roughness);

      for (const float3 &dir : directions) {
        const float3 wo = normalize(dir);
        /* to_local (kernel/util/...): the components of wo along T, B and N. */
        const float x = dot(wo, closure.bsdf->T);
        const float y = dot(wo, closure.bsdf->B);
        const float z = dot(wo, closure.bsdf->N);
        const float len_sqr = sqr(ref.a * x + ref.b * z) + sqr(ref.a * y) + sqr(z);
        const float expected = M_1_PI_F * fmaxf(z, 0.0f) * sqr(ref.a / len_sqr);

        float pdf = -1.0f;
        (void)bsdf_sheen_eval(
            (const ccl_private ShaderClosure *)closure.bsdf, closure.sd.wi, wo, &pdf);
        INFO("roughness " << roughness << " cos " << cosine);
        CHECK(std::fabs(pdf - expected) <= 1e-5f * std::max(1.0f, std::fabs(expected)));
      }
    }
  }
}

CCL_NAMESPACE_END
