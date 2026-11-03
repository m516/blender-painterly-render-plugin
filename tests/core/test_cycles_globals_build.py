"""The build gives each translation unit the kernel definition set it needs, and no more (M6b B1).

Two checks read the compile commands that ninja would run (`ninja -t commands`) for one
object file each:

- `__MAX_CLOSURE__` reaches painterly_bvh, which links cycles_util only, so the
  definition comes from cycles_util (TQ.4 F3, docs/audits/TQ.4.md:45), not cycles_kernel.
- `ccl=painterly` (the bare token of Cycles' scene/shader_nodes.h:992) is defined for
  painterly_scene and not inherited by the module (TQ.4 F6(c), docs/audits/TQ.4.md:48).
"""

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

# CMake writes the cache entry of the knob the configure was given:
# `PAINTERLY_MAX_CLOSURE:STRING=<value>`.
KNOB_PATTERN = re.compile(r"^PAINTERLY_MAX_CLOSURE:[A-Z]+=(.*)$", re.MULTILINE)


def find_ninja() -> str:
    """ninja next to sys.executable first (the venv's bin), then on PATH."""
    beside = Path(sys.executable).parent / "ninja"
    if beside.exists():
        return str(beside)
    found = shutil.which("ninja")
    if found is None:
        pytest.skip("ninja is not installed")
    return found


def compile_command(build_dir: Path, obj: str) -> str:
    """The full compile command that builds the object file `obj` (relative to build_dir).

    The assertion that the listing is not empty makes a renamed object path fail, instead of
    passing vacuously.
    """
    result = subprocess.run(
        [find_ninja(), "-C", str(build_dir), "-t", "commands", obj],
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip(), f"ninja -t commands printed nothing for {obj}"
    commands = [
        line
        for line in result.stdout.splitlines()
        if re.search(rf"-o\s+{re.escape(obj)}(\s|$)", line)
    ]
    assert len(commands) == 1, f"expected one compile command for {obj}, got {len(commands)}"
    return commands[0]


def knob_value(build_dir: Path) -> str:
    """PAINTERLY_MAX_CLOSURE of the configured build (the cache entry `cmake -LA -N` lists)."""
    match = KNOB_PATTERN.search((build_dir / "CMakeCache.txt").read_text(encoding="utf-8"))
    assert match is not None, "CMakeCache.txt has no PAINTERLY_MAX_CLOSURE entry"
    return match.group(1)


def test_max_closure_reaches_a_cycles_util_consumer_without_cycles_kernel(build_dir: Path) -> None:
    """painterly_bvh links cycles_util only: embree.cpp gets __MAX_CLOSURE__ and no
    -fno-strict-aliasing."""
    command = compile_command(
        build_dir, "src/painterly/bvh/CMakeFiles/painterly_bvh.dir/embree.cpp.o"
    )
    # The expected value is the knob of this build, so a build that sets the knob still passes.
    assert f"-D__MAX_CLOSURE__={knob_value(build_dir)}" in command.split()
    assert "-fno-strict-aliasing" not in command.split()


def test_the_module_does_not_inherit_the_ccl_macro(build_dir: Path) -> None:
    """python.cpp has no -Dccl=painterly; painterly_scene's device_scene.cpp defines it."""
    module = compile_command(build_dir, "src/blender/CMakeFiles/_painterly.dir/python.cpp.o")
    assert "-Dccl=painterly" not in module.split()
    scene = compile_command(
        build_dir, "src/painterly/scene/CMakeFiles/painterly_scene.dir/device_scene.cpp.o"
    )
    assert "-Dccl=painterly" in scene.split()
