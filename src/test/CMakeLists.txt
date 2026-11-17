include(FetchContent)

# Archive URLs are blocked in this container; FetchContent clones over git (see CLAUDE.md "Network notes").
# doctest is consumed header-only (TQ.1 F10). SOURCE_SUBDIR names a directory that doctest does not have, so
# FetchContent_MakeAvailable only populates the source and never runs doctest's CMakeLists.txt. That file declares
# cmake_minimum_required(VERSION 3.0) and a doctest_with_main library: CMake 3.28, the declared minimum, printed a
# CMake Deprecation Warning and a CMP0063 developer warning for them, and CMake >= 4.0 rejected the file unless
# CMAKE_POLICY_VERSION_MINIMUM was set.
FetchContent_Declare(
  doctest
  GIT_REPOSITORY https://github.com/doctest/doctest.git
  GIT_TAG v2.4.11
  GIT_SHALLOW TRUE
  SOURCE_SUBDIR painterly-header-only)
FetchContent_MakeAvailable(doctest)

# The header-only interface: the directory that holds doctest/doctest.h, as in doctest's own doctest::doctest. SYSTEM,
# so the warning flags of painterly_tests do not apply to doctest's header.
add_library(painterly_doctest INTERFACE)
target_include_directories(painterly_doctest SYSTEM INTERFACE "${doctest_SOURCE_DIR}")
# doctest prints the operands of a CHECK with operator<<. Without this definition doctest forward-declares
# std::ostream in namespace std (doctest.h v2.4.11 lines 517-552) and MSVC then fails on a std::string_view
# operand: CI run 39016333578 (commit 6806293), job windows, error C2027 in MSVC's <__msvc_string_view.hpp>
# from src/test/test_graph.cpp:180 CHECK(mode == std::string_view("mode")). GCC with libstdc++ compiles it.
# DOCTEST_CONFIG_USE_STD_HEADERS makes doctest include <cstddef>, <ostream> and <istream> instead
# (doctest.h lines 508-516; doc/markdown/configuration.md, section "DOCTEST_CONFIG_USE_STD_HEADERS", which
# says it "should be defined globally"). INTERFACE reaches every source of every target that links
# painterly_doctest, which is what "globally" asks for.
target_compile_definitions(painterly_doctest INTERFACE DOCTEST_CONFIG_USE_STD_HEADERS)

add_executable(painterly_tests
  test_main.cpp
  test_util.cpp
  test_graph.cpp
  test_math_double3.cpp
  test_kernel_headers.cpp
  test_sampler.cpp
  test_analytic.cpp
  test_camera.cpp
  test_bounce.cpp
  test_bvh.cpp
  test_path.cpp
  test_path_trace.cpp
  test_transparent_depth.cpp
  test_data_passes.cpp
  test_scene.cpp
  test_scene_edit.cpp
  test_mesh_attributes.cpp
  test_triangle_diagnostics.cpp
  test_session.cpp
  smallpaint_camcr_ref.cpp)
target_link_libraries(painterly_tests PRIVATE
  painterly_doctest cycles_util cycles_graph painterly_kernel painterly_bvh painterly_integrator
  painterly_scene painterly_session)
painterly_target_warnings(painterly_tests)

# TQ.4 F1: every build is Release, and Release defines NDEBUG (Makefile:21), which removes each assert and kernel_assert
# (third_party/cycles/kernel/device/cpu/compat.h:20). The doctests must run them, so the sources of painterly_tests and
# the headers they include (kernel_array::fetch, the interpreter's default:, shader_manager.h) are compiled with the
# assertions on. CMake puts a target's options after the -DNDEBUG of CMAKE_CXX_FLAGS_RELEASE, so the undefine wins. The
# cycles_* libraries keep NDEBUG: their asserts (LookupTables::~LookupTables, string_printf) stay compiled out.
if(MSVC)
  target_compile_options(painterly_tests PRIVATE /UNDEBUG)
else()
  target_compile_options(painterly_tests PRIVATE -UNDEBUG)
endif()
# With NDEBUG undefined, the pragma at compat.h:10-13 (which runs only under NDEBUG) no longer silences GCC's
# -Wmaybe-uninitialized and -Wuninitialized in the vendored kernel headers (about 15 warnings from
# kernel/closure/bsdf_microfacet.h; no error). The vendored header is not edited, so GCC gets the flag here instead.
if(CMAKE_CXX_COMPILER_ID STREQUAL "GNU")
  target_compile_options(painterly_tests PRIVATE -Wno-maybe-uninitialized)
endif()

