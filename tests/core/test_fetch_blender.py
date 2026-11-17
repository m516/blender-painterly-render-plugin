"""`tools/fetch_blender.py`: the sha256 pins of the Blender archives it fetches (REL.1 WORKFLOWS-5).

The download is replaced by a fake that writes known bytes, so nothing here touches the network.
The published digest of the linux archive is a constant of this file, so the pin test runs in every
gate and skips nothing.
"""

import hashlib
import importlib.util
import re
import sys
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
FETCH_TOOL = REPO_ROOT / "tools" / "fetch_blender.py"
WORKFLOW_DIR = REPO_ROOT / ".github" / "workflows"
LINUX = "linux-x64"
MACOS = "macos-arm64"
WINDOWS = "windows-x64"
VERSION = "5.2.2"
SHA256_HEX = re.compile(r"[0-9a-f]{64}")
# The line of Blender's published blender-5.2.2.sha256 for blender-5.2.2-linux-x64.tar.xz. It is
# the digest of the cached archive, computed locally (REL.1 WORKFLOWS-5); the pin must equal it.
PUBLISHED_LINUX_SHA256 = "84098912789dc450e95697c4184fb8a90acbe5111c2ba4aede3fecb57806a168"
# The line of Blender's published blender-5.2.2.sha256 for blender-5.2.2-windows-x64.zip, copied
# from the cached copy of that file. No archive was downloaded to
# cross-check it (REL.1 WORKFLOWS-5).
PUBLISHED_WINDOWS_SHA256 = "3849d17a682cba006075aaa3f3597ecb5c9c30ec31035b2e092c53e40679b535"
# REL.1 WORKFLOWS-5 is OPEN for macos-arm64: no digest was taken for its archive, so it is verified
# against the listed digest only, with a warning. Moving it out of this set requires its pin (and
# the equality test below) in the same commit.
OPEN_PLATFORMS = frozenset({MACOS})


def _load_fetch_blender() -> ModuleType:
    spec = importlib.util.spec_from_file_location("fetch_blender", FETCH_TOOL)
    assert spec is not None and spec.loader is not None, f"no module spec for {FETCH_TOOL}"
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


fetch_blender = _load_fetch_blender()


def test_every_pin_is_a_sha256_digest() -> None:
    assert fetch_blender.PINNED_SHA256
    for key, digest in fetch_blender.PINNED_SHA256.items():
        assert SHA256_HEX.fullmatch(digest), key


def test_the_linux_pin_is_blenders_published_digest() -> None:
    """Mutant: a wrong pin. The pin equals the published line for the linux archive."""
    assert fetch_blender.PINNED_SHA256[(VERSION, LINUX)] == PUBLISHED_LINUX_SHA256


def test_the_windows_pin_is_blenders_published_digest() -> None:
    """Mutant: a wrong pin. The pin equals the published line for the windows zip."""
    assert fetch_blender.PINNED_SHA256[(VERSION, WINDOWS)] == PUBLISHED_WINDOWS_SHA256


def _workflow_platforms() -> set[str]:
    """Every platform a workflow fetches Blender for: a literal --platform or a matrix leg."""
    found: set[str] = set()
    for name in ("release.yml", "wheels.yml"):
        text = (WORKFLOW_DIR / name).read_text(encoding="utf-8")
        found |= set(re.findall(r"--platform (linux-x64|macos-arm64|windows-x64)\b", text))
        found |= set(re.findall(r"platform: (linux-x64|macos-arm64|windows-x64)\b", text))
    return found


def test_every_archive_a_workflow_fetches_is_pinned_or_open() -> None:
    """Mutant: a workflow fetches a platform with no pin and no open entry, or a pin drops out.

    release.yml (the package and install jobs) and wheels.yml (the coexistence legs) fetch all
    three platforms. Each one is pinned, or it is in OPEN_PLATFORMS: WORKFLOWS-5 stays open for
    macos-arm64.
    """
    fetched = _workflow_platforms()
    assert fetched == set(fetch_blender.PLATFORMS), fetched
    pinned = {platform for version, platform in fetch_blender.PINNED_SHA256 if version == VERSION}
    assert pinned.isdisjoint(OPEN_PLATFORMS), pinned & OPEN_PLATFORMS
    assert pinned | OPEN_PLATFORMS == fetched


