# Development.SABIModule is required for nanobind's STABLE_ABI option: without it nanobind silently builds a non-stable-ABI module.
find_package(Python 3.12 REQUIRED COMPONENTS Interpreter Development.Module Development.SABIModule)

execute_process(
  COMMAND "${Python_EXECUTABLE}" -m nanobind --cmake_dir
  OUTPUT_STRIP_TRAILING_WHITESPACE OUTPUT_VARIABLE nanobind_ROOT)
find_package(nanobind CONFIG REQUIRED)

# NOMINSIZE: without it nanobind adds -Os to the module target, which would slow the kernel code compiled into it.
# NB_SUPPRESS_WARNINGS: nanobind's and Python's include directories are SYSTEM, so the warning flags of _painterly report
# only python.cpp and selftest.cpp (nanobind's headers are not -Wshadow clean).
nanobind_add_module(_painterly STABLE_ABI NB_STATIC NB_DOMAIN painterly NOMINSIZE NB_SUPPRESS_WARNINGS python.cpp selftest.cpp)
# The wheel build reports its own version (tools/wheel_version.py: a development build has a distinct one, the build
# id that register() compares with the add-on's build_id.BUILD_ID). scikit-build-core sets SKBUILD_PROJECT_VERSION_FULL
# to the version as written; SKBUILD_PROJECT_VERSION keeps only the release segment (1.0.0 for 1.0.0.dev710+g...). A
# plain CMake build has neither and reports the project()'s version.
if(DEFINED SKBUILD_PROJECT_VERSION_FULL AND NOT SKBUILD_PROJECT_VERSION_FULL STREQUAL "")
  set(PAINTERLY_BUILD_VERSION "${SKBUILD_PROJECT_VERSION_FULL}")
else()
  set(PAINTERLY_BUILD_VERSION "${PROJECT_VERSION}")
endif()
target_compile_definitions(_painterly PRIVATE PAINTERLY_VERSION="${PAINTERLY_BUILD_VERSION}")
# The selftest's ray goes through painterly_bvh, which painterly_kernel (the header-only kernel INTERFACE target,
# TQ.1 F13) links together with cycles_util (T3.22). The RTC_DEVICE_PROPERTY_TASKING_SYSTEM probe keeps its one
# rtcNewDevice(nullptr) and reads RTC_VERSION_STRING, so painterly_embree stays linked for it. painterly_session
# brings painterly_scene and painterly_integrator (the Python Scene and Session).
target_link_libraries(_painterly PRIVATE painterly_session painterly_kernel painterly_embree)
painterly_target_warnings(_painterly)

# Linux and macOS export only PyInit__painterly. Hidden visibility (root CMakeLists) covers most symbols; the version
# script and the exported-symbols list below also drop those marked visible, such as nanobind's NB_EXPORT classes.
if(CMAKE_SYSTEM_NAME STREQUAL "Linux")
  # Embree's vtables reference __cxa_pure_virtual only weakly, so the static libstdc++ member would not be linked and the
  # weak import would bind to the host process's libstdc++. A strong reference links our own copy (made local by --exclude-libs).
  target_link_options(_painterly PRIVATE
    -static-libstdc++ -static-libgcc
    -Wl,--exclude-libs,ALL
    -Wl,-u,__cxa_pure_virtual
    -Wl,--version-script=${CMAKE_CURRENT_SOURCE_DIR}/exports.map)
elseif(APPLE)
  target_link_options(_painterly PRIVATE
    -Wl,-exported_symbols_list,${CMAKE_CURRENT_SOURCE_DIR}/exports_macos.txt)
endif()
# Windows: no .def file. The module exports PyInit__painterly and the members of nanobind's two NB_EXPORT exception
# classes (__declspec(dllexport), nanobind nb_defs.h:27), which tools/symbol_audit.py allows (T2.9).

install(TARGETS _painterly LIBRARY DESTINATION .)
