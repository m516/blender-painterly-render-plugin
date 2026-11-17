/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#pragma once

/* The lane scheduler of the painterly integrator (T3.12, SPEC §3, §7). It drives
 * painterly_trace_pixel over the chains of the knob `chain` and accumulates the film. Lanes are
 * independent, so the output does not depend on the number of threads or on how the passes are
 * batched (docs/architecture.md, "Determinism contract"). */

#include <atomic>
#include <cstdint>
#include <vector>

#include "painterly/integrator/buffers.h"
#include "painterly/kernel/globals.h"
#include "painterly/kernel/integrator/path.h"
#include "painterly/util/thread_pool.h"

CCL_NAMESPACE_BEGIN

/* The default memory budget of the smallpaint_gui window, in bytes: the socket default of
 * gui_window_memory_mb (1024 MiB, src/painterly/scene/integrator.cpp). */
inline constexpr uint64_t PAINTERLY_GUI_WINDOW_DEFAULT_BYTES = uint64_t(1024) << 20;

class PainterlyPathTrace {
 public:
  /* Throws std::invalid_argument when the chain is unknown, lane_length < 1 for CHAIN_LANE,
   * k0_phase_lock_bits is outside [0, PAINTERLY_K0_BITS], max_depth < 1, transparent_max_depth <
   * 0, or buffers do not have the camera's size. A lane_length above the width is valid: its lane
   * is the whole row (SPEC §3). kg (and the arrays it points to), the buffers and the pool must
   * outlive this object. gui_window_bytes is the memory budget of the CHAIN_SMALLPAINT_GUI window
   * (gui_window_passes); it never changes the output. */
  PainterlyPathTrace(const PainterlyGlobalsCPU &kg,
                     PainterlyRenderBuffers &buffers,
                     PainterlyThreadPool &pool,
                     uint64_t gui_window_bytes = PAINTERLY_GUI_WINDOW_DEFAULT_BYTES);

  /* The number of smallpaint_gui passes that one window traces at once, for a pool of `threads`
   * workers, an image of width x height pixels and a budget of budget_bytes:
   *   max(1, min(threads, floor(budget_bytes / (pixels * sizeof(PainterlyPathResult))))).
   * sizeof(PainterlyPathResult) is 32 bytes: a double3 radiance (3 x 8) and a uint64_t k_consumed
   * (8). It is the per-pixel size of the window's result buffers (types.h). A window never holds
   * fewer than one pass, so a budget below one pass still renders, one pass at a time. */
  static int gui_window_passes(int threads, int width, int height, uint64_t budget_bytes);

  /* Renders passes [pass_begin, pass_end) in SPEC §3 order and adds them to buffers (SPEC §7).
   *   pass_begin must equal buffers.passes_done, so that every pixel sums its passes in increasing
   *   order. Otherwise the call throws std::invalid_argument.
   *   CHAIN_IMAGE: one chain, single-threaded. K continues across calls, and it restarts at 0 when
   *   pass_begin is 0 (the start of a render).
   *   CHAIN_SMALLPAINT_GUI: within a pass, the rows in the dispatch order of the simulated OpenMP
   *   schedule (gui_threads virtual threads, gui_timing_noise, SPEC §3). K restarts at 0 for every
   *   pass, so passes run in parallel, one per worker, in windows of num_threads passes. Each
   *   window is added to the sums in increasing pass order, so the output is bit-identical to the
   *   serial render.
   *   CHAIN_ROW and CHAIN_LANE: the units are (row, lane_in_row). Each unit runs all passes of the
   *   range for its lane on one worker, so each pixel is written by one unit only.
   * Returns true, with buffers.passes_done = pass_end, when every unit finished. Returns false
   * when `cancel` was observed by any unit. Then passes_done does not advance, and some pixels may
   * hold partial contributions. The caller must reset the buffers before it renders again. */
  bool render_passes(int pass_begin, int pass_end, const std::atomic<bool> &cancel);

  /* Fills buffers.object_id with the object of each unjittered primary hit, or
   * PAINTERLY_OBJECT_ID_MISS (painterly_primary_object_id). Parallel over rows. It does not touch
   * the sums or passes_done. */
  void render_object_id();

  /* Fills the data-pass vectors that buffers.data_passes selects with
   * painterly_primary_data_passes of each pixel, rounded once to float32 (V1X-PASSES). Parallel
   * over rows. It does not touch the sums, k_consumed, object_id or passes_done, and with no
   * data-pass flag set it does nothing. */
  void render_data_passes();

  /* The vertices of each worker's path scratch: max_depth + 1 + max(transparent_max_depth, 1)
   * (SPEC §6, "Termination and hits"; painterly_scratch_vertices). Every worker's scratch has this
   * size. */
  size_t scratch_vertices() const
  {
    return scratch_.empty() ? 0 : scratch_.front().size();
  }

 private:
  void check_buffers() const;
  bool render_image_chain(int pass_begin, int pass_end, const std::atomic<bool> &cancel);
  bool render_lanes(int pass_begin, int pass_end, const std::atomic<bool> &cancel);
  bool render_gui_passes(int pass_begin, int pass_end, const std::atomic<bool> &cancel);
  /* Traces pass `pass` of the smallpaint_gui chain into results (one per pixel, row-major).
   * Returns false when a row was skipped because of a cancel, which also sets interrupted. */
  bool trace_gui_pass(int pass,
                      std::vector<PainterlyPathResult> &results,
                      PainterlyPathVertex *scratch,
                      const std::atomic<bool> &cancel,
                      std::atomic<bool> &interrupted);

  const PainterlyGlobalsCPU *kg_;
  PainterlyRenderBuffers &buffers_;
  PainterlyThreadPool &pool_;
  /* Scratch of one path per worker: scratch_[worker] holds max_depth + 1 +
   * max(transparent_max_depth, 1) vertices (SPEC §6). */
  std::vector<std::vector<PainterlyPathVertex>> scratch_;
  /* The K of CHAIN_IMAGE, carried across render_passes calls (SPEC §3). */
  uint64_t image_chain_K_ = 0;
  /* CHAIN_SMALLPAINT_GUI: one buffer of per-pixel results per worker, reused across calls. A
   * window of passes fills them and then folds them into the film in pass order. */
  std::vector<std::vector<PainterlyPathResult>> gui_pass_results_;
  /* The memory budget of the smallpaint_gui window, in bytes (gui_window_passes). */
  uint64_t gui_window_bytes_;
};

CCL_NAMESPACE_END
