# V1X-GUISPEED-2: the smallpaint_gui window is bounded by a memory knob, and the session batches by it

Follow-up to f9cde8d (smallpaint_gui renders independent passes in parallel). Opus's rulings: the window must respect
a memory budget, and a Blender render must hand the chain batches as large as the window, so that it runs in parallel.

## Built (this branch)
- Socket `gui_window_memory_mb` (int, min 1, default 1024, group Sampling, ui_name "GUI Window Memory"):
  `src/painterly/scene/integrator.{h,cpp}`. It is a speed knob, not an image knob, and it is read only by the
  smallpaint_gui chain (`src/blender/addon/ui.py` ACTIVITY).
- Window: `PainterlyPathTrace::gui_window_passes` (`src/painterly/integrator/path_trace.{h,cpp}`):
  `max(1, min(threads, floor(budget_bytes / (pixels * sizeof(PainterlyPathResult)))))`, with sizeof 32 bytes
  (`double3` radiance plus `uint64_t` k_consumed, `src/painterly/kernel/types.h`).
- Session: `PainterlySession::start` reads the socket with the snapshot and passes the budget to the render thread.
  `painterly_session_batch` (`src/painterly/session/session.{h,cpp}`) gives a smallpaint_gui batch of
  `max(batch, window)` and every other chain its own `batch`.
- The kernel struct (`types.h`) is Opus-owned, so the budget is not copied into it; it reaches the trace through the
  session and the constructor's `gui_window_bytes` argument (default 1024 MiB).

## Proposed SPEC amendment (not applied: docs/spec.md is Opus-owned)
- §3, after the smallpaint_gui paragraph: "The window of passes that run at once is
  `max(1, min(pool workers, floor(gui_window_memory_mb · 2^20 / (width · height · 32))))`. The
  memory knob bounds that window and never changes the image (every window is folded in pass order, §7)."
  The batch of the session is at least the window for this chain.
- §8, Sampling row: add `gui_window_memory_mb` (1024; "memory the parallel smallpaint_gui window may use, MiB; a
  performance knob, the output does not depend on it").

## Verification (narrow, on the committed tree)
See the commit message.
