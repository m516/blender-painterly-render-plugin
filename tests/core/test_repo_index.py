"""`tools/repo_index.py`: the release's repository index, without Blender or the network (T8.2).

The zips here are synthetic: they have the layout of Blender's `--split-platforms` build (T8.1
fact 2) and T8.1's three standard synthetic wheel names, and `blender_like_index` writes the index
`blender --command extension server-generate` would produce from them (facts 1-2), so the tests
check `rewrite_index` and `verify_index` against Blender's own layout. `check_urls` reads `file://`
URLs only. Nothing here runs Blender, reaches the network or runs git.
"""

import copy
import hashlib
import importlib.util
import json
import re
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
TOOL = REPO_ROOT / "tools" / "repo_index.py"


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
V = release.release_version(REPO_ROOT)
ID = release.read_manifest(REPO_ROOT)["id"]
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
MANIFEST_PATH = REPO_ROOT / "src" / "blender" / "addon" / "blender_manifest.toml"
SOURCE_MANIFEST = MANIFEST_PATH.read_text(encoding="utf-8")
# The os.scandir order of the card's fact 1, which one server-generate run gave; its reverse moves
# all three entries, unlike SCANDIR_ORDER itself, which leaves Windows last.
SCANDIR_ORDER = [1, 0, 2]
REVERSE_ORDER = [2, 0, 1]
BASE = "https://example.org/d/"
GENERATED = (
    "\n# BEGIN GENERATED CONTENT.\n"
    "# This must not be included in source manifests.\n"
    "[build.generated]\n"
    'platforms = ["{platform}"]\n'
    'wheels = ["./wheels/{wheel}"]\n'
    "# END GENERATED CONTENT.\n"
)


def write_split_zip(path: Path, manifest_text: str, platform: str, wheel: str) -> None:
    """Write a zip with the layout of Blender's `--split-platforms` build (T8.1 fact 2)."""
    generated = GENERATED.format(platform=platform, wheel=wheel)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("blender_manifest.toml", manifest_text + generated)
        archive.writestr("__init__.py", "")
        archive.writestr(f"wheels/{wheel}", b"synthetic wheel")


def make_assets(root: Path, manifest_text: str = SOURCE_MANIFEST) -> Path:
    """Write the three synthetic release zips into `<root>/assets` and return that directory."""
    assets = root / "assets"
    assets.mkdir()
    names = repo_index.index_zip_names(ID, V)
    for platform, name in zip(release.RELEASE_PLATFORMS, names, strict=True):
        write_split_zip(assets / name, manifest_text, platform, WHEELS[platform])
    return assets


def blender_like_index(assets: Path, order: list[int]) -> dict:
    """The index `server-generate` writes from `assets`, its entries in `order`."""
    names = repo_index.index_zip_names(ID, V)
    data = []
    for k in order:
        path = assets / names[k]
        with zipfile.ZipFile(path) as archive:
            manifest = tomllib.loads(archive.read("blender_manifest.toml").decode("utf-8"))
        generated = manifest["build"]["generated"]
        manifest |= {"platforms": generated["platforms"], "wheels": generated["wheels"]}
        entry = {f: manifest[f] for f in repo_index.INDEX_MANIFEST_FIELDS if f in manifest}
        data_bytes = path.read_bytes()
        entry |= {
            "python_versions": ["3"],
            "archive_url": "./" + names[k],
            "archive_size": len(data_bytes),
            "archive_hash": "sha256:" + hashlib.sha256(data_bytes).hexdigest(),
        }
        data.append(entry)
    return {"version": "v1", "blocklist": [], "data": data}


def input_entry(index: dict, platform: str) -> dict:
    """The entry of `platform` in an index whose entries are not in platform order."""
    found = [entry for entry in index["data"] if entry["platforms"] == [platform]]
    assert len(found) == 1
    return found[0]


