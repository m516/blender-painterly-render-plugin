/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#pragma once

/* The film buffers of one render (SPEC §7, §8). PainterlyPathTrace (path_trace.h) fills them. The
 * pixel of (row, col) is p = row * width + col, with row 0 at the top (SPEC §0). */

#include <cstdint>
#include <vector>

#include "painterly/kernel/integrator/path.h"

CCL_NAMESPACE_BEGIN

/* RGB: three channels per pixel (SPEC §7). A count, not a tuning value. */
constexpr int PAINTERLY_CHANNELS = 3;

/* The data passes a render may compute (V1X-PASSES, painterly/kernel/film/data_passes.h), as bit
 * flags. Each one is taken from the unjittered primary hit once per render and never changes the
 * combined sums. */
enum PainterlyDataPass : uint32_t {
  DATA_PASS_DEPTH = 1u << 0,
  DATA_PASS_POSITION = 1u << 1,
  DATA_PASS_NORMAL = 1u << 2,
  DATA_PASS_DIFFUSE_COLOR = 1u << 3,
  DATA_PASS_EMISSION = 1u << 4,
  DATA_PASS_MATERIAL_INDEX = 1u << 5,
  /* Every flag above. */
  DATA_PASS_ALL = (1u << 6) - 1u,
};

struct PainterlyRenderBuffers {
  int width = 0, height = 0;
  std::vector<double> combined;     /* H*W*3 sums: channel c of pixel p is combined[3 * p + c]. */
  std::vector<uint64_t> k_consumed; /* H*W: K draws of the pixel, summed over its passes. */
  std::vector<int32_t>
      object_id;       /* H*W: object of the unjittered primary hit, or the miss value. */
  int passes_done = 0; /* Passes [0, passes_done) are in combined (SPEC §7). */

  /* The data passes (PainterlyDataPass flags). A vector below holds H*W values (H*W*3 for the
   * 3-channel ones, channel c of pixel p at [3 * p + c]) when its flag is set, and is empty
   * otherwise, so a render without data passes allocates nothing for them. Stored as float32,
   * the precision of Blender's render passes; computed in double and rounded once. */
  uint32_t data_passes = 0;
  std::vector<float> depth;            /* DATA_PASS_DEPTH: 0 on a miss. */
  std::vector<float> position;         /* DATA_PASS_POSITION: 3 channels, 0 on a miss. */
  std::vector<float> normal;           /* DATA_PASS_NORMAL: 3 channels, 0 on a miss. */
  std::vector<float> diffuse_color;    /* DATA_PASS_DIFFUSE_COLOR: 3 channels, 0 on a miss. */
  std::vector<float> emission;         /* DATA_PASS_EMISSION: 3 channels, 0 on a miss. */
  std::vector<int32_t> material_index; /* DATA_PASS_MATERIAL_INDEX: -1 on a miss. */

  /* Sizes the buffers to new_width x new_height, clears the sums and sets passes_done = 0. The
   * data-pass vectors are sized for the flags in new_data_passes and cleared to their miss values.
   * Throws std::invalid_argument for a negative size or for a flag outside DATA_PASS_ALL. */
  void reset(int new_width, int new_height, uint32_t new_data_passes = 0);
};

CCL_NAMESPACE_END
