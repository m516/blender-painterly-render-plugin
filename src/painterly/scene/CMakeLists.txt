# painterly_scene: the host scene (T3.13). It links cycles_graph (the Node reflection of
# PainterlyIntegrator), painterly_kernel (the header-only kernel INTERFACE target of TQ.1 F13, which
# links painterly_bvh and cycles_util; T3.22) and painterly_bvh (Embree). It never includes
# painterly/integrator/: PainterlyScene::device_update() hands the integrator plain kernel data
# (docs/architecture.md, "Dependency direction").
add_library(painterly_scene STATIC
  integrator.cpp
  camera.cpp
  background.cpp
  mesh.cpp
  scene.cpp
  device_scene.cpp
  kernel_layout.cpp)
# M6b B1: cycles_scene is the Cycles scene library (the shader graph, the SVM compiler and the image manager) that
# PainterlyDeviceScene's KernelGlobalsCPU and the B2 shader manager link against; the static archive joins the module's
# link line through this target. painterly_kernel brings the definition set (cycles_util, cycles_svm, cycles_kernel).
target_link_libraries(painterly_scene PUBLIC cycles_graph cycles_scene painterly_kernel painterly_bvh)
# T6.1:599-600: kernel_layout.cpp includes cycles_kernel_layout_probe.h, which lives under src/test/, so the test
# directory is a PRIVATE include of this library. Only this one translation unit reads it.
target_include_directories(painterly_scene PRIVATE ${PROJECT_SOURCE_DIR}/src/test)
# TQ.4 F6(c) (docs/audits/TQ.4.md:48): ccl=painterly is PRIVATE to the targets whose sources include a Cycles file that
# needs the bare token (scene/shader_nodes.h:992). svm/shader_manager.h includes that header, and B2 makes it a source here.
target_compile_definitions(painterly_scene PRIVATE ccl=painterly)
painterly_target_warnings(painterly_scene)