def positive_index(assets: Path) -> dict:
    """The verified index of `assets`, whose URLs are `BASE + <zip name>`."""
    return repo_index.rewrite_index(
        blender_like_index(assets, SCANDIR_ORDER), BASE, repo_index.index_zip_names(ID, V)
    )


def written_index(tmp_path: Path, assets: Path) -> Path:
    """Write the positive index of `assets` into `<tmp>/site/index.json` and return its path."""
    site = tmp_path / "site"
    site.mkdir()
    path = site / "index.json"
    repo_index.write_index(positive_index(assets), path)
    return path


def run_tool(*args: str) -> subprocess.CompletedProcess:
    """Run the tool under `-I`, as the workflow does."""
    return subprocess.run([sys.executable, "-I", str(TOOL), *args], capture_output=True, text=True)


def test_release_tag_is_v_version() -> None:
    assert repo_index.release_tag(V) == f"v{V}"
    assert release.classify_tag(repo_index.release_tag(V), V) == "release"


def test_release_base_url_is_the_release_download_url() -> None:
    assert (
        repo_index.release_base_url("m516/blender-painterly-render-plugin", "0.1.0")
        == "https://github.com/m516/blender-painterly-render-plugin/releases/download/v0.1.0/"
    )


@pytest.mark.parametrize(
    "repository", ["m516", "m516/", "/name", "a/b/c", "-a/b", "a-/b", "a b/c", ""]
)
def test_a_repository_that_is_not_owner_name_is_refused(repository: str) -> None:
    with pytest.raises(repo_index.RepoIndexError):
        repo_index.release_base_url(repository, "0.1.0")
    with pytest.raises(repo_index.RepoIndexError):
        repo_index.pages_index_url(repository)


def test_pages_index_url_is_githubs_project_site() -> None:
    assert (
        repo_index.pages_index_url(repo_index.CANONICAL_REPOSITORY)
        == "https://m516.github.io/blender-painterly-render-plugin/index.json"
    )
    assert (
        repo_index.pages_index_url("Some-Owner/Repo.Name")
        == "https://some-owner.github.io/Repo.Name/index.json"
    )


def test_index_zip_names_are_the_release_zips_in_platform_order() -> None:
    assert repo_index.index_zip_names("painterly", "0.1.0") == [
        "painterly-0.1.0-linux_x64.zip",
        "painterly-0.1.0-macos_arm64.zip",
        "painterly-0.1.0-windows_x64.zip",
    ]
    assert sorted(
        [
            *repo_index.index_zip_names(ID, V),
            release.source_tarball_name(ID, V),
            release.CHECKSUMS_NAME,
        ]
    ) == release.asset_names(ID, V)


@pytest.mark.parametrize("base_url", ["https://example.org/a/", "file:///tmp/x/"])
def test_check_base_url_accepts_https_and_file(base_url: str) -> None:
    repo_index.check_base_url(base_url)


@pytest.mark.parametrize(
    "base_url", ["https://example.org/a", "http://example.org/a/", "./", "ftp://example.org/a/", ""]
)
def test_check_base_url_refuses_other_forms(base_url: str) -> None:
    with pytest.raises(repo_index.RepoIndexError):
        repo_index.check_base_url(base_url)


@pytest.mark.parametrize("order", [SCANDIR_ORDER, REVERSE_ORDER])
def test_rewrite_index_orders_by_platform_and_makes_the_urls_absolute(
    tmp_path: Path, order: list[int]
) -> None:
    assets = make_assets(tmp_path)
    index = blender_like_index(assets, order)
    before = copy.deepcopy(index)
    names = repo_index.index_zip_names(ID, V)

    rewritten = repo_index.rewrite_index(index, BASE, names)

    assert [entry["platforms"] for entry in rewritten["data"]] == [
        [platform] for platform in release.RELEASE_PLATFORMS
    ]
    for k, entry in enumerate(rewritten["data"]):
        assert entry["archive_url"] == BASE + names[k]
    by_platform = {entry["platforms"][0]: entry for entry in index["data"]}
    for entry in rewritten["data"]:
        platform = entry["platforms"][0]
        stripped = {k: v for k, v in entry.items() if k != "archive_url"}
        original = {k: v for k, v in by_platform[platform].items() if k != "archive_url"}
        assert stripped == original
    assert rewritten["version"] == index["version"]
    assert rewritten["blocklist"] == index["blocklist"]
    assert index == before


