"""X-colour's H2 instrument: the production colour-space classifier, applied to Blender's
configuration.

This file is a loader, not a second port (Opus ruling 5, card B10 step 2). It loads
``src/blender/addon/sync/image.py`` by file path, the way ``tests/core/scenes.py`` loads
``sync/reference.py``, so the table below measures the classifier that the export uses. It runs
inside Blender only (``bpy`` and ``PyOpenColorIO`` are Blender's), and ``probe_blender.py`` calls
:func:`classification_table` and :func:`role_table` in the same Blender process.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import bpy

EXPERIMENT_DIR = Path(__file__).resolve().parent
REPO_ROOT = EXPERIMENT_DIR.parents[1]
IMAGE_MODULE_PATH = REPO_ROOT / "src" / "blender" / "addon" / "sync" / "image.py"
ROLES = ("scene_linear", "default_byte", "data")


def load_image_module():
    """Return ``sync/image.py`` loaded by file path under the name ``painterly_sync_image``."""
    spec = importlib.util.spec_from_file_location("painterly_sync_image", IMAGE_MODULE_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"classify.py: cannot load {IMAGE_MODULE_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def enum_identifiers() -> list[str]:
    """The identifiers of H1(c): the colour spaces Blender offers for images, in enum order."""
    prop = bpy.types.ColorManagedInputColorspaceSettings.bl_rna.properties["name"]
    return [item.identifier for item in prop.enum_items]


def classification_table(module) -> list[tuple[str, str]]:
    """One ``(identifier, class)`` per enum identifier, in enum order (H2's observable)."""
    return [(name, module.classify_colorspace(name)) for name in enum_identifiers()]


def role_table(module, config) -> list[tuple[str, str, str]]:
    """One ``(role, colour space, class)`` per role in :data:`ROLES` (H2's observable).

    The class of a role is that of the colour space the configuration assigns to it.
    """
    rows = []
    for role in ROLES:
        space = config.getRoleColorSpace(role)
        rows.append((role, space, module.classify_colorspace(space) if space else None))
    return rows
