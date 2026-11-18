BUILD_DIR ?= build/dev
# The project virtual environment (Python 3.13, `make env`). Override it when the environment lives elsewhere,
# as it does in the offline worker clones: VENV=/path/to/.venv.
VENV ?= .venv
BLENDER_VERSION ?= 5.2.2
# Absolute, so that the tests and painterly_analysis resolve it against this checkout even when they are imported
# from a shared environment elsewhere (a worker clone borrows MAIN/.venv). With the defaults this is the same path
# the relative value already resolved to, because both readers resolve a relative value against the repo root.
export PAINTERLY_BUILD_DIR = $(abspath $(BUILD_DIR))
export PATH := $(abspath $(VENV)/bin):$(PATH)
# Where `make blender` installs the executable. Nothing touches the network at parse time.
BLENDER ?= $(abspath .cache/blender/blender-$(BLENDER_VERSION)-linux-x64/blender)
export BLENDER
# Extra CMake options appended to the configure commands of `build` and `oracle`. The offline worker clones use it to
# point FetchContent at the prepared dependency sources, e.g.
# CMAKE_ARGS="-DFETCHCONTENT_FULLY_DISCONNECTED=ON -DFETCHCONTENT_SOURCE_DIR_EMBREE=... -DFETCHCONTENT_SOURCE_DIR_DOCTEST=...".
# Empty by default, so CI configures exactly as before.
CMAKE_ARGS ?=

# The configure command of `build` and `oracle`. $(1) is the build directory; the CMake options follow.
PAINTERLY_CONFIGURE = cmake -S . -B $(1) -G Ninja -DCMAKE_BUILD_TYPE=Release -DPython_EXECUTABLE=$(abspath $(VENV)/bin/python)

