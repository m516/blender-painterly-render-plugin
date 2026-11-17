/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* V1X-VOLUMEPASS (SPEC §6, "Blender extras", D6): a volume-only shader is a volume boundary. The
 * closure collector maps a shader with SD_HAS_ONLY_VOLUME to one transparent lobe of weight 1 and
 * no emission, as Cycles skips the surface shader and passes the ray through
 * (scene/shader.cpp:656-658, kernel/integrator/shade_surface.h:637-648, :779). A shader without
 * the flag is collected as before: no closure is one black diffuse lobe. Every value is exact
 * (dyadic colours, integer weights). */

#include "cycles_svm_test_support.h"

#include "painterly/kernel/svm/collect.h"

#include <doctest/doctest.h>

CCL_NAMESPACE_BEGIN

namespace {

/* A copy of the lobe fields that the checks compare. */
bool is_one_transparent_lobe(const PainterlySvmMaterial &material)
{
  return material.num_lobes == 1 && material.lobes[0].kind == LOBE_TRANSPARENT &&
         material.lobes[0].weight.x == 1.0 && material.lobes[0].weight.y == 1.0 &&
         material.lobes[0].weight.z == 1.0 && material.lobes[0].ior == 0.0;
}

bool has_zero_emission(const PainterlySvmMaterial &material)
{
  return material.emission.x == 0.0 && material.emission.y == 0.0 && material.emission.z == 0.0;
}

}  // namespace

TEST_CASE("volume only: a SD_HAS_ONLY_VOLUME shader is one transparent lobe of weight 1 (D6)")
{
  KernelGlobalsCPU globals = painterly_svm_test_globals();
  ShaderData sd = painterly_svm_test_shader_data(globals, 0);
  sd.flag = SD_HAS_ONLY_VOLUME;
  PainterlySvmMaterial material;
  painterly_svm_collect(&sd, &material);
  CHECK(is_one_transparent_lobe(material));
  CHECK(has_zero_emission(material));
  CHECK(material.num_dropped == 0);
}

TEST_CASE("volume only: the flag wins over a closure and an emission (the surface is not shaded)")
{
  KernelGlobalsCPU globals = painterly_svm_test_globals();
  ShaderData sd = painterly_svm_test_shader_data(globals, 0);
  sd.flag = SD_HAS_ONLY_VOLUME | SD_EMISSION;
  sd.closure_emission_background = make_float3(1.0f, 2.0f, 3.0f);
  closure_alloc(
      &sd, sizeof(ShaderClosure), CLOSURE_BSDF_DIFFUSE_ID, make_float3(0.5f, 0.25f, 0.125f));
  PainterlySvmMaterial material;
  painterly_svm_collect(&sd, &material);
  CHECK(is_one_transparent_lobe(material));
  CHECK(has_zero_emission(material));
}

TEST_CASE("volume only: without the flag, no closure is one black diffuse lobe, as before")
{
  KernelGlobalsCPU globals = painterly_svm_test_globals();
  ShaderData sd = painterly_svm_test_shader_data(globals, 0);
  sd.flag = 0;
  PainterlySvmMaterial material;
  painterly_svm_collect(&sd, &material);
  CHECK(material.num_lobes == 1);
  CHECK(material.lobes[0].kind == LOBE_DIFFUSE);
  CHECK(material.lobes[0].weight.x == 0.0);
  CHECK(material.lobes[0].weight.y == 0.0);
  CHECK(material.lobes[0].weight.z == 0.0);
}

TEST_CASE("volume only: without the flag, a diffuse closure keeps its diffuse lobe")
{
  KernelGlobalsCPU globals = painterly_svm_test_globals();
  ShaderData sd = painterly_svm_test_shader_data(globals, 0);
  sd.flag = 0;
  closure_alloc(
      &sd, sizeof(ShaderClosure), CLOSURE_BSDF_DIFFUSE_ID, make_float3(0.5f, 0.25f, 0.125f));
  PainterlySvmMaterial material;
  painterly_svm_collect(&sd, &material);
  CHECK(material.num_lobes == 1);
  CHECK(material.lobes[0].kind == LOBE_DIFFUSE);
  CHECK(material.lobes[0].weight.x == 0.5);
  CHECK(material.lobes[0].weight.y == 0.25);
  CHECK(material.lobes[0].weight.z == 0.125);
}

CCL_NAMESPACE_END
