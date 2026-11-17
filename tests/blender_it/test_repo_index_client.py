"""Blender 5.2.2 installs Painterly from a remote repository and updates through it (T8.2).

The test builds the three release zips with the real Blender, generates the repository index, adds
it as the only remote repository of an isolated `BLENDER_USER_RESOURCES` profile, installs from it,
publishes a newer index and updates to it, and shows that a tampered archive and a missing platform
entry are both refused. Every URL is `file://`, so it runs no network access. It is slow, so the
whole module is marked ``slow``. It packages the six release assets, which includes Embree's source
tarball: the clone at ``PAINTERLY_EMBREE_SRC`` (default ``.cache/src/embree``) must hold the commit
``cmake/painterly_embree.cmake`` pins. ``make.sh`` on this host links MAIN's clone into a worktree.

``<blender>`` is the ``BLENDER`` environment variable, which the Makefile exports
(``BLENDER ?= …``, then ``export BLENDER``). The test skips only when ``BLENDER`` is unset.
"""

import importlib.util
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
TOOL = REPO_ROOT / "tools" / "repo_index.py"
# The repository id the test registers; Blender installs into <user>/extensions/<repo>/painterly/.
REPO = "painterly_test"

pytestmark = pytest.mark.slow


def _load_by_path(name: str, path: Path) -> ModuleType:
    """Import a tool by file path; `tools/` is not a package."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None, f"no module spec for {path}"
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


repo_index = _load_by_path("repo_index", TOOL)
release = _load_by_path("release", REPO_ROOT / "tools" / "release.py")
build_extension = _load_by_path("build_extension", REPO_ROOT / "tools" / "build_extension.py")
release_wheels = _load_by_path("release_wheels", Path(__file__).with_name("release_wheels.py"))
fetch_blender = _load_by_path("fetch_blender", REPO_ROOT / "tools" / "fetch_blender.py")
V = release.release_version(REPO_ROOT)
ID = release.read_manifest(REPO_ROOT)["id"]
EMBREE_COMMIT = release.embree_commit(REPO_ROOT)
PY_API = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"][
    "scikit-build"
]["wheel"]["py-api"]
WHEELS = {
    "linux-x64": (
        f"painterly_core-{V}-{PY_API}-abi3-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl"
    ),
    "macos-arm64": f"painterly_core-{V}-{PY_API}-abi3-macosx_11_0_arm64.whl",
    "windows-x64": f"painterly_core-{V}-{PY_API}-abi3-win_amd64.whl",
}


def _require_blender() -> Path:
    """The Blender executable of ``$BLENDER``; the test skips only when it is unset."""
    value = os.environ.get("BLENDER")
    if not value:
        pytest.skip("BLENDER is unset; `make blender-it` and the Makefile export it")
    blender = Path(value)
    assert blender.is_file(), f"BLENDER names {blender}, which does not exist"
    return blender


def host_platform() -> str:
    """The Blender platform of this host, from `tools/fetch_blender.py`'s `HOST_PLATFORMS`."""
    found = fetch_blender.HOST_PLATFORMS.get((sys.platform, platform.machine().lower()))
    if found is None:
        pytest.skip(f"no Blender platform for {sys.platform}/{platform.machine().lower()}")
    if found not in release.RELEASE_PLATFORMS:
        pytest.skip(f"{found} is not one of the release platforms")
    return found


def embree_clone() -> Path:
    """The Embree clone of ``$PAINTERLY_EMBREE_SRC``, defaulting to ``.cache/src/embree``."""
    value = os.environ.get("PAINTERLY_EMBREE_SRC")
    return Path(value or REPO_ROOT / ".cache" / "src" / "embree").resolve()


def write_synthetic_wheel(directory: Path, platform_name: str, version: str = V) -> Path:
    """Write the synthetic wheel of one platform (`release_wheels.py`) and return its path.

    At another version the name is `WHEELS`' with `-<V>-` replaced by `-<version>-`. The linux-x64
    wheel carries the built native module, as the release's does (`release.py` `_native_module`).
    """
    name = WHEELS[platform_name]
    if version != V:
        name = name.replace(f"-{V}-", f"-{version}-")
    return release_wheels.write_synthetic_wheel(
        directory / name, version, native=platform_name == "linux-x64"
    )


def ext(user: Path, *args: str, online: bool = False) -> subprocess.CompletedProcess:
    """Run `blender --command extension` against one isolated profile."""
    return subprocess.run(
        [
            str(_require_blender()),
            *(["--online-mode"] if online else []),
            "--command",
            "extension",
            *args,
        ],
        env={**os.environ, "BLENDER_USER_RESOURCES": str(user), "NO_COLOR": "1"},
        capture_output=True,
        text=True,
    )


def out(result: subprocess.CompletedProcess) -> str:
    """Blender's stdout and stderr together, in that order."""
    return result.stdout + result.stderr


def installed(user: Path) -> Path:
    """The directory Blender installs the extension into."""
    return user / "extensions" / REPO / "painterly"