# A prepared dependency source tree can be read-only, as MAIN/.cache/src/ is. Embree's CMakeLists.txt writes generated
# headers (kernels/config.h, kernels/hash.h, include/embree4/rtcore_config.h and the export maps) into its own source
# tree, so CMake cannot configure from a read-only copy. For every read-only -DFETCHCONTENT_SOURCE_DIR_<name> in
# $(CMAKE_ARGS), copy the tree into $(1)/_deps-src/<name> once and configure from the copy. The default ($(CMAKE_ARGS)
# empty) takes the other branch and runs no staging at all, so the command line is unchanged.
define PAINTERLY_STAGE_READONLY_SOURCES
set -e; set --; for a in $(CMAKE_ARGS); do case "$$a" in -DFETCHCONTENT_SOURCE_DIR_*=*) n=$${a#-DFETCHCONTENT_SOURCE_DIR_}; n=$${n%%=*}; d=$${a#*=}; if [ -d "$$d" ] && [ ! -w "$$d" ]; then s="$(1)/_deps-src/$$n"; if [ ! -e "$$s" ]; then mkdir -p "$$(dirname "$$s")"; cp -a "$$d" "$$s"; chmod -R u+w "$$s"; fi; a="-DFETCHCONTENT_SOURCE_DIR_$$n=$$s"; fi;; esac; set -- "$$@" "$$a"; done
endef

.PHONY: bench env env-blender blender build demo-assets oracle wheel extension reference-blend blender-it blender-it-zip test-cpp test-py test test-slow test-blender lint format audit vendor-check check clean

# `uv sync` is exact by default and removes every package outside the groups it is given, so `make env` would uninstall the blender group's bpy that `make env-blender` installed; `--inexact` is uv's "Do not remove extraneous packages present in the environment" (`uv sync --help`).
env:
	uv sync --locked --group dev --group analysis --inexact

env-blender:
	uv sync --locked --group dev --group analysis --group blender

# Fetches and verifies Blender BLENDER_VERSION (5.2.2 by default) under .cache/blender/ and prints the executable's path.
# A second run only verifies.
blender:
	$(VENV)/bin/python tools/fetch_blender.py --version $(BLENDER_VERSION)

build:
	$(if $(strip $(CMAKE_ARGS)),$(call PAINTERLY_STAGE_READONLY_SOURCES,$(BUILD_DIR)); $(call PAINTERLY_CONFIGURE,$(BUILD_DIR)) "$$@",$(call PAINTERLY_CONFIGURE,$(BUILD_DIR)) $(CMAKE_ARGS))
	cmake --build $(BUILD_DIR)

# The experiments' oracle, built alone into .cache/oracle-build. `make clean` does not touch it, so the renders
# in .cache/renders stay valid. Run experiments with PAINTERLY_BUILD_DIR=.cache/oracle-build.
ORACLE_BUILD_DIR ?= .cache/oracle-build
oracle:
	$(if $(strip $(CMAKE_ARGS)),$(call PAINTERLY_STAGE_READONLY_SOURCES,$(ORACLE_BUILD_DIR)); $(call PAINTERLY_CONFIGURE,$(ORACLE_BUILD_DIR)) -DPAINTERLY_BUILD_MODULE=OFF -DPAINTERLY_BUILD_TESTS=OFF "$$@",$(call PAINTERLY_CONFIGURE,$(ORACLE_BUILD_DIR)) -DPAINTERLY_BUILD_MODULE=OFF -DPAINTERLY_BUILD_TESTS=OFF $(CMAKE_ARGS))
	cmake --build $(ORACLE_BUILD_DIR) --target smallpaint_oracle

# The stable-ABI wheel (cp312-abi3) in dist/. scikit-build-core builds it in build/<wheel tag>, apart from build/dev.
wheel:
	uv build --wheel --out-dir dist/

test-cpp: build
	ctest --test-dir $(BUILD_DIR) --output-on-failure

# `pytest` with no path runs tests/blender too. Its B11 parity tests need the reference .blend. When the Blender
# executable is already installed (the wrapper's BLENDER), reference-blend runs first, so they run in a fresh tree
# too and do not skip in `check`. Without it they skip with the reason, and `make test` never fetches Blender (CI runs it).
# The guard is evaluated when make parses this file; a prerequisite that is listed is built before the stage, under -j too.
test-py: build $(if $(wildcard $(BLENDER)),reference-blend)
	$(VENV)/bin/python -m pytest -m "not slow" -q

test: test-cpp test-py

# The render benchmark of docs/research/R2-render-performance.md: three scenes built in code, timed `--reps` times (median,
# min, max, and a hash of the film for bit-identity across builds), or profiled per phase with --mode profile. Not part
# of `test` or `check`. Example: make bench BENCH_ARGS="--mode profile --scene cornell".
BENCH_ARGS ?=
bench: build
	cmake --build $(BUILD_DIR) --target painterly_bench
	$(BUILD_DIR)/src/test/painterly_bench $(BENCH_ARGS)

test-slow: build
	$(VENV)/bin/python -m pytest -q

# The Blender add-on tests. They import bpy, which only `make env-blender` installs, and the built _painterly
# module that `build` provides. This target depends on `reference-blend` and exports PAINTERLY_REQUIRE_REFERENCE_BLEND=1,
# so the B11 parity tests fail, not skip, when the .blend is missing (TQ.7 TESTS-1).
test-blender: export PAINTERLY_REQUIRE_REFERENCE_BLEND = 1
test-blender: build reference-blend
	$(VENV)/bin/python -m pytest tests/blender -q

# The demo scenes as the bundled asset library (V1X-EXACT-10): build/assets/painterly_demo_scenes.blend and its
# catalog, built by tools/make_demo_assets.py in Blender. `extension` packs build/assets/ into the zip's assets/
# folder when it exists, and does not require it: `blender-it` and the release path need demo-assets first.
# Like `reference-blend`, it fetches Blender only when the executable is missing.
demo-assets: build
	@test -x $(BLENDER) || $(MAKE) blender
	$(BLENDER) -b --factory-startup --python-exit-code 1 --python tools/make_demo_assets.py -- $(BUILD_DIR) build/assets

# The extension zip in dist/ (T4.4): stage src/blender/addon/ plus the painterly-core wheel, rewrite the staged
# manifest, and run `blender --command extension build --split-platforms`. The zip path goes to
# build/extension/zip_path.txt, which `blender-it` reads. The wheel is `make wheel`'s (`uv build`), or the project's
# own build backend, scikit-build-core, when `uv` is absent; with neither, no zip is written and `blender-it` skips.
#
# The card's `extension: blender` fetches Blender first. That fetch needs the network, which is host-only (R1), and
# $(BLENDER) defaults to the path it installs to, so it runs only when that executable is missing: an offline clone
# passes BLENDER=<prepared install> and fetches nothing.
extension:
	@test -x $(BLENDER) || $(MAKE) blender
	$(VENV)/bin/python tools/build_extension.py --blender $(BLENDER)

# The reference scene of SPEC §9 authored in Blender (T5.4): build/scenes/smallpaint_reference.blend, generated
# and not committed (tests/data/scenes/README.md). --python-exit-code 1 makes a raising script fail the target,
# including its generation-time socket assertion. Like `extension`, it fetches Blender only when the executable is
# missing, so an offline clone that passes BLENDER=<prepared install> fetches nothing.
reference-blend: build
	@test -x $(BLENDER) || $(MAKE) blender
	$(BLENDER) -b --factory-startup --python-exit-code 1 --python tools/make_reference_scene.py -- $(BUILD_DIR) build/scenes/smallpaint_reference.blend

# The zip that blender-it installs carries the demo library. demo-assets is an explicit prerequisite of this
# target, so it finishes before the zip is packed under `make -j` too, and the recipe runs `extension` as a
# sub-make; `extension` alone keeps no Blender requirement, so `make extension` packs no assets (EXACT-10).
blender-it-zip: demo-assets
	$(MAKE) extension

# The end-to-end integration test of T4.4: install the zip into an isolated Blender profile, render the reference
# scene through the installed extension, and compare with the oracle bit for bit. `build` provides the
# smallpaint_oracle that the test runs. Without a zip (no wheel can be built) the test skips, so this target is green.
# T5.4's parity test (tests/blender_it/test_reference_blend.py) needs the .blend, so reference-blend comes first.
blender-it: blender-it-zip build reference-blend
	$(VENV)/bin/python -m pytest tests/blender_it -m slow -q

lint:
	$(VENV)/bin/ruff check .
	$(VENV)/bin/ruff format --check .
	git ls-files --cached --others --exclude-standard 'src/*.cpp' 'src/*.h' | xargs -r $(VENV)/bin/clang-format --dry-run --Werror

format:
	$(VENV)/bin/ruff format .
	git ls-files --cached --others --exclude-standard 'src/*.cpp' 'src/*.h' | xargs -r $(VENV)/bin/clang-format -i

audit: build
	@test -n "$(firstword $(wildcard $(BUILD_DIR)/src/blender/_painterly*.so))" || { echo "audit: no _painterly*.so under $(BUILD_DIR)/src/blender" >&2; exit 1; }
	$(VENV)/bin/python tools/symbol_audit.py $(firstword $(wildcard $(BUILD_DIR)/src/blender/_painterly*.so))

# The symbol audit and the vendor check run once each, inside test-py (tests/core/test_symbol_audit.py and
# tests/core/test_vendored.py, which CI's `make test` also runs). `make audit` and `make vendor-check` run them
# alone (TQ.1 F15).
check: lint build test

# Offline check that third_party/cycles matches VENDORED.toml (T3.1); no network access.
vendor-check:
	$(VENV)/bin/python tools/vendor_sync.py check

clean:
	rm -rf build
