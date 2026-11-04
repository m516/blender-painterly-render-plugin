#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build and verify the remote-repository index of a Painterly release (card T8.2).

Usage::

    repo_index.py generate --blender PATH --assets-dir DIR
            (--repository OWNER/NAME | --base-url URL)
            [--out-dir dist/site] [--work-dir build/repo-index]
    repo_index.py verify --index PATH --assets-dir DIR (--repository OWNER/NAME | --base-url URL)
    repo_index.py check-urls --index PATH
    repo_index.py base-url --repository OWNER/NAME
    repo_index.py pages-url --repository OWNER/NAME

``generate`` runs ``blender --command extension server-generate`` over exactly the release's zips,
rewrites every ``archive_url`` from Blender's relative ``./<zip>`` to the zip's absolute download
URL in the GitHub Release ``v<version>``, orders the entries by platform and verifies every byte of
the result against the zips. It prints the path of ``index.json``; Blender's output goes to stderr.

``check-urls`` downloads every ``archive_url`` and compares its size and SHA-256 with the index.

The tool relies on Blender 5.2.2 (``scripts/addons_core/bl_pkg/cli/blender_ext.py``):

- ``subcmd_server.generate`` writes ``{"version": "v1", "blocklist": [], "data": [...]}`` with
  ``json.dump(..., indent=2)`` and no trailing newline, one entry per ``*.zip`` of the directory, in
  ``os.scandir`` order;
- it builds each entry from the zip's ``blender_manifest.toml``, after
  ``pkg_manifest_dict_apply_build_generated_table`` has replaced ``platforms`` and ``wheels`` from
  ``[build.generated]``: every field of ``PkgManifest`` the manifest sets except ``wheels``, plus
  ``python_versions`` (``python_versions_from_wheel`` gives only the major version of an abi3 tag),
  ``archive_url = "./" + pathname2url(<zip name>)``, ``archive_size`` and
  ``archive_hash = "sha256:" + <lowercase hex>``;
- the client resolves an ``archive_url`` that starts with ``./`` against the repository URL and uses
  any other value as given (``subcmd_client.install_packages``), through
  ``urllib.request.urlopen``, which follows redirects.

Every check in this module is an exact equality, never a tolerance: a byte differs or it does not.
Standard library only, because the release workflow runs this tool under ``actions/setup-python``
without the project venv.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tomllib
import urllib.request
import zipfile
from collections.abc import Sequence
from pathlib import Path, PurePosixPath
from types import ModuleType

# Blender's repository file name (PKG_REPO_LIST_FILENAME) and the "version" value that
# subcmd_server.generate writes (scripts/addons_core/bl_pkg/cli/blender_ext.py, v5.2.2).
INDEX_NAME = "index.json"
INDEX_SCHEMA_VERSION = "v1"
# The fields of PkgManifest (blender_ext.py v5.2.2), in declaration order, without "wheels".
# subcmd_server.generate copies each one that an archive's manifest sets into its entry, after
# [build.generated] has replaced "platforms" and "wheels", and pops "wheels".
INDEX_MANIFEST_FIELDS = (
    "schema_version",
    "id",
    "name",
    "tagline",
    "version",
    "type",
    "maintainer",
    "license",
    "blender_version_min",
    "blender_version_max",
    "website",
    "copyright",
    "permissions",
    "tags",
    "platforms",
)
# python_versions_from_wheel (blender_ext.py v5.2.2) gives only the major version of an abi3
# wheel, and subcmd_server.generate stores it as "python_versions". Every release wheel is abi3
# (T8.1, check_wheels).
ABI3_PYTHON_VERSIONS = ("3",)
# https: the GitHub Release download URLs; file: the local client test. Blender's client accepts
# both (URL_KNOWN_PREFIX).
BASE_URL_SCHEMES = ("https", "file")
# The repository this project is published from (docs/plan.md, Context). It is the upstream
# repository: the README and docs/install.md state its Pages URL. A fork's workflow passes its own
# --repository "$GITHUB_REPOSITORY" (Step 2), so the fork's index and its Pages URL both name the
# fork, and its users need pages_index_url(<fork>).
CANONICAL_REPOSITORY = "m516/blender-painterly-render-plugin"
# GitHub's OWNER/NAME. The owner has ASCII letters, digits and inner hyphens; the name has ASCII
# letters, digits, ".", "_" and "-".
REPOSITORY_FORM = re.compile(
    r"(?P<owner>[0-9A-Za-z](?:[0-9A-Za-z-]*[0-9A-Za-z])?)/(?P<name>[0-9A-Za-z._-]+)"
)
# Honest tool identification for check-urls: it names this tool and this repository and
# impersonates no client.
USER_AGENT = "painterly-repo-index/0.1 (+https://github.com/m516/blender-painterly-render-plugin)"
# Socket timeout in seconds for each network read, and the read size in bytes. Neither changes
# any downloaded byte.
NETWORK_TIMEOUT_S = 120
IO_CHUNK_BYTES = 1 << 20

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent


