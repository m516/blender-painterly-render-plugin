/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#include "painterly/integrator/path_trace.h"

#include <algorithm>
#include <cmath>
#include <stdexcept>
#include <string>

#include "painterly/kernel/film/data_passes.h"
#include "painterly/kernel/film/write.h"
#include "painterly/kernel/sample/sampler.h"

CCL_NAMESPACE_BEGIN

namespace {

/* The pixels of one lane (SPEC §3). ROW is the whole row. LANE is L = min(lane_length, width)
 * pixels in global image coordinates. The clamp is exact: a lane_length of at least the width
 * gives one lane per row, lane_in_row 0, covering [0, width), which is what the unclamped length
 * gives. It also bounds width + L - 1, and col_begin + L in render_lanes, by 2 * width - 1, so
 * neither overflows for any lane_length while width <= 2^30 (TQ.1 F1). */
int pixels_per_lane(const KernelPainterlyIntegrator &p, const int width)
{
  return p.chain == CHAIN_ROW ? width : std::min(p.lane_length, width);
}

/* The number of lanes in one row (SPEC §3). ROW is one lane of the whole row. LANE is
 * ceil(width / L) lanes, the last one possibly shorter. For LANE, a row of width 0 has no lanes;
 * the early return also keeps L = 0 out of the division. */
int lanes_per_row(const KernelPainterlyIntegrator &p, const int width)
{
  if (p.chain == CHAIN_ROW) {
    return 1;
  }
  if (width == 0) {
    return 0;
  }
  const int lane_pixels = pixels_per_lane(p, width);
  return (width + lane_pixels - 1) / lane_pixels;
}

void accumulate_pixel(PainterlyRenderBuffers &buffers,
                      const int row,
                      const int col,
                      const PainterlyPathResult &result)
{
  const int64_t pixel = int64_t(row) * buffers.width + col;
  painterly_film_accumulate(&buffers.combined[size_t(PAINTERLY_CHANNELS * pixel)],
                            result.radiance);
  buffers.k_consumed[size_t(pixel)] += result.k_consumed;
}

/* Whether every data-pass vector has the size PainterlyRenderBuffers::reset gives it for the
 * buffers' flags. */
bool data_passes_sized(const PainterlyRenderBuffers &buffers, const size_t pixels)
{
  const auto expected = [&](const uint32_t flag, const size_t channels) {
    return (buffers.data_passes & flag) ? pixels * channels : size_t(0);
  };
  return buffers.depth.size() == expected(DATA_PASS_DEPTH, 1) &&
         buffers.position.size() == expected(DATA_PASS_POSITION, PAINTERLY_CHANNELS) &&
         buffers.normal.size() == expected(DATA_PASS_NORMAL, PAINTERLY_CHANNELS) &&
         buffers.diffuse_color.size() == expected(DATA_PASS_DIFFUSE_COLOR, PAINTERLY_CHANNELS) &&
         buffers.emission.size() == expected(DATA_PASS_EMISSION, PAINTERLY_CHANNELS) &&
         buffers.material_index.size() == expected(DATA_PASS_MATERIAL_INDEX, 1);
}

/* Writes v into the 3-channel float32 vector at `pixel`, one rounding per channel. */
void store_rgb(std::vector<float> &values, const int64_t pixel, const double3 v)
{
  float *out = &values[size_t(PAINTERLY_CHANNELS * pixel)];
  out[0] = float(v.x);
  out[1] = float(v.y);
  out[2] = float(v.z);
}

}  // namespace

