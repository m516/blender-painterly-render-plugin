"""The bundled demo asset library, installed and used through Blender (V1X-EXACT-10).

``tools/make_demo_assets.py`` (``make demo-assets``) builds ``painterly_demo_scenes.blend`` and its
catalog, and ``make extension`` packs them into the zip's ``assets/`` folder. The tests here install
that zip in an isolated Blender profile, and check:

- the installed add-on registers the library "Painterly Demo Scenes", whose directory exists and
  holds the file and the catalog (``src/blender/addon/assets.py``);
- the file's four scenes are assets in the catalog ``Painterly/Demo Scenes``, each with a
  description and a preview;
- the scene "Smallpaint Reference (GUI)", appended into a new file, renders bit for bit like the
  oracle at 64 px and 4 passes: EXACT-08's fast T1 test (``test_exact_reference_blend.py``) applied
  to the library's copy of the file.

The tests are slow and skip when their inputs are missing: no Blender executable at ``$BLENDER``, no
``build/extension/zip_path.txt``, or no ``build/assets`` (``make demo-assets``).
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
TESTS_DIR = Path(__file__).resolve().parent
APPEND_SCRIPT = TESTS_DIR / "append_demo_scene.py"
INSPECT_SCRIPT = TESTS_DIR / "demo_assets_inspect.py"
# `make demo-assets` writes the library here (tools/make_demo_assets.py).
ASSETS_BUILD_DIR = REPO_ROOT / "build" / "assets"
LIBRARY_BLEND = ASSETS_BUILD_DIR / "painterly_demo_scenes.blend"
CATALOG_FILE = ASSETS_BUILD_DIR / "blender_assets.cats.txt"
# The library's name and its catalog path, as src/blender/addon/assets.py and the builder name them.
LIBRARY_NAME = "Painterly Demo Scenes"
CATALOG_PATH = "Painterly/Demo Scenes"
EXPECTED_SCENES = (
    "Smallpaint Reference (GUI)",
    "Painterly Materials",
    "Painterly Textures",
    "Painterly Suzanne",
)
GUI_SCENE = "Smallpaint Reference (GUI)"
# The fast variant of EXACT-08's T1 test: 64 px at 4 passes.
FAST_SIZE = 64
FAST_PASSES = 4


def _load_by_path(name: str, path: Path) -> ModuleType:
    """Import a module by file path. The EXACT-08 test module supplies the oracle comparison."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None, f"no module spec for {path}"
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


exact = _load_by_path("test_exact_reference_blend", TESTS_DIR / "test_exact_reference_blend.py")


def _catalog_ids() -> dict[str, str]:
    """The catalog's UUID by catalog path, from ``blender_assets.cats.txt``."""
    ids: dict[str, str] = {}
    for line in CATALOG_FILE.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#") or line.startswith("VERSION"):
            continue
        catalog_id, path, _ = line.split(":", 2)
        ids[path] = catalog_id
    return ids


@pytest.fixture(scope="module")
def blender_env(tmp_path_factory) -> dict[str, str]:
    """The environment of every Blender run here, with the extension installed in its profile."""
    exact._blender()
    zip_path = exact._zip()
    if not LIBRARY_BLEND.is_file() or not CATALOG_FILE.is_file():
        pytest.skip(f"no {LIBRARY_BLEND.relative_to(REPO_ROOT)}; run `make demo-assets`")
    env = dict(os.environ)
    env["BLENDER_USER_RESOURCES"] = str(tmp_path_factory.mktemp("blender-user"))
    exact._run(
        [
            str(exact._blender()),
            "--command",
            "extension",
            "install-file",
            "-r",
            "user_default",
            "-e",
            str(zip_path),
        ],
        env,
        "extension install-file",
    )
    return env


@pytest.fixture(scope="module")
def inspection(blender_env: dict[str, str], tmp_path_factory) -> dict:
    """The installed extension's report of the library: its registered libraries and its assets."""
    out = tmp_path_factory.mktemp("inspect") / "report.json"
    exact._run(
        [
            str(exact._blender()),
            "-b",
            "--factory-startup",
            "--python-exit-code",
            "1",
            "--python",
            str(INSPECT_SCRIPT),
            "--",
            str(LIBRARY_BLEND),
            str(out),
        ],
        blender_env,
        "demo_assets_inspect.py",
    )
    return json.loads(out.read_text(encoding="utf-8"))


@pytest.mark.slow
def test_the_installed_extension_registers_the_library(inspection: dict) -> None:
    """The library "Painterly Demo Scenes" exists and points at a directory with its files."""
    libraries = [lib for lib in inspection["libraries"] if lib["name"] == LIBRARY_NAME]
    assert len(libraries) == 1, f"libraries: {inspection['libraries']}"
    (library,) = libraries
    assert library["is_dir"], f"the library directory {library['path']} does not exist"
    assert library["import_method"] == "APPEND", library
    directory = Path(library["path"])
    assert directory.name == "assets"
    assert (directory / LIBRARY_BLEND.name).is_file()
    assert (directory / CATALOG_FILE.name).is_file()


@pytest.mark.slow
def test_the_file_has_four_scene_assets_in_the_catalog(inspection: dict) -> None:
    """Each demo scene is an asset of the catalog Painterly/Demo Scenes, with a description."""
    catalog_uuid = _catalog_ids()[CATALOG_PATH]
    by_name = {asset["name"]: asset for asset in inspection["assets"]}
    assert sorted(by_name) == sorted(EXPECTED_SCENES)
    for name in EXPECTED_SCENES:
        asset = by_name[name]
        assert asset["is_asset"], f"{name!r} is not an asset"
        assert asset["catalog_id"] == catalog_uuid, f"{name!r} is not in {CATALOG_PATH}"
        assert asset["description"], f"{name!r} has no description"
        assert asset["has_preview"], f"{name!r} has no preview"


@pytest.mark.slow
def test_the_appended_gui_scene_renders_bit_for_bit_the_oracle(
    blender_env: dict[str, str], tmp_path: Path
) -> None:
    """Append "Smallpaint Reference (GUI)" into a new file: 64 px, 4 passes, as EXACT-08's T1."""
    blend = tmp_path / "gui_scene.blend"
    exact._run(
        [
            str(exact._blender()),
            "-b",
            "--factory-startup",
            "--python-exit-code",
            "1",
            "--python",
            str(APPEND_SCRIPT),
            "--",
            str(LIBRARY_BLEND),
            GUI_SCENE,
            str(blend),
        ],
        blender_env,
        "append_demo_scene.py",
    )
    exact._check_exact(
        blend,
        blender_env,
        tmp_path,
        "--size",
        str(FAST_SIZE),
        "--passes",
        str(FAST_PASSES),
        size=FAST_SIZE,
        passes=FAST_PASSES,
    )