def _load_tool(name: str) -> ModuleType:
    """Import a sibling tool by file path and return it.

    Under ``python -I`` the script's directory is not on ``sys.path``, so the sibling tools are
    loaded by file path. Each is registered in ``sys.modules`` under a private name before it runs,
    so code that looks its own module up there works.
    """
    path = TOOLS_DIR / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"_painterly_tool_{name}", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_build_extension = _load_tool("build_extension")
_release = _load_tool("release")


class RepoIndexError(Exception):
    """A precondition or a check failed; the message names what and where."""


def release_tag(version: str) -> str:
    """``v<version>``: the tag of the GitHub Release the index's URLs point into.

    A dry-run tag never gets a Release, so the index always points at ``v<version>``, in every mode.
    """
    return f"v{version}"


def _split_repository(repository: str) -> tuple[str, str]:
    """``(owner, name)`` of an ``OWNER/NAME`` repository.

    Raises:
        RepoIndexError: if ``repository`` is not of GitHub's OWNER/NAME form.
    """
    match = REPOSITORY_FORM.fullmatch(repository)
    if match is None:
        raise RepoIndexError(f"repository {repository!r} is not OWNER/NAME")
    return match.group("owner"), match.group("name")


def release_base_url(repository: str, version: str) -> str:
    """The URL prefix of the release's assets: GitHub's download URL of ``v<version>``, with ``/``.

    This is the download URL of T8.1's release assets without the asset name.

    Raises:
        RepoIndexError: if ``repository`` is not of GitHub's OWNER/NAME form.
    """
    owner, name = _split_repository(repository)
    return f"https://github.com/{owner}/{name}/releases/download/{release_tag(version)}/"


def pages_index_url(repository: str) -> str:
    """The URL of the index on GitHub Pages, which users paste as a remote repository.

    GitHub serves a project site at ``https://<owner>.github.io/<name>/``, whose host name is
    lowercase.

    Raises:
        RepoIndexError: if ``repository`` is not of GitHub's OWNER/NAME form.
    """
    owner, name = _split_repository(repository)
    return f"https://{owner.lower()}.github.io/{name}/{INDEX_NAME}"


def index_zip_names(extension_id: str, version: str) -> list[str]:
    """The three extension zip names of a release, in ``RELEASE_PLATFORMS`` order."""
    return [
        _build_extension.extension_zip_name(extension_id, version, platform)
        for platform in _release.RELEASE_PLATFORMS
    ]


def check_base_url(base_url: str) -> None:
    """Check that ``base_url`` is an absolute ``https://`` or ``file://`` URL ending in ``/``.

    Raises:
        RepoIndexError: otherwise. Blender's client resolves a relative ``archive_url`` against the
            repository URL, so a base URL without its final ``/`` would produce a wrong path.
    """
    schemes = tuple(f"{scheme}://" for scheme in BASE_URL_SCHEMES)
    if not base_url.startswith(schemes) or not base_url.endswith("/"):
        raise RepoIndexError(
            f"base URL {base_url!r} must start with https:// or file:// and end with /"
        )