PainterlyPathTrace::PainterlyPathTrace(const PainterlyGlobalsCPU &kg,
                                       PainterlyRenderBuffers &buffers,
                                       PainterlyThreadPool &pool,
                                       const uint64_t gui_window_bytes)
    : kg_(&kg), buffers_(buffers), pool_(pool), gui_window_bytes_(gui_window_bytes)
{
  const KernelPainterlyIntegrator &p = kg.data->integrator;
  if (p.chain != CHAIN_IMAGE && p.chain != CHAIN_ROW && p.chain != CHAIN_LANE &&
      p.chain != CHAIN_SMALLPAINT_GUI)
  {
    throw std::invalid_argument("PainterlyPathTrace: unknown chain " + std::to_string(p.chain));
  }
  if (p.chain == CHAIN_LANE && p.lane_length < 1) {
    throw std::invalid_argument("PainterlyPathTrace: lane_length must be >= 1 for CHAIN_LANE");
  }
  /* SPEC §3, smallpaint_gui: at least one virtual thread, and a timing noise that is not negative
   * (the row cost k_row * (1 + E * u) must not shrink below k_row). */
  if (p.chain == CHAIN_SMALLPAINT_GUI && p.gui_threads < 1) {
    throw std::invalid_argument(
        "PainterlyPathTrace: gui_threads must be >= 1 for CHAIN_SMALLPAINT_GUI");
  }
  if (p.chain == CHAIN_SMALLPAINT_GUI && !(p.gui_timing_noise >= 0.0)) {
    throw std::invalid_argument(
        "PainterlyPathTrace: gui_timing_noise must be >= 0 for CHAIN_SMALLPAINT_GUI");
  }
  /* The phase lock clears low bits of the 22-bit K0 (SPEC §3, §8), so q lies in
   * [0, PAINTERLY_K0_BITS]. Outside it, the shift 1u << q of painterly_chain_start is undefined
   * for q < 0 or q >= 32 (TQ.1 F4). */
  if (p.k0_phase_lock_bits < 0 || p.k0_phase_lock_bits > PAINTERLY_K0_BITS) {
    throw std::invalid_argument("PainterlyPathTrace: k0_phase_lock_bits must be in [0, " +
                                std::to_string(PAINTERLY_K0_BITS) + "]");
  }
  /* max_depth >= 1, the domain of the oracle's --max-depth and of the T3.13 socket (TQ.1 F8). */
  if (p.max_depth < 1) {
    throw std::invalid_argument("PainterlyPathTrace: max_depth must be >= 1");
  }
  /* transparent_max_depth >= 0 (SPEC §6, §8). A negative budget would size the scratch below zero.
   */
  if (p.transparent_max_depth < 0) {
    throw std::invalid_argument("PainterlyPathTrace: transparent_max_depth must be >= 0");
  }
  check_buffers();
  /* Each worker sizes its own scratch in place. Copying one vector into all of them would also
   * copy it through the allocator, and GCC 13 warns about that copy (-Wstringop-overread). */
  scratch_.resize(size_t(pool.num_threads()));
  for (std::vector<PainterlyPathVertex> &worker_scratch : scratch_) {
    /* SPEC §6: a path records at most max_depth + 1 + max(transparent_max_depth, 1) vertices
     * (painterly_scratch_vertices, path.h). The max(·, 1) is Cycles' one crossing at a knob of 0
     * (path_state.h:123). The +1 is the last non-transparent hit's VERTEX_END (bounce = cycles).
     */
    worker_scratch.resize(painterly_scratch_vertices(p));
  }
}

void PainterlyPathTrace::check_buffers() const
{
  const KernelPainterlyCamera &cam = kg_->data->cam;
  const size_t pixels = size_t(buffers_.width) * size_t(buffers_.height);
  if (buffers_.width != cam.width || buffers_.height != cam.height ||
      buffers_.combined.size() != pixels * size_t(PAINTERLY_CHANNELS) ||
      buffers_.k_consumed.size() != pixels || buffers_.object_id.size() != pixels ||
      !data_passes_sized(buffers_, pixels))
  {
    throw std::invalid_argument("PainterlyPathTrace: buffers must be reset to the camera's size");
  }
}

