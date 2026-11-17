"""The exact reference is built through Blender's interface only (V1X-EXACT-08, proposal §4).

``tools/make_exact_reference.py`` must author the SPEC §9 scene with the operators and the panel
properties a user has. This file checks that rule four ways:

1. Every Painterly panel is drawn against a recording layout, and the ``(struct, property)`` pairs
   it draws are collected. A property a panel does not draw cannot be set in the interface.
2. The builder's file is built (in a child process, so this process keeps its add-on state), and
   every Painterly-owned property (``scene.painterly``, ``object.painterly``, ``light.painterly``,
   ``camera.painterly``) that differs from its default is in the set of (1). A preset may set a
   property that a panel draws, and an artist can then see and change it.
3. No datablock of the built file has a custom property. A custom property is not something an
   artist can set in Blender's interface.
4. The builder's source has none of ``from_pydata``, ``bpy.data.meshes.new`` and ``matrix_world =``,
   the three ways to bypass the interface that the proposal forbids.

A mutant that sets an undrawn property, a custom property or a matrix must fail one of the four.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
BUILDER = REPO_ROOT / "tools" / "make_exact_reference.py"
ADDON_DIR = REPO_ROOT / "src" / "blender" / "addon"
# PAINTERLY_BUILD_DIR is exported by the Makefile; a relative value is resolved against the repo
# root.
BUILD_DIR = Path(os.environ.get("PAINTERLY_BUILD_DIR", "build/dev"))
if not BUILD_DIR.is_absolute():
    BUILD_DIR = REPO_ROOT / BUILD_DIR

# The source patterns the proposal forbids (§4, the builder restricted to UI-reachable calls).
FORBIDDEN_SOURCE = ("from_pydata", "bpy.data.meshes.new", "matrix_world =")

# The subprocess that builds the file, inspects it and reports what it found, as JSON on stdout.
# It runs under the project's bpy, with the add-on registered from src/blender/addon as the package
# ``painterly``, so the panels and the properties are the add-on's own.
INSPECT = r"""
import importlib, importlib.util, json, sys
from pathlib import Path
from types import SimpleNamespace

import bpy

addon_dir = Path(sys.argv[1])
build_dir = Path(sys.argv[2])
blend = Path(sys.argv[3])
sys.path.insert(0, str(build_dir / "src" / "blender"))
spec = importlib.util.spec_from_file_location(
    "painterly", addon_dir / "__init__.py", submodule_search_locations=[str(addon_dir)]
)
package = importlib.util.module_from_spec(spec)
sys.modules["painterly"] = package
spec.loader.exec_module(package)
package.register()
ui = importlib.import_module("painterly.ui")


class Records:
    def __init__(self):
        self.pairs = set()

    def prop(self, data, name, **kwargs):
        self.pairs.add((data.bl_rna.identifier, name))

    def row(self, **kwargs):
        return self

    def column(self, **kwargs):
        return self

    def __getattr__(self, name):
        def ignore(*args, **kwargs):
            return None

        return ignore


class Panel:
    def __init__(self):
        self.layout = Records()


bpy.ops.wm.open_mainfile(filepath=str(blend))
scene = bpy.context.scene
drawn = set()
view_layer = bpy.context.view_layer
contexts = [
    SimpleNamespace(scene=scene, view_layer=view_layer, engine="PAINTERLY", object=None,
                    light=None, camera=None)
]
for obj in bpy.data.objects:
    contexts.append(SimpleNamespace(
        scene=scene, view_layer=view_layer, engine="PAINTERLY", object=obj,
        light=obj.data if obj.type == "LIGHT" else None,
        camera=obj.data if obj.type == "CAMERA" else None,
    ))
panel_classes = (
    ui.classes
    + ui.view_layer_classes
    + ui.camera_classes
    + ui.object_classes
    + ui.light_data_classes
)
for cls in panel_classes:
    for ctx in contexts:
        if not cls.poll(ctx):
            continue
        panel = Panel()
        cls.draw(panel, ctx)
        drawn |= panel.layout.pairs