def run_server_generate(blender: Path, repo_dir: Path) -> dict:
    """Run ``blender --command extension server-generate`` and return the index it wrote.

    Args:
        blender: the Blender executable.
        repo_dir: the directory that holds exactly the release's zips.

    Returns:
        ``json.loads`` of ``<repo_dir>/index.json``.

    Raises:
        RepoIndexError: if the command exits nonzero or writes no index. An archive that fails
            validation is only logged and skipped, and the exit status is still 0, so the caller
            counts the entries.
    """
    proc = subprocess.run(
        [str(blender), "--command", "extension", "server-generate", "--repo-dir", str(repo_dir)],
        capture_output=True,
        text=True,
    )
    # Capturing, rather than passing sys.stderr as stdout, works under any pytest capture mode.
    sys.stderr.write(proc.stdout)
    sys.stderr.write(proc.stderr)
    if proc.returncode != 0:
        raise RepoIndexError(f"server-generate exited {proc.returncode} for {repo_dir}")
    index_path = repo_dir / INDEX_NAME
    if not index_path.is_file():
        raise RepoIndexError(f"server-generate wrote no {index_path}")
    return json.loads(index_path.read_text(encoding="utf-8"))


def rewrite_index(index: dict, base_url: str, zip_names: Sequence[str]) -> dict:
    """Rewrite every relative ``archive_url`` and order the entries by platform.

    The result is a new dict: ``index`` is never modified.

    Args:
        index: the dict ``server-generate`` produced.
        base_url: the URL prefix of the release's assets, ending in ``/``.
        zip_names: the three zip names, in ``RELEASE_PLATFORMS`` order.

    Returns:
        ``{**index, "data": [...]}`` whose entries are in ``zip_names`` order and whose
        ``archive_url`` values are ``base_url + <zip name>``.

    Raises:
        RepoIndexError: for a base URL that ``check_base_url`` refuses, an entry whose
            ``archive_url`` is not ``"./" + <one of zip_names>``, a name listed twice, or a name
            with no entry.
    """
    check_base_url(base_url)
    entries: dict[str, dict] = {}
    for entry in index["data"]:
        url = entry.get("archive_url")
        matched = [name for name in zip_names if url == "./" + name]
        if len(matched) != 1:
            raise RepoIndexError(
                f"index entry archive_url {url!r} is not './' + one of {list(zip_names)}"
            )
        name = matched[0]
        if name in entries:
            raise RepoIndexError(f"index lists {name} twice")
        entries[name] = {**entry, "archive_url": base_url + name}
    missing = [name for name in zip_names if name not in entries]
    if missing:
        raise RepoIndexError(f"index has no entry for {', '.join(missing)}")
    # server-generate lists the entries in os.scandir order; the index lists them by platform.
    return {**index, "data": [entries[name] for name in zip_names]}


def write_index(index: dict, path: Path) -> None:
    """Write ``index`` as Blender's own formatting plus a final newline, UTF-8."""
    path.write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")


