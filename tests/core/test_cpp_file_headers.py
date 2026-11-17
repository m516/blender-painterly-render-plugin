"""Every C++ and Python source under src/ and tools/ carries an SPDX licence header.

See TQ.1 F14 and REL.1 LICENCES-7.

Three forms are checked:

- the Painterly C++ block that src/test/ and src/blender/ use, as the file's first two lines:

      /* SPDX-FileCopyrightText: 2026 The Painterly Authors
       * SPDX-License-Identifier: GPL-3.0-or-later */

- the same two lines as `#` comments in Python (src/blender/addon/ and tools/), after an optional
  shebang line;
- for every other file under src/ and tools/, an `SPDX-FileCopyrightText` line and an
  `SPDX-License-Identifier` line, with an identifier this project ships under, within the first
  `HEADER_SCAN_LINES` lines (after a shebang). Cycles-derived files state Apache-2.0 and the
  smallpaint oracle states MIT; both are listed in THIRD_PARTY_NOTICES.md.

Third-party code copied into these files is listed in THIRD_PARTY_NOTICES.md.
"""

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
# Every file of these trees is checked.
SCOPE_DIRECTORIES = ("src", "tools")
SUFFIXES = (".cpp", ".h", ".py")
# The Painterly C++ header: src/test/ and src/blender/ open with it exactly.
STRICT_CPP_DIRECTORIES = ("src/test", "src/blender")
HEADER = (
    "/* SPDX-FileCopyrightText: 2026 The Painterly Authors",
    " * SPDX-License-Identifier: GPL-3.0-or-later */",
)
# The Painterly Python header: the Python sources of src/blender/addon/ and tools/ open with it.
PYTHON_DIRECTORIES = ("src/blender/addon", "tools")
PYTHON_HEADER = (
    "# SPDX-FileCopyrightText: 2026 The Painterly Authors",
    "# SPDX-License-Identifier: GPL-3.0-or-later",
)
# The licences this project ships under: GPL for Painterly's own code, Apache-2.0 for the
# Cycles-derived shims and MIT for the smallpaint oracle.
ALLOWED_LICENCES = ("GPL-3.0-or-later", "Apache-2.0", "MIT")
# How many lines of a file are searched for its SPDX lines. A header block is at most a few lines; a
# Cycles shim starts with its "/* Shim: ... */" comment, then the SPDX block.
HEADER_SCAN_LINES = 10
# The oracle is smallpaint, relicensed under MIT by Károly Zsolnai-Fehér
# (LICENSES/MIT-smallpaint.txt).
ORACLE = "src/app/smallpaint_oracle.cpp"
ORACLE_LICENCE = "MIT"
# Files that lack the header because they are outside this item's allowed paths (REL.1
# LICENCES-7 names 9 tools; these two generators were not in that list). Each must still lack it:
# the test below fails as soon as one gains a header, so the exemption is removed with it.
EXEMPT = {
    "tools/gen_fragment_units.py": "outside M8-FIX-REL1a allowedPaths; header due later",
    "tools/gen_svm_switch.py": "outside M8-FIX-REL1a allowedPaths; header due later",
}

SPDX_LICENCE = re.compile(r"SPDX-License-Identifier:\s*([A-Za-z0-9.+-]+)")
SPDX_COPYRIGHT = re.compile(r"SPDX-FileCopyrightText:")


def _rel(path: Path) -> str:
    return path.relative_to(REPO_ROOT).as_posix()


def _lines_after_shebang(text: str) -> list[str]:
    """The file's lines, without a leading `#!` line."""
    lines = text.split("\n")
    if lines and lines[0].startswith("#!"):
        return lines[1:]
    return lines


def _header_licences(path: Path) -> list[str]:
    """The SPDX licence identifiers in the first `HEADER_SCAN_LINES` lines after any shebang."""
    head = _lines_after_shebang(path.read_text(encoding="utf-8"))[:HEADER_SCAN_LINES]
    found = []
    for line in head:
        match = SPDX_LICENCE.search(line)
        if match:
            found.append(match.group(1))
    return found


