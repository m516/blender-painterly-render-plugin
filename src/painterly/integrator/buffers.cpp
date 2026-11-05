/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#include "painterly/integrator/buffers.h"

#include "painterly/kernel/film/data_passes.h"

#include <stdexcept>

CCL_NAMESPACE_BEGIN

void PainterlyRenderBuffers::reset(const int new_width,
                                   const int new_height,
                                   const uint32_t new_data_passes)
{
  if (new_width < 0 || new_height < 0) {
    throw std::invalid_argument("PainterlyRenderBuffers::reset: negative size");
  }
  if ((new_data_passes & ~uint32_t(DATA_PASS_ALL)) != 0) {
    throw std::invalid_argument("PainterlyRenderBuffers::reset: unknown data pass flag");
  }
  width = new_width;
  height = new_height;
  const size_t pixels = size_t(width) * size_t(height);
  combined.assign(pixels * size_t(PAINTERLY_CHANNELS), 0.0);
  k_consumed.assign(pixels, 0);
  object_id.assign(pixels, PAINTERLY_OBJECT_ID_MISS);
  passes_done = 0;

  data_passes = new_data_passes;
  const auto sized = [&](const uint32_t flag, const size_t channels) {
    return (data_passes & flag) ? pixels * channels : size_t(0);
  };
  depth.assign(sized(DATA_PASS_DEPTH, 1), 0.0f);
  position.assign(sized(DATA_PASS_POSITION, PAINTERLY_CHANNELS), 0.0f);
  normal.assign(sized(DATA_PASS_NORMAL, PAINTERLY_CHANNELS), 0.0f);
  diffuse_color.assign(sized(DATA_PASS_DIFFUSE_COLOR, PAINTERLY_CHANNELS), 0.0f);
  emission.assign(sized(DATA_PASS_EMISSION, PAINTERLY_CHANNELS), 0.0f);
  material_index.assign(sized(DATA_PASS_MATERIAL_INDEX, 1), PAINTERLY_MATERIAL_INDEX_MISS);
}

CCL_NAMESPACE_END