def _fake_release(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    platform: str,
    archive_bytes: bytes,
    listed: str,
) -> Path:
    """Serve a fake archive and a fake sha256 file for ``platform``; return the cache directory."""
    cache = tmp_path / "blender"
    monkeypatch.setattr(fetch_blender, "CACHE_DIR", cache)
    archive_name = f"blender-{VERSION}-{platform}{fetch_blender.ARCHIVE_SUFFIX[platform]}"
    sha_text = f"{listed}  {archive_name}\n"

    def serve(url: str, dest: Path) -> None:
        dest.write_bytes(sha_text.encode("utf-8") if url.endswith(".sha256") else archive_bytes)

    monkeypatch.setattr(fetch_blender, "_download", serve)
    return cache


def test_an_open_platform_is_verified_against_its_listed_digest_with_a_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """macos-arm64 is an OPEN pin: the listed digest is the check, and the warning says so."""
    assert MACOS in OPEN_PLATFORMS
    archive_bytes = b"macos archive\n"
    listed = hashlib.sha256(archive_bytes).hexdigest()
    assert fetch_blender.pinned_sha256(VERSION, MACOS) is None
    cache = _fake_release(monkeypatch, tmp_path, MACOS, archive_bytes, listed)
    installed: list[str] = []

    def fake_install(archive: Path, platform: str, install_name: str) -> None:
        installed.append(install_name)
        exe = cache / install_name / fetch_blender.EXECUTABLE_IN_INSTALL[platform]
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"")

    monkeypatch.setattr(fetch_blender, "_install", fake_install)
    executable = fetch_blender.fetch(VERSION, MACOS)
    assert (
        executable
        == cache / f"blender-{VERSION}-{MACOS}" / "Blender.app" / "Contents" / "MacOS" / "Blender"
    )
    assert installed == [f"blender-{VERSION}-{MACOS}"]
    err = capsys.readouterr().err
    assert "warning: no sha256 is pinned for Blender 5.2.2 macos-arm64" in err
    assert "listed digest only" in err
    # The reason is true of this repository: wheels.yml's coexistence leg fetches macos-arm64.
    assert "because no digest was taken for its archive, and wheels.yml's coexistence leg" in err
    assert MACOS in (WORKFLOW_DIR / "wheels.yml").read_text(encoding="utf-8")


def test_a_pinned_platform_is_verified_against_its_pin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """windows-x64 is pinned: the download must match the pin, with no open-pin warning."""
    archive_bytes = b"windows archive\n"
    cache = _fake_release(monkeypatch, tmp_path, WINDOWS, archive_bytes, PUBLISHED_WINDOWS_SHA256)
    monkeypatch.setattr(fetch_blender, "_install", lambda archive, platform, install_name: None)
    with pytest.raises(fetch_blender.FetchError, match="sha256 mismatch"):
        fetch_blender.fetch(VERSION, WINDOWS)
    assert not (cache / f"blender-{VERSION}-{WINDOWS}.zip").exists()
    assert "no sha256 is pinned" not in capsys.readouterr().err


def test_an_unpinned_archive_that_differs_from_its_listed_digest_is_deleted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = _fake_release(monkeypatch, tmp_path, MACOS, b"tampered\n", "f" * 64)
    with pytest.raises(fetch_blender.FetchError, match="sha256 mismatch"):
        fetch_blender.fetch(VERSION, MACOS)
    assert not (cache / f"blender-{VERSION}-{MACOS}.dmg").exists()


def test_a_listed_digest_that_differs_from_the_pin_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mutant: a wrong pin.

    The published line and the archive agree with each other, not with the pin.
    """
    archive_bytes = b"not really Blender\n"
    actual = hashlib.sha256(archive_bytes).hexdigest()
    monkeypatch.setitem(fetch_blender.PINNED_SHA256, (VERSION, LINUX), "0" * 64)
    cache = _fake_release(monkeypatch, tmp_path, LINUX, archive_bytes, actual)
    with pytest.raises(fetch_blender.FetchError, match="pinned sha256 is " + "0" * 64):
        fetch_blender.fetch(VERSION, LINUX)
    assert not (cache / f"blender-{VERSION}-{LINUX}.tar.xz").exists()


def test_a_download_that_differs_from_the_pin_is_deleted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tampered archive: the published line agrees with the pin, the bytes do not."""
    pinned = "f" * 64
    monkeypatch.setitem(fetch_blender.PINNED_SHA256, (VERSION, LINUX), pinned)
    cache = _fake_release(monkeypatch, tmp_path, LINUX, b"tampered\n", pinned)
    with pytest.raises(fetch_blender.FetchError, match="sha256 mismatch"):
        fetch_blender.fetch(VERSION, LINUX)
    assert not (cache / f"blender-{VERSION}-{LINUX}.tar.xz").exists()