def _sources() -> list[Path]:
    return sorted(
        path
        for directory in SCOPE_DIRECTORIES
        for path in (REPO_ROOT / directory).rglob("*")
        if path.is_file() and path.suffix in SUFFIXES
    )


FILES = _sources()
CHECKED = [path for path in FILES if _rel(path) not in EXEMPT]


def test_there_are_files_to_check() -> None:
    """Every scope directory holds sources, so the parametrized tests run."""
    for directory in SCOPE_DIRECTORIES:
        assert any(path.is_relative_to(REPO_ROOT / directory) for path in FILES), directory


@pytest.mark.parametrize("path", CHECKED, ids=[_rel(p) for p in CHECKED])
def test_file_states_an_allowed_licence(path: Path) -> None:
    """The file has an SPDX copyright line and an SPDX licence line from ALLOWED_LICENCES."""
    text = path.read_text(encoding="utf-8")
    head = _lines_after_shebang(text)[:HEADER_SCAN_LINES]
    assert any(SPDX_COPYRIGHT.search(line) for line in head), (
        f"{_rel(path)}: no SPDX-FileCopyrightText"
    )
    licences = _header_licences(path)
    assert licences, (
        f"{_rel(path)}: no SPDX-License-Identifier in its first {HEADER_SCAN_LINES} lines"
    )
    unknown = [licence for licence in licences if licence not in ALLOWED_LICENCES]
    assert not unknown, f"{_rel(path)}: licence {unknown} is not one of {list(ALLOWED_LICENCES)}"


@pytest.mark.parametrize(
    "path",
    [
        path
        for path in FILES
        if path.suffix in (".cpp", ".h") and _rel(path).startswith(STRICT_CPP_DIRECTORIES)
    ],
    ids=lambda p: _rel(p),
)
def test_painterly_c_file_opens_with_the_spdx_header(path: Path) -> None:
    """The first two lines are the project's SPDX block comment."""
    first_lines = tuple(path.read_text(encoding="utf-8").split("\n")[: len(HEADER)])
    assert first_lines == HEADER, f"{_rel(path)} must start with {HEADER}"


@pytest.mark.parametrize(
    "path",
    [
        path
        for path in CHECKED
        if path.suffix == ".py" and _rel(path).startswith(PYTHON_DIRECTORIES)
    ],
    ids=lambda p: _rel(p),
)
def test_painterly_python_file_opens_with_the_spdx_header(path: Path) -> None:
    """After an optional shebang, the first two lines are the project's SPDX comment lines."""
    lines = _lines_after_shebang(path.read_text(encoding="utf-8"))
    assert tuple(lines[: len(PYTHON_HEADER)]) == PYTHON_HEADER, (
        f"{_rel(path)} must open with {PYTHON_HEADER} (after a shebang, if any)"
    )


def test_the_oracle_is_mit_with_the_smallpaint_author() -> None:
    """The oracle is smallpaint: MIT, with Zsolnai-Fehér's copyright line and the Painterly line."""
    path = REPO_ROOT / ORACLE
    head = _lines_after_shebang(path.read_text(encoding="utf-8"))[:HEADER_SCAN_LINES]
    assert "// SPDX-FileCopyrightText: Károly Zsolnai-Fehér (smallpaint)" in head
    assert "// SPDX-FileCopyrightText: 2026 The Painterly Authors" in head
    assert _header_licences(path) == [ORACLE_LICENCE]


@pytest.mark.parametrize("name", sorted(EXEMPT))
def test_an_exempt_file_still_lacks_the_header(name: str) -> None:
    """An exemption names a real file that still lacks the header.

    A file that gains a header must leave the EXEMPT list.
    """
    path = REPO_ROOT / name
    assert path.is_file(), f"{name} is exempt but does not exist"
    assert _header_licences(path) == [], f"{name} now has an SPDX header: remove it from EXEMPT"