def _sha256_of_file(path: Path) -> str:
    """The lowercase hex SHA-256 of ``path``, read in ``IO_CHUNK_BYTES`` blocks."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(IO_CHUNK_BYTES), b""):
            digest.update(block)
    return digest.hexdigest()


def expected_entry(
    zip_path: Path, platform: str, archive_url: str, *, extension_id: str, version: str
) -> dict:
    """The index entry ``server-generate`` writes for ``zip_path``, with an absolute URL.

    The entry holds every ``INDEX_MANIFEST_FIELDS`` value the zip's manifest sets, after
    ``[build.generated]`` has replaced ``platforms`` and ``wheels``, then ``python_versions``,
    ``archive_url``, ``archive_size`` and ``archive_hash``, in that order.

    Args:
        zip_path: the extension zip of one platform.
        platform: the Blender platform, e.g. ``linux-x64``.
        archive_url: the absolute URL of the zip.
        extension_id: the manifest's ``id``, e.g. ``painterly``.
        version: the release version.

    Raises:
        RepoIndexError: if the zip cannot be opened, has no ``blender_manifest.toml`` at its root,
            has no ``[build.generated]`` table, names another id or version, lists another
            platform, or has a wheel whose name is not a wheel name or is not abi3.
    """
    manifest_name = _release.MANIFEST_NAME
    try:
        with zipfile.ZipFile(zip_path) as archive:
            names = [name for name in archive.namelist() if not name.endswith("/")]
            if manifest_name not in names:
                raise RepoIndexError(f"{zip_path}: no {manifest_name} at its root")
            manifest = tomllib.loads(archive.read(manifest_name).decode("utf-8"))
    except (OSError, zipfile.BadZipFile) as error:
        raise RepoIndexError(f"{zip_path}: cannot be opened: {error}") from error
    except tomllib.TOMLDecodeError as error:
        raise RepoIndexError(f"{zip_path}: {manifest_name} is not valid TOML: {error}") from error

    generated = manifest.get("build", {}).get("generated")
    if generated is None:
        raise RepoIndexError(
            f"{zip_path} has no [build.generated] table: not built with --split-platforms"
        )
    if manifest.get("id") != extension_id:
        raise RepoIndexError(
            f"{zip_path}: the manifest's id is {manifest.get('id')!r}, not {extension_id!r}"
        )
    if manifest.get("version") != version:
        raise RepoIndexError(
            f"{zip_path}: the manifest's version is {manifest.get('version')!r}, not {version!r}"
        )
    if generated.get("platforms") != [platform]:
        raise RepoIndexError(
            f"{zip_path}: [build.generated] platforms is {generated.get('platforms')!r}, "
            f"not {[platform]!r}"
        )
    for wheel in generated.get("wheels", []):
        try:
            parsed = _build_extension.parse_wheel_filename(PurePosixPath(wheel).name)
        except ValueError as error:
            raise RepoIndexError(f"{zip_path}: {error}") from error
        if parsed.abi != _release.STABLE_ABI_TAG:
            raise RepoIndexError(
                f"{zip_path}: {PurePosixPath(wheel).name} has the abi tag {parsed.abi!r}, "
                f"not {_release.STABLE_ABI_TAG!r}"
            )

    merged = {
        **manifest,
        "platforms": generated["platforms"],
        "wheels": generated["wheels"],
    }
    entry = {key: merged[key] for key in INDEX_MANIFEST_FIELDS if key in merged}
    entry["python_versions"] = list(ABI3_PYTHON_VERSIONS)
    entry["archive_url"] = archive_url
    entry["archive_size"] = zip_path.stat().st_size
    entry["archive_hash"] = "sha256:" + _sha256_of_file(zip_path)
    return entry


def verify_index(
    index_path: Path, assets_dir: Path, base_url: str, *, extension_id: str, version: str
) -> None:
    """Check an index byte for byte against the zips of ``assets_dir``.

    The checks, in order, each raising on its first failure: the base URL; the file's canonical
    format; its top-level keys, schema version and empty blocklist; one entry per platform in
    ``RELEASE_PLATFORMS`` order; and each entry equal to ``expected_entry`` of its zip.

    Raises:
        RepoIndexError: on the first failing check.
    """
    check_base_url(base_url)
    try:
        text = index_path.read_text(encoding="utf-8")
        index = json.loads(text)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise RepoIndexError(f"{index_path}: {error}") from error
    if text != json.dumps(index, indent=2) + "\n":
        raise RepoIndexError(
            f"{index_path.name} is not in the canonical format json.dumps(index, indent=2) plus a "
            "newline"
        )
    if list(index) != ["version", "blocklist", "data"]:
        raise RepoIndexError(
            f"{index_path.name}: the top-level keys are {list(index)}, not "
            "['version', 'blocklist', 'data']"
        )
    if index["version"] != INDEX_SCHEMA_VERSION:
        raise RepoIndexError(
            f"{index_path.name}: version is {index['version']!r}, not {INDEX_SCHEMA_VERSION!r}"
        )
    if index["blocklist"] != []:
        raise RepoIndexError(f"{index_path.name}: blocklist is {index['blocklist']!r}, not []")

    expected_platforms = [[platform] for platform in _release.RELEASE_PLATFORMS]
    found = [entry.get("platforms") for entry in index["data"]]
    if found != expected_platforms:
        missing = [platform for platform in _release.RELEASE_PLATFORMS if [platform] not in found]
        unexpected = [platforms for platforms in found if platforms not in expected_platforms]
        raise RepoIndexError(
            f"{index_path.name}: the entries list platforms {found}; expected one entry per "
            f"platform in the order {list(_release.RELEASE_PLATFORMS)} (missing: {missing}, "
            f"unexpected: {unexpected})"
        )

    names = index_zip_names(extension_id, version)
    for position, platform in enumerate(_release.RELEASE_PLATFORMS):
        name = names[position]
        zip_path = assets_dir / name
        if not zip_path.is_file():
            raise RepoIndexError(f"{assets_dir}: no {name}")
        expected = expected_entry(
            zip_path, platform, base_url + name, extension_id=extension_id, version=version
        )
        entry = index["data"][position]
        if entry == expected:
            continue
        keys = sorted(set(entry) | set(expected))
        differing = [key for key in keys if entry.get(key) != expected.get(key)]
        raise RepoIndexError(
            f"{index_path.name}: the entry for {name} differs from the archive in "
            f"{', '.join(differing)}"
        )


def generate_index(
    blender: Path,
    assets_dir: Path,
    base_url: str,
    out_dir: Path,
    work_dir: Path,
    *,
    extension_id: str,
    version: str,
) -> Path:
    """Generate the index of ``assets_dir``'s release into ``out_dir`` and verify it.

    Every check runs before Blender does and before anything is written.

    Args:
        blender: the Blender executable that runs ``server-generate``.
        assets_dir: the directory that holds the three extension zips.
        base_url: the URL prefix of the release's assets, ending in ``/``.
        out_dir: where ``index.json`` is written; it must not exist yet.
        work_dir: where Blender runs, in ``<work_dir>/repo``.
        extension_id: the manifest's ``id``.
        version: the release version.

    Returns:
        ``out_dir / INDEX_NAME``.

    Raises:
        RepoIndexError: if a check fails, ``server-generate`` fails, or the result does not verify.
    """
    check_base_url(base_url)
    names = index_zip_names(extension_id, version)
    missing = [name for name in names if not (assets_dir / name).is_file()]
    if missing:
        raise RepoIndexError(f"{assets_dir}: missing {', '.join(missing)}")
    if not blender.is_file():
        raise RepoIndexError(f"{blender}: no Blender executable")
    if out_dir.exists():
        raise RepoIndexError(
            f"{out_dir} exists; remove it first: an index never mixes the output of two runs"
        )

    # server-generate lists every *.zip of its directory and reads a blender_repo.toml there, so
    # the directory holds exactly the release's zips.
    repo_dir = work_dir / "repo"
    if repo_dir.exists():
        shutil.rmtree(repo_dir)
    repo_dir.mkdir(parents=True)
    for name in names:
        shutil.copyfile(assets_dir / name, repo_dir / name)

    index = rewrite_index(run_server_generate(blender, repo_dir), base_url, names)
    out_dir.mkdir(parents=True)
    index_path = out_dir / INDEX_NAME
    write_index(index, index_path)
    verify_index(index_path, assets_dir, base_url, extension_id=extension_id, version=version)
    return index_path


def check_urls(index_path: Path) -> list[str]:
    """Download every ``archive_url`` of ``index_path`` and compare it with the index.

    Args:
        index_path: a verified ``index.json``.

    Returns:
        The URLs checked, in index order.

    Raises:
        RepoIndexError: if the index lists no packages, an ``archive_url`` is neither ``https://``
            nor ``file://``, a download fails, or a size or SHA-256 differs. urllib follows the
            redirect of GitHub's download URLs, as Blender's client does.
    """
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise RepoIndexError(f"{index_path}: {error}") from error
    entries = index["data"]
    if not entries:
        raise RepoIndexError(f"{index_path}: the index lists no packages")
    urls = []
    for entry in entries:
        url = entry["archive_url"]
        if not url.startswith(tuple(f"{scheme}://" for scheme in BASE_URL_SCHEMES)):
            raise RepoIndexError(
                f"{url}: not an absolute "
                f"{' or '.join(f'{scheme}://' for scheme in BASE_URL_SCHEMES)} URL"
            )
        digest = hashlib.sha256()
        size = 0
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=NETWORK_TIMEOUT_S) as response:
                for block in iter(lambda: response.read(IO_CHUNK_BYTES), b""):
                    size += len(block)
                    digest.update(block)
        except OSError as error:
            # URLError and HTTPError are OSErrors.
            raise RepoIndexError(f"{url}: {error}") from error
        if size != entry["archive_size"]:
            raise RepoIndexError(f"{url}: {size} bytes, but the index says {entry['archive_size']}")
        found = "sha256:" + digest.hexdigest()
        if found != entry["archive_hash"]:
            raise RepoIndexError(f"{url}: {found}, but the index says {entry['archive_hash']}")
        urls.append(url)
    return urls


def main(argv: list[str] | None = None) -> int:
    """The command line of the module docstring; ``repo_index: <reason>`` on stderr on failure."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    commands = parser.add_subparsers(dest="command", required=True)

    generate = commands.add_parser("generate", help="generate and verify the repository index")
    generate.add_argument("--blender", required=True, type=Path)
    generate.add_argument("--assets-dir", required=True, type=Path)
    generate_source = generate.add_mutually_exclusive_group(required=True)
    generate_source.add_argument("--repository", help="the GitHub repository, OWNER/NAME")
    generate_source.add_argument("--base-url", help="the URL prefix of the release's assets")
    generate.add_argument("--out-dir", type=Path, default=Path("dist") / "site")
    generate.add_argument("--work-dir", type=Path, default=Path("build") / "repo-index")

    verify = commands.add_parser("verify", help="check an index against the release's zips")
    verify.add_argument("--index", required=True, type=Path)
    verify.add_argument("--assets-dir", required=True, type=Path)
    verify_source = verify.add_mutually_exclusive_group(required=True)
    verify_source.add_argument("--repository", help="the GitHub repository, OWNER/NAME")
    verify_source.add_argument("--base-url", help="the URL prefix of the release's assets")

    check = commands.add_parser("check-urls", help="download every archive_url and compare it")
    check.add_argument("--index", required=True, type=Path)

    for name, help_text in (
        ("base-url", "print the URL prefix of the release's assets"),
        ("pages-url", "print the URL of the index on GitHub Pages"),
    ):
        subcommand = commands.add_parser(name, help=help_text)
        subcommand.add_argument("--repository", required=True)

    args = parser.parse_args(argv)
    try:
        extension_id = str(_release.read_manifest(REPO_ROOT)["id"])
        version = _release.release_version(REPO_ROOT)
        if args.command == "base-url":
            print(release_base_url(args.repository, version))
            return 0
        if args.command == "pages-url":
            print(pages_index_url(args.repository))
            return 0
        if args.command == "check-urls":
            for url in check_urls(args.index):
                print(f"{url}: OK")
            return 0
        base_url = release_base_url(args.repository, version) if args.repository else args.base_url
        if args.command == "verify":
            verify_index(
                args.index,
                args.assets_dir,
                base_url,
                extension_id=extension_id,
                version=version,
            )
            return 0
        print(
            generate_index(
                args.blender,
                args.assets_dir,
                base_url,
                args.out_dir,
                args.work_dir,
                extension_id=extension_id,
                version=version,
            )
        )
        return 0
    except (RepoIndexError, _release.ReleaseError) as error:
        print(f"repo_index: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
