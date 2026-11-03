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