bool PainterlyPathTrace::render_passes(const int pass_begin,
                                       const int pass_end,
                                       const std::atomic<bool> &cancel)
{
  check_buffers();
  if (pass_begin < 0 || pass_end < pass_begin) {
    throw std::invalid_argument("render_passes: need 0 <= pass_begin <= pass_end");
  }
  if (pass_begin != buffers_.passes_done) {
    throw std::invalid_argument("render_passes: pass_begin " + std::to_string(pass_begin) +
                                " != passes_done " + std::to_string(buffers_.passes_done));
  }
  /* SPEC §3: K starts at 0 at the beginning of the render, and is never reset between passes. */
  if (pass_begin == 0) {
    image_chain_K_ = 0;
  }

  const KernelPainterlyIntegrator &p = kg_->data->integrator;
  bool completed = false;
  if (p.chain == CHAIN_IMAGE) {
    completed = render_image_chain(pass_begin, pass_end, cancel);
  }
  else if (p.chain == CHAIN_SMALLPAINT_GUI) {
    completed = render_gui_passes(pass_begin, pass_end, cancel);
  }
  else {
    completed = render_lanes(pass_begin, pass_end, cancel);
  }
  if (completed) {
    buffers_.passes_done = pass_end;
  }
  return completed;
}

bool PainterlyPathTrace::render_image_chain(const int pass_begin,
                                            const int pass_end,
                                            const std::atomic<bool> &cancel)
{
  const int width = buffers_.width;
  const int height = buffers_.height;
  PainterlyPathVertex *scratch = scratch_[0].data();
  uint64_t K = image_chain_K_;
  for (int pass = pass_begin; pass < pass_end; pass++) {
    for (int row = 0; row < height; row++) {
      /* One unit is one row of one pass. The chain's K is kept across the unit boundaries. */
      if (cancel.load()) {
        image_chain_K_ = K;
        return false;
      }
      for (int col = 0; col < width; col++) {
        const PainterlyPathResult result = painterly_trace_pixel(kg_, row, col, pass, &K, scratch);
        accumulate_pixel(buffers_, row, col, result);
      }
    }
  }
  image_chain_K_ = K;
  return true;
}

bool PainterlyPathTrace::render_lanes(const int pass_begin,
                                      const int pass_end,
                                      const std::atomic<bool> &cancel)
{
  const KernelPainterlyIntegrator &p = kg_->data->integrator;
  const int width = buffers_.width;
  const int height = buffers_.height;
  const int per_row = lanes_per_row(p, width);
  const int lane_pixels = pixels_per_lane(p, width);
  std::atomic<bool> interrupted{false};

  /* A unit is one (row, lane_in_row). The unit index is row-major over the lanes. */
  pool_.parallel_for(int64_t(height) * per_row, [&](int64_t unit, int worker) {
    const int row = int(unit / per_row);
    const int lane = int(unit % per_row);
    PainterlyPathVertex *scratch = scratch_[worker].data();

    /* Cancellation is checked before the unit and between its passes (T3.12 card). */
    const auto stop_requested = [&] {
      if (cancel.load() || interrupted.load()) {
        interrupted.store(true);
        return true;
      }
      return false;
    };
    if (stop_requested()) {
      return;
    }

    const int col_begin = lane * lane_pixels;
    const int col_end = std::min(col_begin + lane_pixels, width);
    for (int pass = pass_begin; pass < pass_end; pass++) {
      if (stop_requested()) {
        return;
      }
      uint64_t K = painterly_chain_start(p, row, lane, pass);
      for (int col = col_begin; col < col_end; col++) {
        const PainterlyPathResult result = painterly_trace_pixel(kg_, row, col, pass, &K, scratch);
        accumulate_pixel(buffers_, row, col, result);
      }
    }
  });
  return !interrupted.load();
}

