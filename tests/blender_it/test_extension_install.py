"""Installing a newer extension zip over an older one loads the newer native module (BURST
wheelver).

The bug this guards: every build of the wheel had one name, so Blender kept the first
``_painterly.abi3.so`` it unpacked in the shared extension site-packages and ran a new add-on
against
it. This test builds two real wheels of one source tree (the second with the build-id override),
installs the first zip and then the second
into one isolated Blender profile, and checks three things:

- the profile's ``_painterly`` is the second build's (its ``version_info()["version"]``);
- Blender replaced the first wheel's ``painterly_core-*.dist-info`` folder;
- Blender starts with the add-on registered normally (the engine is selectable, no notice).

The stale case: the first build's ``.so`` put back over the second build's shows the notice of
``painterly.build_check`` and registers no engine, with no traceback.

The second build is the same source tree with the build-time override
``PAINTERLY_BUILD_ID_SUFFIX`` set (tools/wheel_version.py). No source file is edited, so a crash
leaves the tree clean and a concurrent build never sees a changed source. The override changes the
version the native module reports, and the test checks that. The test is slow (two wheel builds,
Blender runs) and skips without ``$BLENDER``.
"""

from __future__ import annotations

import importlib
import importlib.util
import os
import subprocess
import sys
import zipfile
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
BUILD_TOOL = REPO_ROOT / "tools" / "build_extension.py"
DEV_MODE = "dev"
MODE_ENV = "PAINTERLY_WHEEL_VERSION"
# The second build's override of the local version label (tools/wheel_version.py).
SUFFIX_ENV = "PAINTERLY_BUILD_ID_SUFFIX"
SECOND_SUFFIX = "b"
# The profile's Python environment for extension wheels (Blender 5.2's Python 3.13, see the add-on
# docs).
SITE_PACKAGES = Path("extensions") / ".local" / "lib" / "python3.13" / "site-packages"
# Blender's probe: what the registered add-on looks like to a fresh Blender that loaded the profile.
PROBE_SCRIPT = """
import addon_utils
import bpy

# The extension's module name, as tests/blender_it/run_reference.py enables it.
module = addon_utils.enable("bl_ext.user_default.painterly", default_set=True)
print("PROBE loaded", module is not None)
try:
    bpy.context.scene.render.engine = "PAINTERLY"
    engine_ok = True
except TypeError:
    engine_ok = False
print("PROBE engine", engine_ok)
print("PROBE notice", hasattr(bpy.types, "PAINTERLY_PT_stale_native"))
"""

pytestmark = pytest.mark.slow


