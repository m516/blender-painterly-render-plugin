/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

// B1: the empty Cycles KernelGlobalsCPU that PainterlyDeviceScene owns, and the pointer to it that
// PainterlyGlobalsCPU carries (BRIEF.md section 2, "B1"; docs/audits/TQ.4.md F3).

#include "painterly/scene/device_scene.h"
#include "painterly/scene/scene.h"

#include <doctest/doctest.h>

#include <cstring>

CCL_NAMESPACE_BEGIN

namespace {

/* True when the globals are bound empty: every array of kernel/data_arrays.h with width 0 and no
 * data. With skip_particles, the particles array is left out: device_update binds the one zeroed
 * dummy particle there (V1X-N25; scene/particles.cpp:49-57), which the caller checks itself. */
void check_arrays_are_empty(const KernelGlobalsCPU &cycles, const bool skip_particles = false)
{
#define KERNEL_DATA_ARRAY(type, name) \
  if (!(skip_particles && std::strcmp(#name, "particles") == 0)) { \
    CHECK(cycles.name.width == 0); \
    CHECK(cycles.name.data == nullptr); \
  }
#define KERNEL_DATA_ARRAY_WRITABLE(type, name) KERNEL_DATA_ARRAY(type, name)
#include "kernel/data_arrays.h"
}

}  // namespace

TEST_CASE("cycles kernel globals: a fresh device scene is bound empty")
{
  PainterlyDeviceScene ds;
  const PainterlyGlobalsCPU globals = ds.globals();

  CHECK(globals.cycles == &ds.cycles_globals());
  CHECK(ds.cycles_globals().data.max_closures == MAX_CLOSURE);
  check_arrays_are_empty(ds.cycles_globals());
}

TEST_CASE("cycles kernel globals: a device-updated scene keeps the binding")
{
  PainterlyScene scene;
  KernelPainterlyLobe lobe{};
  lobe.kind = LOBE_DIFFUSE;
  lobe.weight = make_double3(1.0);
  const int material = scene.add_material({lobe}, make_double3(0.0));
  scene.add_plane(make_double3(0.0, 0.0, 1.0), 1.0, material, -1);

  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const PainterlyGlobalsCPU globals = ds.globals();

  /* Decision 1: the pointer into the device scene survives the by-value snapshot the session
   * takes. */
  CHECK(globals.cycles == &ds.cycles_globals());
  CHECK(globals.cycles->data.max_closures == MAX_CLOSURE);
  CHECK(globals.data == &ds.data);
  /* The particles array holds the dummy particle, one zeroed entry, as in the V1X-N25 test of
   * the device scene (scene/particles.cpp:49-57). */
  CHECK(ds.cycles_globals().particles.width == 1);
  CHECK(ds.cycles_globals().particles.data != nullptr);
  check_arrays_are_empty(ds.cycles_globals(), true);
}

CCL_NAMESPACE_END