int PainterlyPathTrace::gui_window_passes(const int threads,
                                          const int width,
                                          const int height,
                                          const uint64_t budget_bytes)
{
  /* One window buffers a PainterlyPathResult per pixel for each of its passes, so the bytes of a
   * pass are pixels * sizeof(PainterlyPathResult) (32 bytes: types.h). The budget fits
   * floor(budget / bytes) passes; the window is at most one pass per worker and at least one. */
  const int workers = std::max(threads, 1);
  const uint64_t pixels = uint64_t(std::max(width, 0)) * uint64_t(std::max(height, 0));
  if (pixels == 0) {
    return workers;
  }
  const uint64_t fit = budget_bytes / (pixels * uint64_t(sizeof(PainterlyPathResult)));
  return int(std::max<uint64_t>(1, std::min<uint64_t>(uint64_t(workers), fit)));
}

bool PainterlyPathTrace::render_gui_passes(const int pass_begin,
                                           const int pass_end,
                                           const std::atomic<bool> &cancel)
{
  /* Port of the oracle's omp-dynamic chain (src/app/smallpaint_oracle.cpp, ChainKind::omp_dynamic,
   * with --dyn-cost k and --dyn-noise E) for the schedule of SPEC §3. Each pass is simulated as
   * the 2017 build's `schedule(dynamic)` region: T virtual threads, each with its own K and clock,
   * all starting at 0. Passes are independent, since every pass restarts K at 0 (SPEC §3), so a
   * window of passes is traced in parallel, one pass per worker. Each pass writes its own
   * per-pixel results, and the window is then added to the film in increasing pass order (SPEC
   * §7), so every pixel sums its passes in the same order as the serial render. The output does
   * not depend on the number of workers (test_path_trace.cpp). */
  const int width = buffers_.width;
  const int height = buffers_.height;
  const size_t pixels = size_t(width) * size_t(height);
  /* The window holds one pass per worker, as far as gui_window_bytes_ allows: its memory is
   * window * pixels * sizeof(PainterlyPathResult), which bounds how far the tracing runs ahead
   * of the fold. */
  const int window = gui_window_passes(pool_.num_threads(), width, height, gui_window_bytes_);
  if (gui_pass_results_.size() < size_t(window)) {
    gui_pass_results_.resize(size_t(window));
  }

  for (int window_begin = pass_begin; window_begin < pass_end; window_begin += window) {
    const int window_end = std::min(window_begin + window, pass_end);
    const int count = window_end - window_begin;
    for (int i = 0; i < count; i++) {
      std::vector<PainterlyPathResult> &results = gui_pass_results_[size_t(i)];
      if (results.size() != pixels) {
        results.resize(pixels);
      }
    }

    std::atomic<bool> interrupted{false};
    pool_.parallel_for(count, [&](int64_t i, int worker) {
      trace_gui_pass(window_begin + int(i),
                     gui_pass_results_[size_t(i)],
                     scratch_[size_t(worker)].data(),
                     cancel,
                     interrupted);
    });
    if (interrupted.load() || cancel.load()) {
      return false;
    }

    /* The fold in pass order: every pixel adds its contribution of pass window_begin first, then
     * the next pass, as the serial render does (SPEC §7). Passes of one window never share a pixel
     * slot, so this order is the only one that keeps the sums bit-identical. */
    for (int i = 0; i < count; i++) {
      const std::vector<PainterlyPathResult> &results = gui_pass_results_[size_t(i)];
      for (int row = 0; row < height; row++) {
        for (int col = 0; col < width; col++) {
          accumulate_pixel(buffers_, row, col, results[size_t(row) * size_t(width) + size_t(col)]);
        }
      }
    }
  }
  return true;
}