def _load_by_path(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None, f"no module spec for {path}"
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


build_extension = _load_by_path("build_extension", BUILD_TOOL)


def _blender() -> Path:
    """The Blender executable of ``$BLENDER`` (the Makefile exports it), or skip."""
    if not os.environ.get("BLENDER"):
        pytest.skip("BLENDER is unset; `make blender` fetches Blender 5.2.2")
    blender = Path(os.environ["BLENDER"])
    if not blender.is_file():
        pytest.skip(f"no Blender executable at {blender}; run `make blender`")
    return blender


def _run(cmd: list[str], env: dict[str, str], what: str) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise AssertionError(
            f"{what} failed with status {proc.returncode}\nstdout:\n{proc.stdout}\n"
            f"stderr:\n{proc.stderr}"
        )
    return proc


def _build_wheel(out_dir: Path, suffix: str = "") -> Path:
    """Build the painterly-core wheel of the current source state, as ``build_extension`` does.

    The development rule (tools/wheel_version.py) names it, with ``suffix`` as the build-time
    override when it is not empty; the in-process backend is the project's own.
    """
    import scikit_build_core.build as backend

    out_dir.mkdir(parents=True)
    previous_cwd = Path.cwd()
    previous = {name: os.environ.get(name) for name in (MODE_ENV, SUFFIX_ENV)}
    os.environ[MODE_ENV] = DEV_MODE
    if suffix:
        os.environ[SUFFIX_ENV] = suffix
    else:
        os.environ.pop(SUFFIX_ENV, None)
    os.chdir(REPO_ROOT)
    try:
        backend.build_wheel(str(out_dir))
    finally:
        os.chdir(previous_cwd)
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
    wheels = sorted(out_dir.glob("painterly_core-*.whl"), key=lambda path: path.stat().st_mtime)
    assert wheels, f"the backend wrote no wheel to {out_dir}"
    return wheels[-1]


def _zip_for(blender: Path, wheel: Path, out_dir: Path) -> Path:
    """The extension zip of the Linux platform that carries ``wheel``, staged in a scratch
    folder."""
    zips = build_extension.build_extension(
        blender,
        [wheel],
        out_dir / "stage",
        out_dir / "zip",
        assets_dir=None,
    )
    assert len(zips) == 1 and zips[0].is_file(), zips
    return zips[0]


def _version_of(wheel: Path) -> str:
    return build_extension.parse_wheel_filename(wheel.name).version


@pytest.fixture(scope="module")
def builds(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Two wheels of one source tree, the second with the build-id override; and the zips of each.

    Built once for the module.
    """
    blender = _blender()
    root = tmp_path_factory.mktemp("wheelver")
    wheel_a = _build_wheel(root / "a-wheel")
    zip_a = _zip_for(blender, wheel_a, root / "a")
    wheel_b = _build_wheel(root / "b-wheel", suffix=SECOND_SUFFIX)
    zip_b = _zip_for(blender, wheel_b, root / "b")
    return {
        "blender": blender,
        "root": root,
        "wheel_a": wheel_a,
        "wheel_b": wheel_b,
        "zip_a": zip_a,
        "zip_b": zip_b,
    }


def _profile(root: Path, name: str) -> dict[str, str]:
    """A fresh, isolated Blender user directory and the environment that selects it."""
    resources = root / name
    resources.mkdir()
    env = dict(os.environ)
    env["BLENDER_USER_RESOURCES"] = str(resources)
    return env


def _site(env: dict[str, str]) -> Path:
    return Path(env["BLENDER_USER_RESOURCES"]) / SITE_PACKAGES


def _native_version(site: Path) -> str:
    """The version the ``_painterly`` in ``site`` reports, read by a separate interpreter."""
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]); import _painterly; "
        "print(_painterly.version_info()['version'])"
    )
    proc = _run([sys.executable, "-I", "-c", code, str(site)], dict(os.environ), "_painterly")
    return proc.stdout.strip()


def _install(blender: Path, env: dict[str, str], zip_path: Path) -> None:
    _run(
        [
            str(blender),
            "--command",
            "extension",
            "install-file",
            "-r",
            "user_default",
            "-e",
            str(zip_path),
        ],
        env,
        f"install {zip_path.name}",
    )


def _probe(blender: Path, env: dict[str, str], root: Path) -> dict[str, str]:
    """Start Blender on the profile and report whether the engine and the notice are registered."""
    root.mkdir(parents=True, exist_ok=True)
    script = root / "probe.py"
    script.write_text(PROBE_SCRIPT, encoding="utf-8")
    proc = _run(
        [
            str(blender),
            "-b",
            "--factory-startup",
            "--python-exit-code",
            "1",
            "--python",
            str(script),
        ],
        env,
        "Blender probe",
    )
    assert "Traceback" not in proc.stderr, proc.stderr
    return dict(
        line.split(" ", 2)[1:] for line in proc.stdout.splitlines() if line.startswith("PROBE ")
    )


def test_a_newer_zip_replaces_the_native_module(builds: dict[str, Path]) -> None:
    """Install zip A, then zip B: the profile holds B's wheel, B's native module, and a working
    add-on."""
    blender = builds["blender"]
    version_a = _version_of(builds["wheel_a"])
    version_b = _version_of(builds["wheel_b"])
    assert version_a != version_b, "the build-id override must give a second wheel version"
    assert version_b.endswith(f".{SECOND_SUFFIX}"), version_b

    env = _profile(builds["root"], "profile-ab")
    _install(blender, env, builds["zip_a"])
    assert _native_version(_site(env)) == version_a

    _install(blender, env, builds["zip_b"])
    site = _site(env)
    dist_infos = sorted(path.name for path in site.glob("painterly_core-*.dist-info"))
    assert dist_infos == [f"painterly_core-{version_b}.dist-info"], dist_infos
    assert _native_version(site) == version_b

    probe = _probe(blender, env, builds["root"] / "probe-ab")
    assert probe == {"loaded": "True", "engine": "True", "notice": "False"}, probe


def test_a_stale_native_module_shows_the_notice(builds: dict[str, Path]) -> None:
    """Zip B with zip A's ``.so`` put back: the notice registers, the engine does not, no
    traceback."""
    blender = builds["blender"]
    env = _profile(builds["root"], "profile-stale")
    _install(blender, env, builds["zip_b"])
    site = _site(env)

    with zipfile.ZipFile(builds["wheel_a"]) as wheel:
        member = next(name for name in wheel.namelist() if name.endswith("_painterly.abi3.so"))
        (site / "_painterly.abi3.so").write_bytes(wheel.read(member))
    assert _native_version(site) == _version_of(builds["wheel_a"])

    probe = _probe(blender, env, builds["root"] / "probe-stale")
    assert probe == {"loaded": "True", "engine": "False", "notice": "True"}, probe
