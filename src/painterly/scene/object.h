/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#pragma once

/* PainterlyObject: an instance of a mesh. The transform is the float row-major 3x4 affine that
 * Blender exports and that Embree receives (painterly/bvh/embree.h); the kernel reads the object's
 * normal matrix instead (painterly/kernel/globals.h). */

/* CCL_NAMESPACE_BEGIN/END come from util/defines.h, through util/types.h as every other header of
 * src/painterly/scene/ gets them; the struct itself needs no other header. */
#include <cstdint>

#include "util/types.h"

CCL_NAMESPACE_BEGIN

struct PainterlyObject {
  int mesh = 0;
  float object_to_world[12] = {
      1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f};
  int object_id = 0;
  /* Set by PainterlyScene::remove_object. A removed object keeps its slot in the object list, so
   * no other index moves; it is not intersected and no device array counts it (V1X-VIEWPORTEDITS).
   */
  bool removed = false;
  /* Object Info's per-object values (R10, V1X-OBJINFO): the object's colour and alpha, its
   * pass_index (KernelObject::pass_id) and its random id (KernelObject::random_number, scaled at
   * device_update). The defaults are Cycles' socket defaults (scene/object.cpp:82-85), so an
   * object added without them reads zero. */
  float color[3] = {0.0f, 0.0f, 0.0f};
  float alpha = 0.0f;
  int pass_index = 0;
  uint32_t random_id = 0;
};

CCL_NAMESPACE_END