def test_rewrite_index_refuses_an_unknown_archive_url(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    index = blender_like_index(assets, SCANDIR_ORDER)
    input_entry(index, "linux-x64")["archive_url"] = "./other.zip"
    with pytest.raises(repo_index.RepoIndexError, match="other.zip"):
        repo_index.rewrite_index(index, BASE, repo_index.index_zip_names(ID, V))


def test_rewrite_index_refuses_an_already_absolute_archive_url(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    index = blender_like_index(assets, SCANDIR_ORDER)
    names = repo_index.index_zip_names(ID, V)
    linux = names[release.RELEASE_PLATFORMS.index("linux-x64")]
    input_entry(index, "linux-x64")["archive_url"] = BASE + linux
    with pytest.raises(repo_index.RepoIndexError) as error:
        repo_index.rewrite_index(index, BASE, names)
    assert linux in str(error.value)


def test_rewrite_index_refuses_a_zip_listed_twice(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    index = blender_like_index(assets, SCANDIR_ORDER)
    names = repo_index.index_zip_names(ID, V)
    linux = names[release.RELEASE_PLATFORMS.index("linux-x64")]
    index["data"].append(copy.deepcopy(input_entry(index, "linux-x64")))
    with pytest.raises(repo_index.RepoIndexError) as error:
        repo_index.rewrite_index(index, BASE, names)
    assert linux in str(error.value)
    assert "twice" in str(error.value)


def test_rewrite_index_refuses_a_missing_platform(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    index = blender_like_index(assets, SCANDIR_ORDER)
    names = repo_index.index_zip_names(ID, V)
    macos = names[release.RELEASE_PLATFORMS.index("macos-arm64")]
    index["data"].remove(input_entry(index, "macos-arm64"))
    with pytest.raises(repo_index.RepoIndexError) as error:
        repo_index.rewrite_index(index, BASE, names)
    assert macos in str(error.value)


def test_rewrite_index_refuses_a_base_url_without_its_slash(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    index = blender_like_index(assets, SCANDIR_ORDER)
    with pytest.raises(repo_index.RepoIndexError) as error:
        repo_index.rewrite_index(index, "https://example.org/d", repo_index.index_zip_names(ID, V))
    assert "example.org/d" in str(error.value)


def test_write_and_verify_a_positive_index(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    index = positive_index(assets)
    site = tmp_path / "site"
    site.mkdir()
    path = site / "index.json"

    repo_index.write_index(index, path)

    assert path.read_text(encoding="utf-8") == json.dumps(index, indent=2) + "\n"
    repo_index.verify_index(path, assets, BASE, extension_id=ID, version=V)


def _without(index: dict, platform: str) -> dict:
    """A deep copy of `index` with the entry of `platform` removed."""
    variant = copy.deepcopy(index)
    del variant["data"][release.RELEASE_PLATFORMS.index(platform)]
    return variant


def _entry(index: dict, platform: str) -> dict:
    """The entry of `platform` in `index`."""
    return index["data"][release.RELEASE_PLATFORMS.index(platform)]


def _flip_last_hash_digit(index: dict, platform: str) -> dict:
    """A deep copy of `index` whose `platform` archive_hash has its last hex digit replaced."""
    variant = copy.deepcopy(index)
    entry = _entry(variant, platform)
    digest = entry["archive_hash"]
    entry["archive_hash"] = digest[:-1] + ("0" if digest[-1] != "0" else "1")
    return variant


def _swap(index: dict, first: str, second: str) -> dict:
    """A deep copy of `index` whose `first` and `second` entries are swapped."""
    variant = copy.deepcopy(index)
    a = release.RELEASE_PLATFORMS.index(first)
    b = release.RELEASE_PLATFORMS.index(second)
    variant["data"][a], variant["data"][b] = variant["data"][b], variant["data"][a]
    return variant


def _relative_linux_url(index: dict) -> dict:
    """A deep copy of `index` whose Linux archive_url is Blender's relative one."""
    variant = copy.deepcopy(index)
    names = repo_index.index_zip_names(ID, V)
    _entry(variant, "linux-x64")["archive_url"] = "./" + names[0]
    return variant


def _extra_website(index: dict) -> dict:
    """A deep copy of `index` whose macOS entry gains a website."""
    variant = copy.deepcopy(index)
    _entry(variant, "macos-arm64")["website"] = "https://example.org"
    return variant


def _python_312(index: dict) -> dict:
    """A deep copy of `index` whose Linux entry lists Python 3.12."""
    variant = copy.deepcopy(index)
    _entry(variant, "linux-x64")["python_versions"] = ["3.12"]
    return variant


def _linux_version(index: dict) -> dict:
    """A deep copy of `index` whose Linux entry names another version."""
    variant = copy.deepcopy(index)
    _entry(variant, "linux-x64")["version"] = "0.0.0"
    return variant


def _blocklist(index: dict) -> dict:
    """A deep copy of `index` with a non-empty blocklist."""
    variant = copy.deepcopy(index)
    variant["blocklist"] = [{"id": ID, "reason": "test"}]
    return variant


def _schema(index: dict) -> dict:
    """A deep copy of `index` with another schema version."""
    variant = copy.deepcopy(index)
    variant["version"] = "v2"
    return variant


def _windows_size(index: dict) -> dict:
    """A deep copy of `index` whose Windows archive_size is one byte too large."""
    variant = copy.deepcopy(index)
    _entry(variant, "windows-x64")["archive_size"] += 1
    return variant


def test_verify_refuses_a_missing_platform_entry(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    path = written_index(tmp_path, assets)
    repo_index.write_index(_without(positive_index(assets), "macos-arm64"), path)
    with pytest.raises(repo_index.RepoIndexError, match=r"missing: \['macos-arm64'\]"):
        repo_index.verify_index(path, assets, BASE, extension_id=ID, version=V)


def test_verify_refuses_swapped_entries(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    path = written_index(tmp_path, assets)
    repo_index.write_index(_swap(positive_index(assets), "linux-x64", "macos-arm64"), path)
    with pytest.raises(repo_index.RepoIndexError) as error:
        repo_index.verify_index(path, assets, BASE, extension_id=ID, version=V)
    assert "missing: [], unexpected: []" in str(error.value)


def test_verify_refuses_a_relative_archive_url(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    path = written_index(tmp_path, assets)
    repo_index.write_index(_relative_linux_url(positive_index(assets)), path)
    with pytest.raises(repo_index.RepoIndexError) as error:
        repo_index.verify_index(path, assets, BASE, extension_id=ID, version=V)
    assert repo_index.index_zip_names(ID, V)[0] in str(error.value)
    assert "archive_url" in str(error.value)


def test_verify_refuses_a_wrong_archive_hash(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    path = written_index(tmp_path, assets)
    repo_index.write_index(_flip_last_hash_digit(positive_index(assets), "linux-x64"), path)
    with pytest.raises(repo_index.RepoIndexError) as error:
        repo_index.verify_index(path, assets, BASE, extension_id=ID, version=V)
    assert repo_index.index_zip_names(ID, V)[0] in str(error.value)
    assert "archive_hash" in str(error.value)


def test_verify_refuses_a_wrong_archive_size(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    path = written_index(tmp_path, assets)
    repo_index.write_index(_windows_size(positive_index(assets)), path)
    with pytest.raises(repo_index.RepoIndexError) as error:
        repo_index.verify_index(path, assets, BASE, extension_id=ID, version=V)
    assert repo_index.index_zip_names(ID, V)[2] in str(error.value)
    assert "archive_size" in str(error.value)


def test_verify_refuses_an_extra_manifest_field(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    path = written_index(tmp_path, assets)
    repo_index.write_index(_extra_website(positive_index(assets)), path)
    with pytest.raises(repo_index.RepoIndexError) as error:
        repo_index.verify_index(path, assets, BASE, extension_id=ID, version=V)
    assert repo_index.index_zip_names(ID, V)[1] in str(error.value)
    assert "website" in str(error.value)


def test_verify_refuses_other_python_versions(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    path = written_index(tmp_path, assets)
    repo_index.write_index(_python_312(positive_index(assets)), path)
    with pytest.raises(repo_index.RepoIndexError, match="python_versions"):
        repo_index.verify_index(path, assets, BASE, extension_id=ID, version=V)


def test_verify_refuses_another_version(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    path = written_index(tmp_path, assets)
    repo_index.write_index(_linux_version(positive_index(assets)), path)
    with pytest.raises(repo_index.RepoIndexError) as error:
        repo_index.verify_index(path, assets, BASE, extension_id=ID, version=V)
    assert repo_index.index_zip_names(ID, V)[0] in str(error.value)
    assert "version" in str(error.value)


def test_verify_refuses_a_blocklist(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    path = written_index(tmp_path, assets)
    repo_index.write_index(_blocklist(positive_index(assets)), path)
    with pytest.raises(repo_index.RepoIndexError, match="blocklist"):
        repo_index.verify_index(path, assets, BASE, extension_id=ID, version=V)


def test_verify_refuses_another_schema_version(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    path = written_index(tmp_path, assets)
    repo_index.write_index(_schema(positive_index(assets)), path)
    with pytest.raises(repo_index.RepoIndexError, match="v2"):
        repo_index.verify_index(path, assets, BASE, extension_id=ID, version=V)


def test_verify_refuses_a_non_canonical_file(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    path = written_index(tmp_path, assets)
    path.write_text(json.dumps(positive_index(assets), indent=4) + "\n", encoding="utf-8")
    with pytest.raises(repo_index.RepoIndexError, match="canonical"):
        repo_index.verify_index(path, assets, BASE, extension_id=ID, version=V)


def test_verify_refuses_a_zip_changed_after_the_index_was_written(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    path = written_index(tmp_path, assets)
    windows = assets / repo_index.index_zip_names(ID, V)[2]
    windows.write_bytes(windows.read_bytes() + b"\0")
    with pytest.raises(repo_index.RepoIndexError) as error:
        repo_index.verify_index(path, assets, BASE, extension_id=ID, version=V)
    assert windows.name in str(error.value)
    assert "archive_size" in str(error.value)


def test_verify_refuses_a_missing_zip(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    path = written_index(tmp_path, assets)
    linux = assets / repo_index.index_zip_names(ID, V)[0]
    linux.unlink()
    with pytest.raises(repo_index.RepoIndexError) as error:
        repo_index.verify_index(path, assets, BASE, extension_id=ID, version=V)
    assert linux.name in str(error.value)


def test_verify_refuses_a_zip_of_another_version(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    path = written_index(tmp_path, assets)
    version_line = re.compile(rf'^version = "{re.escape(V)}"$', re.MULTILINE)
    assert len(version_line.findall(SOURCE_MANIFEST)) == 1
    other_manifest = version_line.sub('version = "9.9.9"', SOURCE_MANIFEST)
    linux = assets / repo_index.index_zip_names(ID, V)[0]
    write_split_zip(linux, other_manifest, "linux-x64", WHEELS["linux-x64"])
    repo_index.write_index(
        repo_index.rewrite_index(
            blender_like_index(assets, SCANDIR_ORDER), BASE, repo_index.index_zip_names(ID, V)
        ),
        path,
    )
    with pytest.raises(repo_index.RepoIndexError) as error:
        repo_index.verify_index(path, assets, BASE, extension_id=ID, version=V)
    assert linux.name in str(error.value)
    assert "9.9.9" in str(error.value)


def test_check_urls_reads_file_urls_in_platform_order(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    base = assets.resolve().as_uri() + "/"
    names = repo_index.index_zip_names(ID, V)
    index = repo_index.rewrite_index(blender_like_index(assets, SCANDIR_ORDER), base, names)
    site = tmp_path / "site"
    site.mkdir()
    path = site / "index.json"
    repo_index.write_index(index, path)

    assert repo_index.check_urls(path) == [base + name for name in names]


def test_check_urls_refuses_a_tampered_archive(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    base = assets.resolve().as_uri() + "/"
    names = repo_index.index_zip_names(ID, V)
    index = repo_index.rewrite_index(blender_like_index(assets, SCANDIR_ORDER), base, names)
    site = tmp_path / "site"
    site.mkdir()
    path = site / "index.json"
    repo_index.write_index(index, path)
    macos = assets / names[1]
    tampered = bytearray(macos.read_bytes())
    tampered[-1] ^= 0xFF
    macos.write_bytes(bytes(tampered))

    with pytest.raises(repo_index.RepoIndexError) as error:
        repo_index.check_urls(path)
    assert base + names[1] in str(error.value)
    assert "sha256" in str(error.value)


def test_check_urls_refuses_a_missing_archive(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    base = assets.resolve().as_uri() + "/"
    names = repo_index.index_zip_names(ID, V)
    index = repo_index.rewrite_index(blender_like_index(assets, SCANDIR_ORDER), base, names)
    site = tmp_path / "site"
    site.mkdir()
    path = site / "index.json"
    repo_index.write_index(index, path)
    (assets / names[2]).unlink()

    with pytest.raises(repo_index.RepoIndexError) as error:
        repo_index.check_urls(path)
    assert base + names[2] in str(error.value)


def _generate_args(tmp_path: Path, blender: Path, assets: Path, base_url: str) -> list[str]:
    """The arguments of `generate`, into `<tmp>/site` from `<tmp>/work`."""
    return [
        "generate",
        "--blender",
        str(blender),
        "--assets-dir",
        str(assets),
        "--base-url",
        base_url,
        "--out-dir",
        str(tmp_path / "site"),
        "--work-dir",
        str(tmp_path / "work"),
    ]


def test_generate_refuses_missing_assets_before_it_runs_blender(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    proc = run_tool(
        *_generate_args(tmp_path, tmp_path / "no-blender", empty, "https://example.org/d/")
    )
    assert proc.returncode == 1
    assert proc.stdout == ""
    assert proc.stderr.startswith("repo_index: ")
    assert repo_index.index_zip_names(ID, V)[0] in proc.stderr
    assert not (tmp_path / "work").exists()
    assert not (tmp_path / "site").exists()


def test_generate_refuses_a_missing_blender(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    proc = run_tool(
        *_generate_args(tmp_path, tmp_path / "no-blender", assets, "https://example.org/d/")
    )
    assert proc.returncode == 1
    assert proc.stdout == ""
    assert proc.stderr.startswith("repo_index: ")
    assert "no-blender" in proc.stderr
    assert not (tmp_path / "work").exists()
    assert not (tmp_path / "site").exists()


def test_generate_refuses_an_existing_out_dir(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    (tmp_path / "site").mkdir()
    proc = run_tool(
        *_generate_args(tmp_path, Path(sys.executable), assets, "https://example.org/d/")
    )
    assert proc.returncode == 1
    assert proc.stdout == ""
    assert proc.stderr.startswith("repo_index: ")
    assert str(tmp_path / "site") in proc.stderr
    assert not (tmp_path / "work").exists()


def test_generate_refuses_an_http_base_url(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    proc = run_tool(
        *_generate_args(tmp_path, Path(sys.executable), assets, "http://example.org/d/")
    )
    assert proc.returncode == 1
    assert proc.stdout == ""
    assert proc.stderr.startswith("repo_index: ")
    assert "http://example.org/d/" in proc.stderr
    assert not (tmp_path / "work").exists()
    assert not (tmp_path / "site").exists()


def test_base_url_and_pages_url_on_the_command_line() -> None:
    proc = run_tool("base-url", "--repository", repo_index.CANONICAL_REPOSITORY)
    assert proc.returncode == 0
    assert proc.stdout == repo_index.release_base_url(repo_index.CANONICAL_REPOSITORY, V) + "\n"

    proc = run_tool("pages-url", "--repository", repo_index.CANONICAL_REPOSITORY)
    assert proc.returncode == 0
    assert proc.stdout == repo_index.pages_index_url(repo_index.CANONICAL_REPOSITORY) + "\n"

    proc = run_tool("pages-url", "--repository", "bad")
    assert proc.returncode == 1
    assert proc.stdout == ""


def test_verify_and_check_urls_on_the_command_line(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    names = repo_index.index_zip_names(ID, V)
    path = written_index(tmp_path, assets)

    proc = run_tool(
        "verify",
        "--index",
        str(path),
        "--assets-dir",
        str(assets),
        "--base-url",
        BASE,
    )
    assert proc.returncode == 0
    assert proc.stdout == ""

    base = assets.resolve().as_uri() + "/"
    index = repo_index.rewrite_index(blender_like_index(assets, SCANDIR_ORDER), base, names)
    local = tmp_path / "local"
    local.mkdir()
    local_path = local / "index.json"
    repo_index.write_index(index, local_path)

    proc = run_tool("check-urls", "--index", str(local_path))
    assert proc.returncode == 0
    assert proc.stdout == "".join(f"{base + name}: OK\n" for name in names)


def test_the_tool_is_standard_library_only() -> None:
    proc = subprocess.run(
        [
            sys.executable,
            "-I",
            "-S",
            "-c",
            "import runpy, sys; runpy.run_path(sys.argv[1], run_name='stdlib_check')",
            str(TOOL),
        ],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr


def test_the_install_guide_has_the_sections_and_the_labels() -> None:
    guide = (REPO_ROOT / "docs" / "install.md").read_text(encoding="utf-8")
    assert [line for line in guide.splitlines() if line.startswith("## ")] == [
        "## Install from the remote repository",
        "## Updates",
        "## Install from disk",
        "## Uninstall",
        "## Platform notes",
        "## What Blender downloads",
        "## Troubleshooting",
    ]
    assert repo_index.pages_index_url(repo_index.CANONICAL_REPOSITORY) in guide
    assert "https://github.com/m516/blender-painterly-render-plugin/releases" in guide
    for platform in release.RELEASE_PLATFORMS:
        assert f"`{platform}`" in guide
    for name in repo_index.index_zip_names(ID, "<version>"):
        assert name in guide
    assert f"Blender {release.read_manifest(REPO_ROOT)['blender_version_min']} or later" in guide
    for label in (
        "**Allow Online Access**",
        "**Get Extensions**",
        "**Repositories**",
        "**Add Remote Repository**",
        "**URL**",
        "**Check for Updates on Startup**",
        "**Requires Access Token**",
        "**Create**",
        "**Install**",
        "**Refresh Remote**",
        "**Update**",
        "**Update All**",
        "**Install Available Updates**",
        "**Install from Disk...**",
        "**Uninstall**",
        "**Remove Repository & Files**",
    ):
        assert label in guide


def test_the_readme_points_at_the_install_guide() -> None:
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert "docs/install.md" in readme
    assert repo_index.pages_index_url(repo_index.CANONICAL_REPOSITORY) in readme
