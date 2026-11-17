# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Report the demo asset library as an installed extension sees it (V1X-EXACT-10).

Run by ``tests/blender_it/test_demo_assets_it.py`` as::

    <blender> -b --factory-startup --python-exit-code 1 --python demo_assets_inspect.py -- \
        <library.blend> <out.json>

The script enables the installed extension, which registers the asset library in the preferences,
and writes JSON: the user's asset libraries (name, path, whether the path is a directory), and the
scene assets of ``<library.blend>`` (name, catalog id, description, whether a preview is set).
"""

import json
import sys
from pathlib import Path

import addon_utils
import bpy

# The extension's module name once `extension install-file -r user_default` installed it.
EXTENSION_MODULE = "bl_ext.user_default.painterly"


def main(argv: list[str]) -> None:
    """Enable the extension, then write the report of ``argv[0]``'s library to ``argv[1]``."""
    library, out = argv
    module = addon_utils.enable(EXTENSION_MODULE, default_set=True)
    if module is None:
        raise SystemExit(f"addon_utils.enable({EXTENSION_MODULE!r}) returned None")
    libraries = [
        {
            "name": item.name,
            "path": item.path,
            "is_dir": Path(item.path).is_dir(),
            "import_method": item.import_method,
        }
        for item in bpy.context.preferences.filepaths.asset_libraries
    ]
    with bpy.data.libraries.load(library, assets_only=True) as (data_from, data_to):
        data_to.scenes = list(data_from.scenes)
    assets = [
        {
            "name": scene.name,
            "is_asset": scene.asset_data is not None,
            "catalog_id": scene.asset_data.catalog_id if scene.asset_data else None,
            "description": scene.asset_data.description if scene.asset_data else None,
            "has_preview": scene.preview is not None and scene.preview.image_size[0] > 0,
        }
        for scene in data_to.scenes
    ]
    Path(out).write_text(json.dumps({"libraries": libraries, "assets": assets}, indent=2))
    print(f"demo_assets_inspect: wrote {out}")


if __name__ == "__main__":
    arguments = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    main(arguments)