# The -ffp-contract=off canary of test_math_double3.cpp must be able to fail (TQ.2 F1). GCC and Clang contract a
# product into the addition that uses it only when the target has an FMA instruction (GCC: -ffp-contract=fast, its
# default for C++, and Clang: -ffp-contract=on), and the rest of painterly_tests is compiled with at most -msse4.2
# (src/cycles/CMakeLists.txt:63), which has none. So this one source alone is compiled with an FMA instruction set,
# and -ffp-contract=off (cmake/painterly_embree_config.cmake) is then the only thing that keeps dot() uncontracted.
# -mfma implies AVX and SSE4.2 on x86-64, and the source is an ordinary host test with no SIMD requirement of its own.
# MSVC needs no flag: /fp:precise already forbids contraction. A per-source /arch:AVX2 exists (src/cycles/CMakeLists.txt:77-83
# sets it on transform_avx2.cpp for MSVC), and test_math_double3.cpp takes none.
# No other source gets an FMA flag, so no other test's arithmetic can change.
if(CMAKE_SYSTEM_PROCESSOR MATCHES "^(x86_64|AMD64|amd64)$" AND CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
  set_source_files_properties(test_math_double3.cpp PROPERTIES COMPILE_OPTIONS "-mfma")
endif()

add_test(NAME painterly_tests COMMAND painterly_tests)

# T6.1: Cycles kernel types. The layout probe is its own library, so the layout test compares two targets that each get
# the definition set only through their own link to cycles_kernel.
option(PAINTERLY_TEST_LAYOUT_SKEW
       "Test only: compile the kernel layout probe with __KERNEL_FEATURES__=0, so the kernel layout test must fail" OFF)
add_library(painterly_test_kernel_layout_probe STATIC cycles_kernel_layout_probe.cpp)
target_link_libraries(painterly_test_kernel_layout_probe PRIVATE cycles_kernel)
if(PAINTERLY_TEST_LAYOUT_SKEW)
  target_compile_definitions(painterly_test_kernel_layout_probe PRIVATE __KERNEL_FEATURES__=0)
  # TQ.4 F3: the skew canary must be able to fail, so it is a ctest test that must fail. With
  # __KERNEL_FEATURES__=0 the probe's ShaderData is 6384 bytes against 6480 (T6.1:87-91), so the doctest exits 1 and
  # WILL_FAIL turns that into a pass.
  add_test(NAME painterly_layout_skew
           COMMAND painterly_tests "--test-case=cycles kernel layout: two translation units agree")
  set_tests_properties(painterly_layout_skew PROPERTIES WILL_FAIL TRUE)
endif()
target_sources(painterly_tests PRIVATE test_cycles_kernel_layout.cpp test_cycles_kernel_types.cpp)
target_link_libraries(painterly_tests PRIVATE cycles_kernel painterly_test_kernel_layout_probe)

# M6b B1: the empty KernelGlobalsCPU that PainterlyDeviceScene owns, and the pointer that PainterlyGlobalsCPU carries.
target_sources(painterly_tests PRIVATE test_cycles_globals.cpp)

# T6.3: Cycles' generated SVM interpreter (cycles_svm) and the stack-node doctests.
target_sources(painterly_tests PRIVATE test_cycles_svm_stack_nodes.cpp)
target_link_libraries(painterly_tests PRIVATE cycles_svm)


# T6.4: vendored shader graph, constant folding and the core shader nodes.
target_sources(painterly_tests PRIVATE test_cycles_shader_graph.cpp)
target_link_libraries(painterly_tests PRIVATE cycles_scene)

# T6.5: Cycles' SVM compiler end to end (cycles_scene, cycles_svm, PainterlyShaderManager).
target_sources(painterly_tests PRIVATE test_cycles_svm_compiler.cpp)

# T6.6: texture and texture-coordinate SVM nodes (cycles_svm) and the texture node classes (cycles_scene).
target_sources(painterly_tests PRIVATE test_cycles_svm_textures.cpp test_cycles_texture_nodes.cpp)
target_link_libraries(painterly_tests PRIVATE cycles_svm cycles_scene)

# T6.7: closure SVM nodes, the BSDF lookup tables and the painterly closure collector (cycles_svm, cycles_scene).
target_sources(painterly_tests PRIVATE test_cycles_svm_closures.cpp)

# V1X-VOLUMEPASS (D6): a volume-only shader is one transparent lobe (cycles_svm, cycles_scene).
target_sources(painterly_tests PRIVATE test_volume_only.cpp)

# M6b N11: the lobe lists of the seven BSDF and emission nodes of batch 11 (cycles_svm, cycles_scene).
target_sources(painterly_tests PRIVATE test_cycles_svm_batch_11.cpp)

# M6b N12: the lobe lists of the Mix and Add Shader and the world radiance of the Background node
# (cycles_svm, cycles_scene).
target_sources(painterly_tests PRIVATE test_cycles_svm_batch_12.cpp)

# V1X-N14: the SVM cases of the five texture nodes of batch 14 (cycles_svm, which the case table is generated in).
target_sources(painterly_tests PRIVATE test_cycles_svm_batch_14.cpp)
target_link_libraries(painterly_tests PRIVATE cycles_svm)

# V1X-N17: the Blackbody, Wavelength and Vector Rotate SVM cases and the Blackbody and RGB to BW constant folds
# (cycles_svm, cycles_scene).
target_sources(painterly_tests PRIVATE test_cycles_svm_batch_17.cpp)
# V1X-N18: the SVM cases of Fresnel, Layer Weight, Object Info and Camera Data (cycles_svm).
target_sources(painterly_tests PRIVATE test_cycles_svm_batch_18.cpp)
# V1X-ATTRS: the Vertex Color SVM case on a mesh's colour attributes (cycles_svm, painterly_scene).
target_sources(painterly_tests PRIVATE test_cycles_svm_batch_20.cpp)
# V1X-N21: the Normal, Light Falloff, Radial Tiling, Gabor, Curves Info and Point Info SVM cases
# (cycles_svm).
target_sources(painterly_tests PRIVATE test_cycles_svm_batch_21.cpp)
# V1X-VECTRANSFORM: the NODE_VECTOR_TRANSFORM SVM case, all 27 type and space combinations (cycles_svm).
target_sources(painterly_tests PRIVATE test_cycles_svm_batch_24.cpp)
target_sources(painterly_tests PRIVATE test_cycles_svm_batch_25.cpp)
target_sources(painterly_tests PRIVATE test_cycles_svm_batch_32.cpp)
# V1X-N23: the Metallic BSDF (cycles_svm): its encoded closure, the F82 and physical conductor lobes.
target_sources(painterly_tests PRIVATE test_cycles_svm_batch_23.cpp)
# V1X-N27: the Sky Texture SVM case, Preetham and Hosek-Wilkie, through the compiler and svm_eval_nodes
# (cycles_svm, cycles_scene).
target_sources(painterly_tests PRIVATE test_cycles_svm_batch_27.cpp)
# V1X-N31: the Raycast shim (painterly/kernel/bvh/raytrace_shim.h): scene_intersect, scene_intersect_local and
# shader_setup_from_ray over painterly's BVH (cycles_svm, painterly_scene).
target_sources(painterly_tests PRIVATE test_cycles_raytrace_shim.cpp)
# V1X-NODES batch 31: NODE_RAYCAST run by svm_eval_nodes() over a painterly device scene (cycles_svm,
# painterly_scene).
target_sources(painterly_tests PRIVATE test_cycles_svm_batch_31.cpp)
target_sources(painterly_tests PRIVATE test_light_path.cpp)
# V1X-LIGHTPATHS: Filter Glossy (the closure blur and min_ray_pdf) and the Caustics values (cycles_svm, painterly_scene).
target_sources(painterly_tests PRIVATE test_light_paths.cpp)
target_link_libraries(painterly_tests PRIVATE cycles_svm cycles_scene)
# V1X-NORMALMAP (node batch 19): the tangent-space Normal Map and the UV-map Tangent SVM cases (cycles_svm).
target_sources(painterly_tests PRIVATE test_cycles_svm_batch_19.cpp)

# T6.8: image texture SVM nodes (cycles_svm) and the in-memory ImageManager (cycles_scene).
target_sources(painterly_tests PRIVATE test_cycles_svm_images.cpp)
target_link_libraries(painterly_tests PRIVATE cycles_svm cycles_scene)

# M6b B10: PainterlyScene::add_image, the image manager of the host scene and the device update's image arrays (painterly_scene).
target_sources(painterly_tests PRIVATE test_scene_image.cpp)

# M6b B6: the graph of Scene.add_shader, built with Cycles' own calls and rendered bit for bit against its constant
# equivalent (cycles_scene, painterly_scene).
target_sources(painterly_tests PRIVATE test_shader_api.cpp)

# M6b B3: the ShaderData of a painterly hit (painterly/kernel/svm/shader_data.h), the Cycles arrays the device scene
# fills for it, and the Texture Coordinate node evaluated on it (cycles_svm, cycles_scene).
target_sources(painterly_tests PRIVATE test_svm_shader_data.cpp test_svm_tex_coord_hits.cpp)

# V1X-BACKFACE: the SVM's back-face convention (SPEC §6 "Back faces"): the setup's flag and negated normals, Fresnel on a
# back face, and the glass lobe's authored IOR (cycles_svm, cycles_scene).
target_sources(painterly_tests PRIVATE test_backface.cpp)
target_link_libraries(painterly_tests PRIVATE cycles_svm cycles_scene)

# M8-FIX-CAMZ: the Cycles camera of the Texture Coordinate node (its z sign and Window), device_update_cycles.
target_sources(painterly_tests PRIVATE test_camera_cycles.cpp)

# M6b B2: PainterlyScene's Cycles host scene and the shader manager in device_update (cycles_scene, cycles_svm).
target_sources(painterly_tests PRIVATE test_cycles_shader_manager.cpp)

# M6a-FIX-TQ4a (TQ.4 F2, F14): an opcode the SVM cannot run is an error, and the generated case table and binder are checked.
target_sources(painterly_tests PRIVATE test_cycles_svm_unsupported.cpp)

# M6b B1 (TQ.4 F6(c), step 8 of the card): ccl=painterly is PRIVATE to the targets whose sources include a Cycles file that
# needs the bare token. Four of the sources above include scene/shader_nodes.h.
target_compile_definitions(painterly_tests PRIVATE ccl=painterly)

# V1X-GLOSSY: the cycles-sampled glossy lobes in bounce = cycles (painterly/kernel/closure/cycles_sampled.h, cycles_svm).
target_sources(painterly_tests PRIVATE test_cycles_sampled.cpp)
target_sources(painterly_tests PRIVATE test_cycles_shaped.cpp)

# Sheen LTC table through the kernel data (sheen gap E): upload and read as Cycles does.
target_sources(painterly_tests PRIVATE test_cycles_sheen_table.cpp)

# V1X-TRANSMISSION: the Cycles-sampled glass and refraction closures in bounce = cycles.
target_sources(painterly_tests PRIVATE test_cycles_glass.cpp)

# M6b B4: the SVM in painterly_trace_pixel (painterly/kernel/svm/hit_material.h), the node materials' renders against
# their constant equivalents, and the per-hit lobes against an independent SVM run (cycles_svm, cycles_scene).
target_sources(painterly_tests PRIVATE test_svm_path.cpp)

# V1X-BUMP: compact ray differentials (camera, hit transfer, bounce widening).
target_sources(painterly_tests PRIVATE test_ray_differentials.cpp)

# V1X-LOBENORMAL: each lobe carries its closure normal, and the bounce uses it (SPEC §6, "Lobe normal").
target_sources(painterly_tests PRIVATE test_lobe_normal.cpp)

# V1X-DISPBUMP: a linked Material Output Displacement is Cycles' bump_from_displacement (SPEC §6, "Displacement as bump").
target_sources(painterly_tests PRIVATE test_displacement_bump.cpp)

# M6b B5: the world shader on a miss (painterly/kernel/svm/background_shader.h): a Background or Gradient world evaluated by
# the SVM, and the constant radiance without one (cycles_svm, cycles_scene).
target_sources(painterly_tests PRIVATE test_svm_world.cpp)
# V1X-NODES batch 28: the Sky Texture's Nishita types: the SkyLoader through the shim ImageManager, NODE_TEX_SKY against
# sky_radiance_nishita and the OSL compile that throws (cycles_svm, cycles_scene, cycles_sky), and a Sky world through
# PainterlyScene's device update (painterly_scene).
target_sources(painterly_tests PRIVATE test_cycles_svm_batch_28.cpp test_svm_world_sky.cpp)

# V1X-NODES batch 29 (IES Texture, binding revision 3): the IES slots of the core (shim/scene/light.cpp) and the IES
# Texture node's SVM evaluation (NODE_IES, svm_node_ies) against kernel_ies_interp, exact, on the fixture
# tests/data/ies/painterly_fixture.ies (cycles_svm, cycles_scene).
target_sources(painterly_tests PRIVATE test_scene_ies.cpp)
set_source_files_properties(test_scene_ies.cpp PROPERTIES COMPILE_DEFINITIONS
  "PAINTERLY_IES_FIXTURE=\"${PROJECT_SOURCE_DIR}/tests/data/ies/painterly_fixture.ies\"")

# V1X-HOLDOUT (D7): a Holdout surface has no lobe and ends its path with its emission (painterly/kernel/svm,
# painterly/kernel/integrator/path.h), against the reference geometry (cycles_svm, cycles_scene).
target_sources(painterly_tests PRIVATE test_holdout.cpp)
target_sources(painterly_tests PRIVATE test_ray_portal.cpp)

# Research note R2 (docs/research/R2-render-performance.md): the render benchmark. Not a test (no doctest, no add_test)
# and not built by `make build` (EXCLUDE_FROM_ALL): `make bench` builds and runs it. It keeps NDEBUG, as the module does,
# so it times what a user renders.
add_executable(painterly_bench EXCLUDE_FROM_ALL bench_render.cpp)
target_link_libraries(painterly_bench PRIVATE
  cycles_util cycles_graph cycles_kernel cycles_svm cycles_scene painterly_kernel painterly_bvh painterly_integrator
  painterly_scene)
painterly_target_warnings(painterly_bench)
target_compile_definitions(painterly_bench PRIVATE ccl=painterly)
