/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* V1X-NODES batch 32 (Scene Time): the SVM case NODE_SCENE_TIME (kernel/svm/scene_time.h:14-26,
 * kernel/svm/svm.h:614-616). The node stores kernel_data.scene_time.time to its Seconds output and
 * kernel_data.scene_time.frame to its Frame output. The expected values are the scene's time as
 * the test sets it, and the vendored evaluator is the one the case calls, so the check is exact.
 *
 * The scene's time is written by PainterlyScene::set_time and reaches kernel_data at the device
 * update (test_svm_shader_data.cpp checks that path); here the kernel data is set directly. */

#include "cycles_svm_test_scene.h"

#include <doctest/doctest.h>

#include <limits>
#include <stdexcept>

#include "painterly/scene/device_scene.h"
#include "painterly/scene/scene.h"

CCL_NAMESPACE_BEGIN

namespace {

PainterlySvmTestProgram new_program()
{
  PainterlySvmTestProgram program;
  const int start = program.size();
  program.set_jump(0, start, start, start);
  return program;
}

/* A float output slot filled with a marker first, so a store of zero is not mistaken for the
 * stack's initial zero (as batch 25's fill does). */
constexpr float marker = 7.0f;

void fill(PainterlySvmTestProgram &program, const SVMStackOffset slot)
{
  program.add_node(NODE_VALUE_F, SVMNodeValueF{.value = marker, .out_offset = slot});
}

void run_surface(KernelGlobalsCPU &globals, PainterlySvmTestProgram &program, ShaderData &sd)
{
  program.add_node(NODE_END);
  const PainterlySvmTrace trace = painterly_svm_test_run_shader_data(globals, program, sd);
  CHECK(program.fetched_trace(trace.svm_nodes) == program.expected_trace(0));
  CHECK(program.failed_checks(trace.svm_nodes) == "");
}

}  // namespace

TEST_CASE("cycles svm batch 32: NODE_SCENE_TIME stores kernel_data.scene_time to both outputs")
{
  /* Two times: frame 24 at 24 fps is one second (Seconds 1.0, Frame 24), and frame 12 at 24 fps
   * is half a second. Each output is a separate slot, so a swap of the two shows as a failure. */
  struct Time {
    float seconds;
    float frame;
  };
  const Time times[] = {{1.0f, 24.0f}, {0.5f, 12.0f}};
  for (const Time time : times) {
    KernelGlobalsCPU globals = painterly_svm_test_globals();
    globals.data.scene_time.time = time.seconds;
    globals.data.scene_time.frame = time.frame;
    PainterlySvmTestScene scene;
    scene.bind(globals);
    ShaderData sd = scene.surface(globals, 0, 0);

    PainterlySvmTestProgram program = new_program();
    fill(program, 1);
    fill(program, 2);
    program.add_node(NODE_SCENE_TIME, SVMNodeSceneTime{.seconds_out = 1, .frame_out = 2});
    program.check_equal(1, time.seconds, "seconds");
    program.check_equal(2, time.frame, "frame");
    run_surface(globals, program, sd);
  }
}

TEST_CASE("cycles svm batch 32: NODE_SCENE_TIME writes only the outputs it is linked to")
{
  /* An unlinked output (SVM_STACK_INVALID) is not stored (stack_valid, kernel/svm/util.h), so the
   * linked one is the only slot that changes. */
  KernelGlobalsCPU globals = painterly_svm_test_globals();
  globals.data.scene_time.time = 2.0f;
  globals.data.scene_time.frame = 48.0f;
  PainterlySvmTestScene scene;
  scene.bind(globals);
  ShaderData sd = scene.surface(globals, 0, 0);

  PainterlySvmTestProgram program = new_program();
  fill(program, 1);
  program.add_node(NODE_SCENE_TIME,
                   SVMNodeSceneTime{.seconds_out = 1, .frame_out = SVM_STACK_INVALID});
  program.check_equal(1, 2.0f, "seconds only");
  run_surface(globals, program, sd);
}

TEST_CASE("cycles svm batch 32: set_time reaches kernel_data.scene_time at each device update")
{
  /* PainterlyScene::set_time stores the pair, and device_update writes it into kernel_data next to
   * bvh_layout (device_scene.cpp). clear() resets it to zero, as Cycles' SceneAttributes starts at
   * zero (scene/scene_attributes.cpp). */
  PainterlyScene scene;
  PainterlyDeviceScene ds;
  scene.set_time(1.0, 24.0);
  scene.device_update(ds);
  CHECK(ds.cycles_globals().data.scene_time.time == 1.0f);
  CHECK(ds.cycles_globals().data.scene_time.frame == 24.0f);

  /* A change is seen by the next update, and an update without a change keeps the values. */
  scene.set_time(0.5, 12.0);
  scene.device_update(ds);
  CHECK(ds.cycles_globals().data.scene_time.time == 0.5f);
  CHECK(ds.cycles_globals().data.scene_time.frame == 12.0f);
  scene.device_update(ds);
  CHECK(ds.cycles_globals().data.scene_time.frame == 12.0f);

  scene.clear();
  scene.device_update(ds);
  CHECK(ds.cycles_globals().data.scene_time.time == 0.0f);
  CHECK(ds.cycles_globals().data.scene_time.frame == 0.0f);
}

TEST_CASE("cycles svm batch 32: set_time refuses a non-finite value and keeps the stored pair")
{
  PainterlyScene scene;
  PainterlyDeviceScene ds;
  scene.set_time(2.0, 48.0);
  const double bad[] = {std::numeric_limits<double>::quiet_NaN(),
                        std::numeric_limits<double>::infinity()};
  for (const double value : bad) {
    CHECK_THROWS_AS(scene.set_time(value, 1.0), std::invalid_argument);
    CHECK_THROWS_AS(scene.set_time(1.0, value), std::invalid_argument);
  }
  /* The refused calls stored nothing: the update still has the pair of the last good call. */
  scene.device_update(ds);
  CHECK(ds.cycles_globals().data.scene_time.time == 2.0f);
  CHECK(ds.cycles_globals().data.scene_time.frame == 48.0f);
}

CCL_NAMESPACE_END