owned = []
for owner in [scene, *bpy.data.objects, *bpy.data.lights, *bpy.data.cameras]:
    group = getattr(owner, "painterly", None)
    if group is None:
        continue
    for prop in group.bl_rna.properties:
        if prop.identifier == "rna_type" or prop.type in ("POINTER", "COLLECTION"):
            continue
        value = getattr(group, prop.identifier)
        default = getattr(prop, "default_array", None)
        if default is not None and len(default):
            default = tuple(prop.default_array)
        else:
            default = prop.default
        if hasattr(value, "__len__") and not isinstance(value, str):
            value = tuple(value)
        if default is not None and hasattr(default, "__len__") and not isinstance(default, str):
            default = tuple(default)
        if isinstance(value, float) or isinstance(default, float):
            differs = abs(float(value) - float(default)) > 0.0
        else:
            differs = value != default
        # data_version is the file's own bookkeeping (presets.py:31), written by version_update.
        if differs and prop.identifier != "data_version":
            owned.append([group.bl_rna.identifier, prop.identifier])

custom = {}
for collection in (bpy.data.objects, bpy.data.meshes, bpy.data.materials, bpy.data.lights,
                   bpy.data.cameras, bpy.data.scenes):
    for datablock in collection:
        keys = [key for key in datablock.keys() if key != "painterly" and not key.startswith("_")]
        if keys:
            custom[datablock.name] = keys

print(json.dumps({
    "drawn": sorted([list(pair) for pair in drawn]),
    "owned_non_default": sorted(owned),
    "custom": custom,
}))
"""


def _python() -> str:
    """The interpreter of this test run, which has bpy (``make env-blender``)."""
    return sys.executable


@pytest.fixture(scope="module")
def built_report(tmp_path_factory) -> dict:
    """Build the file with the builder and inspect it, in child processes."""
    workdir = tmp_path_factory.mktemp("ui-only")
    blend = workdir / "exact_reference.blend"
    build = subprocess.run(
        [
            _python(),
            "-I",
            str(BUILDER),
            "--",
            str(BUILD_DIR),
            str(blend),
        ],
        capture_output=True,
        text=True,
        cwd=workdir,
        env=dict(os.environ),
    )
    if build.returncode != 0:
        raise AssertionError(
            f"the builder failed: status {build.returncode}\n"
            f"stdout:\n{build.stdout}\nstderr:\n{build.stderr}"
        )
    inspect = subprocess.run(
        [_python(), "-c", INSPECT, str(ADDON_DIR), str(BUILD_DIR), str(blend)],
        capture_output=True,
        text=True,
        cwd=workdir,
        env=dict(os.environ),
    )
    if inspect.returncode != 0:
        raise AssertionError(
            f"the inspection failed: status {inspect.returncode}\n"
            f"stdout:\n{inspect.stdout}\nstderr:\n{inspect.stderr}"
        )
    return json.loads(inspect.stdout.strip().splitlines()[-1])


def test_the_builder_source_has_no_way_around_the_interface() -> None:
    """(4): the builder's source has none of the three forbidden patterns."""
    source = BUILDER.read_text(encoding="utf-8")
    for pattern in FORBIDDEN_SOURCE:
        assert pattern not in source, f"the builder uses {pattern!r}, which bypasses the interface"


def test_every_painterly_setting_that_differs_from_its_default_is_drawn(built_report: dict) -> None:
    """(1) and (2): each non-default Painterly property of the built file is drawn by a panel."""
    drawn = {tuple(pair) for pair in built_report["drawn"]}
    owned = [tuple(pair) for pair in built_report["owned_non_default"]]
    assert owned, "the builder sets no Painterly property, so the check is vacuous"
    undrawn = [pair for pair in owned if pair not in drawn]
    assert not undrawn, f"Painterly properties set but never drawn by a panel: {undrawn}"


def test_the_panels_draw_the_properties_the_proposal_needs(built_report: dict) -> None:
    """(1): the panels draw the properties of the object, light and camera steps of the guide."""
    drawn = {tuple(pair) for pair in built_report["drawn"]}
    for pair in [
        ("PainterlyObjectSettings", "shape"),
        ("PainterlyObjectSettings", "sphere_radius"),
        ("PainterlyObjectSettings", "plane_normal"),
        ("PainterlyObjectSettings", "plane_offset"),
        ("PainterlyLightSettings", "ghost"),
        ("PainterlyCameraSettings", "smallpaint_camera"),
    ]:
        assert pair in drawn, f"no panel draws {pair}"


def test_the_built_file_has_no_custom_properties(built_report: dict) -> None:
    """(3): no datablock of the built file carries a custom property."""
    assert built_report["custom"] == {}, (
        f"custom properties on {sorted(built_report['custom'])}: an artist cannot set those"
    )