def read_manifest(directory: Path) -> dict:
    """`tomllib` of the manifest an installed extension carries."""
    return tomllib.loads((directory / "blender_manifest.toml").read_text(encoding="utf-8"))


def run_tool(*args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    """Run `tools/repo_index.py` from the repository root, under `-I` as the workflow does."""
    return subprocess.run(
        [sys.executable, "-I", str(TOOL), *args],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        env={**os.environ, **(env or {})},
    )


def test_remote_repository_round_trip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    blender = _require_blender()
    host = host_platform()
    names = repo_index.index_zip_names(ID, V)
    host_zip = names[release.RELEASE_PLATFORMS.index(host)]
    repo_add = ("repo-add", REPO, "--clear-all", "--url")

    # The in-process calls of build_extension and repo_index pass sys.stderr to Blender, which
    # needs a file descriptor (T8.1); pytest's default --capture=fd provides one.
    monkeypatch.setenv("BLENDER_USER_RESOURCES", str(tmp_path / "user-build"))
    monkeypatch.setenv("NO_COLOR", "1")

    # 1. The release assets, built by T8.1's `release.py package` from synthetic wheels.
    wheelhouse = tmp_path / "wheelhouse"
    for platform_name in release.RELEASE_PLATFORMS:
        write_synthetic_wheel(wheelhouse, platform_name)
    assets = tmp_path / "release"
    notes = tmp_path / "notes.md"
    proc = subprocess.run(
        [
            sys.executable,
            "-I",
            str(REPO_ROOT / "tools" / "release.py"),
            "package",
            "--blender",
            str(blender),
            "--wheel-dir",
            str(wheelhouse),
            "--out-dir",
            str(assets),
            "--embree-src",
            str(embree_clone()),
            "--notes",
            str(notes),
            "--work-dir",
            str(tmp_path / "work-release"),
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr

    # 2. The index, generated by `generate` and verified against the assets.
    base = assets.resolve().as_uri() + "/"
    site = tmp_path / "site"
    proc = run_tool(
        "generate",
        "--blender",
        str(blender),
        "--assets-dir",
        str(assets),
        "--base-url",
        base,
        "--out-dir",
        str(site),
        "--work-dir",
        str(tmp_path / "work-index"),
        env={"BLENDER_USER_RESOURCES": str(tmp_path / "user-gen"), "NO_COLOR": "1"},
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == f"{site / 'index.json'}\n"
    assert os.listdir(site) == ["index.json"]
    assert sorted(os.listdir(assets)) == release.release_asset_names(ID, V, EMBREE_COMMIT)
    index = json.loads((site / "index.json").read_text(encoding="utf-8"))
    assert [entry["platforms"] for entry in index["data"]] == [
        [platform_name] for platform_name in release.RELEASE_PLATFORMS
    ]
    assert [entry["archive_url"] for entry in index["data"]] == [base + n for n in names]

    # The same command again is byte-identical.
    site2 = tmp_path / "site2"
    again = run_tool(
        "generate",
        "--blender",
        str(blender),
        "--assets-dir",
        str(assets),
        "--base-url",
        base,
        "--out-dir",
        str(site2),
        "--work-dir",
        str(tmp_path / "work-index2"),
        env={"BLENDER_USER_RESOURCES": str(tmp_path / "user-gen"), "NO_COLOR": "1"},
    )
    assert again.returncode == 0, again.stderr
    assert (site2 / "index.json").read_bytes() == (site / "index.json").read_bytes()

    # `--repository` names the Release's download URLs instead, and changes nothing else.
    site3 = tmp_path / "site3"
    canonical = run_tool(
        "generate",
        "--blender",
        str(blender),
        "--assets-dir",
        str(assets),
        "--repository",
        repo_index.CANONICAL_REPOSITORY,
        "--out-dir",
        str(site3),
        "--work-dir",
        str(tmp_path / "work-index"),
        env={"BLENDER_USER_RESOURCES": str(tmp_path / "user-gen"), "NO_COLOR": "1"},
    )
    assert canonical.returncode == 0, canonical.stderr
    canonical_index = json.loads((site3 / "index.json").read_text(encoding="utf-8"))
    assert [entry["archive_url"] for entry in canonical_index["data"]] == [
        repo_index.release_base_url(repo_index.CANONICAL_REPOSITORY, V) + n for n in names
    ]
    assert [
        {k: v for k, v in entry.items() if k != "archive_url"} for entry in canonical_index["data"]
    ] == [{k: v for k, v in entry.items() if k != "archive_url"} for entry in index["data"]]

    proc = run_tool("check-urls", "--index", str(site / "index.json"))
    assert proc.returncode == 0, proc.stderr

    # 3. Install from the repository.
    user = tmp_path / "user"
    proc = ext(user, *repo_add, (site / "index.json").as_uri())
    assert proc.returncode == 0, out(proc)
    proc = ext(user, "list", "--sync", online=True)
    assert proc.returncode == 0, out(proc)
    listed = [line for line in proc.stdout.splitlines() if line.startswith("  painterly")]
    assert len(listed) == 1
    assert listed[0].startswith('  painterly: "')
    proc = ext(user, "install", "painterly", online=True)
    assert proc.returncode == 0, out(proc)
    assert (installed(user) / "blender_manifest.toml").is_file()
    manifest = read_manifest(installed(user))
    assert manifest["version"] == V
    assert manifest["build"]["generated"]["platforms"] == [host]
    assert sorted(os.listdir(installed(user) / "wheels")) == [WHEELS[host]]

    # 4. A tampered archive: the index verifies against the intact assets, while its URLs point at
    # a copy whose host zip is one byte different.
    tampered = tmp_path / "tampered"
    shutil.copytree(assets, tampered)
    tampered_base = tampered.resolve().as_uri() + "/"
    site_tampered = repo_index.generate_index(
        blender,
        assets,
        tampered_base,
        tmp_path / "site-tampered",
        tmp_path / "work-t",
        extension_id=ID,
        version=V,
    )
    tampered_zip = tampered / host_zip
    data = bytearray(tampered_zip.read_bytes())
    data[-1] ^= 0xFF
    tampered_zip.write_bytes(bytes(data))
    proc = run_tool("check-urls", "--index", str(site_tampered))
    assert proc.returncode == 1
    assert tampered_base + host_zip in proc.stderr

    user_t = tmp_path / "user-t"
    proc = ext(user_t, *repo_add, site_tampered.as_uri())
    assert proc.returncode == 0, out(proc)
    proc = ext(user_t, "install", "painterly", "--sync", online=True)
    # Blender refuses the archive but still exits 0 (fact 7), so the installed directory decides.
    assert proc.returncode == 0, out(proc)
    assert "Archive checksum mismatch" in out(proc)
    assert not installed(user_t).exists()

    # 5. A missing platform entry is refused, which is why the index must list every platform.
    missing = json.loads((site / "index.json").read_text(encoding="utf-8"))
    missing["data"] = [entry for entry in missing["data"] if entry["platforms"] != [host]]
    site_missing = tmp_path / "site-missing"
    site_missing.mkdir()
    missing_path = site_missing / "index.json"
    repo_index.write_index(missing, missing_path)
    with pytest.raises(repo_index.RepoIndexError) as error:
        repo_index.verify_index(missing_path, assets, base, extension_id=ID, version=V)
    assert f"missing: ['{host}']" in str(error.value)

    user_m = tmp_path / "user-m"
    proc = ext(user_m, *repo_add, missing_path.as_uri())
    assert proc.returncode == 0, out(proc)
    proc = ext(user_m, "install", "painterly", "--sync", online=True)
    assert proc.returncode == 1
    assert "not found in remote repositories" in out(proc)
    assert not installed(user_m).exists()

    # 6. The next release: a newer version's index replaces the one the profile has registered.
    major, minor, patch = V.split(".")
    V2 = f"{major}.{minor}.{int(patch) + 1}"
    addon2 = tmp_path / "addon2"
    shutil.copytree(build_extension.ADDON_DIR, addon2, ignore=shutil.ignore_patterns("__pycache__"))
    manifest_path = addon2 / build_extension.MANIFEST_NAME
    text = manifest_path.read_text(encoding="utf-8")
    version_line = re.compile(rf'^version = "{re.escape(V)}"$', re.MULTILINE)
    assert len(version_line.findall(text)) == 1
    manifest_path.write_text(version_line.sub(f'version = "{V2}"', text), encoding="utf-8")

    wheelhouse2 = tmp_path / "wheelhouse2"
    wheels2 = [
        write_synthetic_wheel(wheelhouse2, platform_name, V2)
        for platform_name in release.RELEASE_PLATFORMS
    ]
    zips2 = build_extension.build_extension(
        blender,
        wheels2,
        tmp_path / "stage2",
        tmp_path / "release2",
        addon_dir=addon2,
        root=REPO_ROOT,
    )
    assert zips2 == [tmp_path / "release2" / name for name in repo_index.index_zip_names(ID, V2)]
    site_v2 = repo_index.generate_index(
        blender,
        tmp_path / "release2",
        (tmp_path / "release2").resolve().as_uri() + "/",
        tmp_path / "site-v2",
        tmp_path / "work-v2",
        extension_id=ID,
        version=V2,
    )
    shutil.copyfile(site_v2, site / "index.json")

    proc = ext(user, "list", "--sync", online=True)
    assert proc.returncode == 0, out(proc)
    assert f"painterly [outdated: {V} -> {V2}]" in proc.stdout
    proc = ext(user, "update", online=True)
    assert proc.returncode == 0, out(proc)
    assert 'Reinstalled "painterly"' in out(proc)
    manifest = read_manifest(installed(user))
    assert manifest["version"] == V2
    assert manifest["build"]["generated"]["platforms"] == [host]
    assert "  painterly [installed]" in ext(user, "list").stdout
