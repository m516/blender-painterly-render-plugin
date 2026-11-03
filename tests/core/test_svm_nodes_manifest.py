"""src/cycles/svm_nodes.toml against the vendored compiler (TQ.4 F2, F14).

The vendored SVMCompiler can emit node types that svm_eval_nodes() has no case for. A shader that
emits one is refused by PainterlyShaderManager, so the manifest must list every emitted type, either
as a case or as unsupported. The emit sites are found by scanning the vendored fragments for
`add_node(` calls, the way the audit did (docs/audits/TQ.4.md, F2).

Tests: every emitted type is a case or unsupported; no unsupported type is a case, and each is
emitted; the svm_case fragments of VENDORED.toml are exactly the cases.
"""

import re
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
MANIFEST = REPO_ROOT / "src" / "cycles" / "svm_nodes.toml"
VENDORED = REPO_ROOT / "third_party" / "cycles" / "VENDORED.toml"
SCAN_ROOTS = (REPO_ROOT / "third_party" / "cycles" / "fragments" / "scene",)
SCAN_FILES = (REPO_ROOT / "third_party" / "cycles" / "scene" / "svm.h",)
# The opcode is the first or second argument of add_node: add_node(NODE_X) and
# add_node(this, NODE_X, ...). A definition such as add_node(ShaderNodeType type) has no NODE_.
EMIT_RE = re.compile(r"\badd_node\(\s*(?:[A-Za-z_][A-Za-z0-9_]*\s*,\s*)?(NODE_[A-Z0-9_]+)")
CASE_PREFIX = "kernel/svm/svm_h/svm_case/"


def _scanned_files() -> list[Path]:
    """Every *.inc under SCAN_ROOTS, and every SCAN_FILES entry, in sorted order."""
    files: list[Path] = []
    for root in SCAN_ROOTS:
        files.extend(root.rglob("*.inc"))
    files.extend(SCAN_FILES)
    return sorted(files)


def _emitted() -> dict[str, set[str]]:
    """Each node type the scanned files emit, with the paths of the files that emit it."""
    emitted: dict[str, set[str]] = {}
    for path in _scanned_files():
        text = path.read_text(encoding="utf-8")
        for match in EMIT_RE.finditer(text):
            emitted.setdefault(match.group(1), set()).add(path.relative_to(REPO_ROOT).as_posix())
    return emitted


def _manifest() -> tuple[set[str], set[str]]:
    """The cases and the unsupported node types of the manifest."""
    data = tomllib.loads(MANIFEST.read_text(encoding="utf-8"))
    cases = set(data["cases"])
    unsupported = {entry["node"] for entry in data.get("unsupported", [])}
    return cases, unsupported


def test_scan_finds_emit_sites() -> None:
    """The scan reads the vendored compiler: it finds the emit sites the audit names."""
    files = _scanned_files()
    assert len(files) > 0
    emitted = _emitted()
    assert "NODE_MATH" in emitted
    assert "NODE_LIGHT_PATH" in emitted
    assert "NODE_AOV_START" in emitted


def test_every_emitted_type_is_a_case_or_unsupported() -> None:
    """(a) An emitted type with no case and no unsupported entry is a silent black material."""
    cases, unsupported = _manifest()
    missing = sorted(set(_emitted()) - cases - unsupported)
    assert missing == [], f"emitted but neither a case nor unsupported: {missing}"


def test_unsupported_types_are_not_cases_and_are_emitted() -> None:
    """(b) No unsupported type is a case, and each unsupported type is emitted by a scanned file."""
    cases, unsupported = _manifest()
    assert unsupported, "the manifest lists the audit's eight unsupported types"
    assert sorted(unsupported & cases) == []
    emitted = _emitted()
    not_emitted = sorted(unsupported - set(emitted))
    assert not_emitted == [], f"unsupported but never emitted by a scanned file: {not_emitted}"


def test_case_fragments_are_exactly_the_cases() -> None:
    """(c) The svm_case fragments of VENDORED.toml are exactly the manifest's cases."""
    data = tomllib.loads(VENDORED.read_text(encoding="utf-8"))
    fragments = {
        entry["name"][len(CASE_PREFIX) :]
        for entry in data.get("fragment", [])
        if entry["name"].startswith(CASE_PREFIX)
    }
    cases, _ = _manifest()
    assert fragments == cases