bool PainterlyPathTrace::trace_gui_pass(const int pass,
                                        std::vector<PainterlyPathResult> &results,
                                        PainterlyPathVertex *scratch,
                                        const std::atomic<bool> &cancel,
                                        std::atomic<bool> &interrupted)
{
  const KernelPainterlyIntegrator &p = kg_->data->integrator;
  const int width = buffers_.width;
  const int height = buffers_.height;
  const int threads = p.gui_threads;
  std::vector<uint64_t> virtual_K(static_cast<size_t>(threads), uint64_t(0));
  std::vector<uint64_t> virtual_finish(static_cast<size_t>(threads), uint64_t(0));

  /* Every virtual thread starts the pass with K = 0 and clock 0 (the firstprivate copy of hal,
   * hal2). */
  for (int row = 0; row < height; row++) {
    if (cancel.load()) {
      interrupted.store(true);
    }
    if (interrupted.load()) {
      return false;
    }
    /* Rows 0 .. T-1 go to threads 0 .. T-1 at time 0. A later row goes to the thread whose
     * current row finishes first, the lowest id on a tie (strict `<`, so the first minimum). */
    int t = row;
    if (row >= threads) {
      t = 0;
      for (int u = 1; u < threads; u++) {
        if (virtual_finish[size_t(u)] < virtual_finish[size_t(t)]) {
          t = u;
        }
      }
    }
    const uint64_t start = virtual_finish[size_t(t)];
    const uint64_t K_before = virtual_K[size_t(t)];
    uint64_t K = K_before;
    for (int col = 0; col < width; col++) {
      results[size_t(row) * size_t(width) + size_t(col)] = painterly_trace_pixel(
          kg_, row, col, pass, &K, scratch);
    }
    virtual_K[size_t(t)] = K;
    /* The row's cost is its consumed draws, k_row = K - K_before (the oracle's hal.index delta),
     * times 1 + E * u with u = rng_unit(seed, PURPOSE_GUI_TIMING, 0, row, 0, pass) (SPEC §2,
     * §3). llround is the oracle's rounding, so the two schedules agree on every row. */
    const uint64_t k_row = K - K_before;
    const double u = painterly_rng_unit(p.seed, PURPOSE_GUI_TIMING, 0, uint(row), 0u, uint(pass));
    const uint64_t cost = uint64_t(std::llround(double(k_row) * (1.0 + p.gui_timing_noise * u)));
    virtual_finish[size_t(t)] = start + cost;
  }
  return true;
}

void PainterlyPathTrace::render_object_id()
{
  check_buffers();
  const int width = buffers_.width;
  pool_.parallel_for(buffers_.height, [&](int64_t row, int) {
    for (int col = 0; col < width; col++) {
      const int64_t pixel = row * width + col;
      buffers_.object_id[size_t(pixel)] = painterly_primary_object_id(kg_, int(row), col);
    }
  });
}

void PainterlyPathTrace::render_data_passes()
{
  check_buffers();
  const uint32_t flags = buffers_.data_passes;
  if (flags == 0) {
    return;
  }
  const int width = buffers_.width;
  pool_.parallel_for(buffers_.height, [&](int64_t row, int) {
    for (int col = 0; col < width; col++) {
      const int64_t pixel = row * width + col;
      const PainterlyDataPassSample sample = painterly_primary_data_passes(kg_, int(row), col);
      if (flags & DATA_PASS_DEPTH) {
        buffers_.depth[size_t(pixel)] = float(sample.depth);
      }
      if (flags & DATA_PASS_POSITION) {
        store_rgb(buffers_.position, pixel, sample.position);
      }
      if (flags & DATA_PASS_NORMAL) {
        store_rgb(buffers_.normal, pixel, sample.normal);
      }
      if (flags & DATA_PASS_DIFFUSE_COLOR) {
        store_rgb(buffers_.diffuse_color, pixel, sample.diffuse_color);
      }
      if (flags & DATA_PASS_EMISSION) {
        store_rgb(buffers_.emission, pixel, sample.emission);
      }
      if (flags & DATA_PASS_MATERIAL_INDEX) {
        buffers_.material_index[size_t(pixel)] = sample.material_index;
      }
    }
  });
}

CCL_NAMESPACE_END
