# painterly_kernel: the header-only kernel as an INTERFACE target, so that its link dependencies are explicit (TQ.1 F13).
# The kernel headers include vendored Cycles util headers (cycles_util), and painterly/kernel/bvh/bvh.h calls
# painterly/bvh/embree.h (painterly_bvh), the one allowed exception to the dependency direction (docs/architecture.md).
# Every target whose code includes painterly/kernel/ links painterly_kernel. painterly_bvh itself includes
# painterly/kernel/globals.h (the hit record) and does not link painterly_kernel, which would be a cycle. An INTERFACE
# target has no sources, so it takes no warning flags.
# M6b B1 (BRIEF.md:23-29): cycles_svm links cycles_kernel, so every consumer of painterly/kernel/ gets the one kernel
# definition set (cycles_util, through cycles_kernel) and the INTERFACE -fno-strict-aliasing of cycles_kernel
# (src/cycles/CMakeLists.txt:132,146-148). cycles_svm is header-only and adds no library to the link line.
add_library(painterly_kernel INTERFACE)
target_link_libraries(painterly_kernel INTERFACE painterly_bvh cycles_util cycles_svm)

# V1X-SVMTU (experiments 016-018; Opus ruling 2026-11-16): the vendored SVM's node evaluation is compiled in its own
# translation unit with Cycles' math flags, so that it rounds as Blender's Cycles SSE4.2 kernel does (svm/svm_eval.cpp).
# CYCLES_MATH_FLAGS is intern/cycles/CMakeLists.txt:163-192 of Blender v5.2.2, GNU branch: -fno-trapping-math
# -fno-math-errno -fno-signed-zeros -ffp-contract=on -freciprocal-math -fno-signaling-nans -fno-rounding-math
# -mfpmath=sse. The SSE4.2 flags (-msse ... -msse4.2, :97) already reach this target from cycles_util, PUBLIC.
# -ffp-contract=on contracts only where the target has an FMA instruction; the SSE4.2 target has none, so it
# contracts nothing. Every other source keeps -ffp-contract=off (cmake/painterly_embree_config.cmake:34-40).
# The flags come after the directory-level add_compile_options, so they take effect for this file alone.
add_library(painterly_svm_eval STATIC svm/svm_eval.cpp)
if(CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
  target_compile_options(painterly_svm_eval PRIVATE
    -fno-trapping-math -fno-math-errno -fno-signed-zeros -ffp-contract=on -freciprocal-math)
endif()
if(CMAKE_CXX_COMPILER_ID STREQUAL "GNU")
  target_compile_options(painterly_svm_eval PRIVATE -fno-signaling-nans -fno-rounding-math -mfpmath=sse)
endif()
# V1X-NODES batch 31: the Raycast node's ray-trace entry points (painterly/kernel/bvh/raytrace_shim.h, which the
# generated switch includes) call painterly_bvh's Embree queries, the kernel's one allowed exception above.
target_link_libraries(painterly_svm_eval PUBLIC cycles_svm cycles_util painterly_bvh)
painterly_target_warnings(painterly_svm_eval)
target_link_libraries(painterly_kernel INTERFACE painterly_svm_eval)
