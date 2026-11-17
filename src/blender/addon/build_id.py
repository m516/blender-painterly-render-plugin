# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The build id of this add-on: the version of the painterly-core wheel it was packaged with.

``tools/build_extension.py`` writes the staged copy of this file with ``BUILD_ID`` set to the
bundled
wheel's version (``tools/wheel_version.py``). The native module reports the same string through
``_painterly.version_info()["version"]``, so :mod:`build_check` can tell a stale native module from
a
matching one. In the source tree, ``None``: the check then compares against the manifest's version.
"""

BUILD_ID: str | None = None
