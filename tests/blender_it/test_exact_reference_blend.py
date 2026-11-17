"""
The Painterly test render recreated through Blender's interface, against the oracle (V1X-EXACT-08).

``tools/make_exact_reference.py`` builds the SPEC §9 scene from the Blender interface only
(standard operators, the Smallpaint Reference preset, node edits and Painterly panel properties).
The tests here install the extension zip in an isolated Blender profile, render the built file
through ``run_exact_reference.py``, and compare with the smallpaint oracle.

- T1, the exact tests: the Combined buffer equals the oracle's Combined buffer bit for bit, after
  the film mapping of ``film.scene_linear`` and ``film.to_blender_rows`` (as in
  ``test_extension_it.py``). The K counter and the object ids of the core built from the same file
  equal the oracle's ``k_consumed`` and ``object_id``. The oracle runs with ``--halton exact``
  (SPEC §2), so bit identity with the incremental generator is not claimed. The fast variant is 64
  px at 4 passes, the only overrides of the file's settings; the slow one is the preset's own 400
  px at 50 passes, no override. - The ensemble test: 18 renders of the file (seeds 1000-1017) and
  18 oracle renders at the same seeds (the oracle's default generator), 400 px at 50 passes.
  ``metrics.measure`` takes SPEC §7 sums of pairs of renders, so the 18 renders are 9 pairs, as in
  ``test_reference_blend.py``. The decision is ``ensemble.compare_ensembles`` at ``alpha = 0.01``
  over r0-r9 and the ``all.*`` keys. The PPM ``tests/data/reference/smallpaint_painterly.ppm`` is
  measured the same way (its 8-bit image as a sum at the passes of the render) and printed against
  the oracle's prediction intervals. Only the keys whose oracle interval contains the PPM value are
  asserted, and the test names them. - The convergence report (the card's Revision): the oracle at
  256 and 1024 passes, the mean absolute difference to the PPM over the interior and the top rows,
  and a per-region floor fit ``rms² = a/P + b``. It prints and asserts nothing; the report records
  the numbers.

The tests are slow and skip when their inputs are missing, so ``make test-slow`` and ``make check``
stay green on a machine without them: no executable at ``$BLENDER``, and no
``build/extension/zip_path.txt`` (``make extension`` writes it).

Nothing here is a tolerance. The renders are float32 EXR, which round-trips exactly, and the
decisions are the statistical ones of ``ensemble.py``.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
RUN_SCRIPT = Path(__file__).with_name("run_exact_reference.py")
BUILDER = REPO_ROOT / "tools" / "make_exact_reference.py"
# `make extension` writes the zip path here (tools/build_extension.py).
ZIP_PATH_FILE = REPO_ROOT / "build" / "extension" / "zip_path.txt"
# The golden reference of SPEC §0, the reference image of the metrics.
REFERENCE_PPM = REPO_ROOT / "tests" / "data" / "reference" / "smallpaint_painterly.ppm"
# The render cache of the oracle: this clone's own git-ignored .cache directory (R7).
CACHE_DIR = REPO_ROOT / ".cache" / "test-renders"

# R12: in a worker clone this project's own analysis package must be the one under test.
_ANALYSIS_DIR = REPO_ROOT / "analysis"
if str(_ANALYSIS_DIR) in sys.path:
    sys.path.remove(str(_ANALYSIS_DIR))
sys.path.insert(0, str(_ANALYSIS_DIR))
for _stale in [name for name in sys.modules if name.split(".")[0] == "painterly_analysis"]:
    del sys.modules[_stale]

from painterly_analysis import ensemble, metrics  # noqa: E402
from painterly_analysis.io import read_ppm, smallpaint_display  # noqa: E402
from painterly_analysis.oracle import run_many, run_oracle  # noqa: E402


def _load_by_path(name: str, path: Path) -> ModuleType:
    """Import a module by file path, so that the package (which imports ``bpy``) is not run."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None, f"no module spec for {path}"
    assert spec.loader is not None, f"no loader for {path}"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


scenes = _load_by_path("scenes", REPO_ROOT / "tests" / "core" / "scenes.py")
film = _load_by_path("painterly_film", REPO_ROOT / "src" / "blender" / "addon" / "film.py")

# The preset's configuration (SPEC §8, Smallpaint_Reference.py): 400 px, 50 passes, the
# smallpaint_gui chain (8 threads, timing noise 4; V1X-EXACT-11).
PRESET_SIZE = 400
PRESET_PASSES = 50
PRESET_CHAIN = "smallpaint_gui"
# The oracle's chain for the same schedule (SPEC §3, §9 T1): omp-dynamic with the row cost k
# and the timing noise 4 of the preset.
ORACLE_CHAIN = "omp-dynamic:8"
ORACLE_DYN_COST = "k"
ORACLE_DYN_NOISE = "4"
PRESET_EXPOSURE = 1.0
# The fast variant: 64 px at 4 passes, the only overrides of the file's settings.
FAST_SIZE = 64
FAST_PASSES = 4
# The ensemble: 18 renders (9 pairs) at seeds 1000-1017. 16 renders (8 pairs) cannot pass the
# power guard of compare_ensembles over the 67 keys r0-r9 and all.*: the smallest attainable p,
# 2/C(16, 8),
# is 1.55e-4, above the first Holm threshold alpha/67 = 1.49e-4. 9 pairs give 2/C(18, 9) = 4.1e-5.
ENSEMBLE_SEEDS = tuple(range(1000, 1018))
ENSEMBLE_PAIRS = len(ENSEMBLE_SEEDS) // 2
# The family-wise level of the decision (ensemble.DEFAULT_ALPHA, SPEC-independent statistics).
ALPHA = 0.01
# The renders at once on the oracle side (one thread each).
WORKERS = 4
# The convergence report's pass counts (the card's Revision).
CONVERGENCE_PASSES = (256, 1024)
# The oracle's ghost policy: every sphere and the light are ghosts (SPEC §5), as the file builds
# them.
GHOST = "all"
# The regions of SPEC §9 that the ensemble decides: r0..r9 and all.*.
REGION_IDS = tuple(range(10))
# The convergence regions of the Revision: interior rows 40-389 and columns 20-389, and rows 0-39.
INTERIOR_ROWS = slice(40, 390)
INTERIOR_COLS = slice(20, 390)
TOP_ROWS = slice(0, 40)
# The oracle's id of a background pixel (src/app/smallpaint_oracle.cpp:395 writes -1).
BACKGROUND_ID = -1


def _blender() -> Path:
    """The Blender executable of ``$BLENDER``, or a skip when it is not there."""
    if not os.environ.get("BLENDER"):
        pytest.skip(
            "BLENDER is unset; `make blender` fetches Blender 5.2.2 and the Makefile exports it"
        )
    blender = Path(os.environ["BLENDER"])
    if not blender.is_file():
        pytest.skip(f"no Blender executable at {blender}; run `make blender`")
    return blender


def _zip() -> Path:
    """The extension zip that ``make extension`` built, or a skip when there is none."""
    if not ZIP_PATH_FILE.is_file():
        pytest.skip(
            f"no {ZIP_PATH_FILE.relative_to(REPO_ROOT)}; "
            "run `make extension` (or `make blender-it`)"
        )
    zip_path = Path(ZIP_PATH_FILE.read_text(encoding="utf-8").strip())
    if not zip_path.is_file():
        pytest.skip(f"{ZIP_PATH_FILE.name} names {zip_path}, which does not exist")
    return zip_path


def _build_dir() -> Path:
    """The CMake build directory with the built ``_painterly``: ``PAINTERLY_BUILD_DIR`` or
    build/dev."""
    build = Path(os.environ.get("PAINTERLY_BUILD_DIR", "build/dev"))
    return build if build.is_absolute() else REPO_ROOT / build


def _run(cmd: list[str], env: dict[str, str], what: str) -> None:
    """Run ``cmd`` and fail with its output when it exits non-zero."""
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True)
    if proc.returncode != 0:
        raise AssertionError(
            f"{what} failed with status {proc.returncode}: {' '.join(cmd)}\n"
            f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
        )


@pytest.fixture(scope="module")
def blender_env(tmp_path_factory) -> dict[str, str]:
    """The environment of every Blender run here, with the extension installed in its own
    profile."""
    blender = _blender()
    zip_path = _zip()
    user_resources = tmp_path_factory.mktemp("blender-user")
    env = dict(os.environ)
    env["BLENDER_USER_RESOURCES"] = str(user_resources)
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
        "extension install-file",
    )
    return env


@pytest.fixture(scope="module")
def exact_blend(blender_env: dict[str, str], tmp_path_factory) -> Path:
    """The file ``tools/make_exact_reference.py`` builds through Blender's interface, built once."""
    blend = tmp_path_factory.mktemp("exact-blend") / "exact_reference.blend"
    _run(
        [
            str(_blender()),
            "-b",
            "--factory-startup",
            "--python-exit-code",
            "1",
            "--python",
            str(BUILDER),
            "--",
            str(_build_dir()),
            str(blend),
        ],
        blender_env,
        "make_exact_reference.py",
    )
    return blend


def _blender_command(blend: Path, out_dir: Path, *mode: str) -> list[str]:
    """The Blender command line of ``run_exact_reference.py`` for ``mode`` into ``out_dir``."""
    return [
        str(_blender()),
        "-b",
        "--factory-startup",
        "--python-exit-code",
        "1",
        "--python",
        str(RUN_SCRIPT),
        "--",
        str(blend),
        str(out_dir),
        *mode,
    ]


def oracle_options(
    *, size: int, passes: int, jitter: float, halton: str | None
) -> dict[str, object]:
    """The oracle's options for the file's configuration.

    The preset sets the chain (smallpaint_gui, the oracle's omp-dynamic:8 with --dyn-cost k and
    --dyn-noise 4), the passes, the seed (0) and the knobs of SPEC §8. The oracle gets the same
    configuration: the reference knobs of ``scenes.ORACLE_EXACT_KNOBS`` without their
    generator, the generator named by ``halton`` (``"exact"`` for T1, ``None`` for the ensemble's
    default), the image-plane jitter the render reports, and one thread, so one sequence is
    rendered.
    """
    knobs = {key: value for key, value in scenes.ORACLE_EXACT_KNOBS.items() if key != "halton"}
    options: dict[str, object] = {
        "size": size,
        "passes": passes,
        "chain": ORACLE_CHAIN,
        "dyn_cost": ORACLE_DYN_COST,
        "dyn_noise": ORACLE_DYN_NOISE,
        "ghost": GHOST,
        "alpha": scenes.oracle_float(0.0),
        "u2": "same",
        "continue_after_emitter": True,
        "seed": 0,
        "jitter": repr(jitter),
        "threads": 1,
        **knobs,
    }
    if halton is not None:
        options["halton"] = halton
    return options


def _image_jitter(meta: dict) -> float:
    """The oracle's ``--jitter`` of a render: twice the float32 socket value (SPEC §7, T3.13)."""
    return 2 * float(np.float32(meta["jitter"]))


def _pixels_of(out_dir: Path) -> tuple[np.ndarray, dict]:
    """The float32 pixels and the metadata of one Blender render directory."""
    pixels = np.load(out_dir / "blender.npy")
    meta = json.loads((out_dir / "blender.json").read_text(encoding="utf-8"))
    return pixels, meta


def _spec_ids(core_ids: np.ndarray, object_ids: dict[str, int]) -> np.ndarray:
    """The core's primary-hit ids mapped to SPEC §9 ids through the object names ``sp_NN_…``.

    A name's two digits after ``sp_`` are its SPEC §9 id (tools/make_exact_reference.py). A core id
    names no SPEC object (-1, background) is kept as -1.
    """
    names = {core: int(name[3:5]) for name, core in object_ids.items()}
    lookup = np.full(max(names, default=0) + 1, BACKGROUND_ID, dtype=np.int64)
    for core, spec in names.items():
        lookup[core] = spec
    core_ids = np.asarray(core_ids, dtype=np.int64)
    mapped = lookup[np.clip(core_ids, 0, None)]
    return np.where(core_ids < 0, BACKGROUND_ID, mapped)


def _check_exact(
    blend: Path,
    blender_env: dict[str, str],
    tmp_path: Path,
    *overrides: str,
    size: int,
    passes: int,
) -> None:
    """Render the file, the core of the file, and the oracle, and compare them bit for bit."""
    render_dir = tmp_path / "render"
    _run(
        _blender_command(blend, render_dir, "render", *overrides),
        blender_env,
        "run_exact_reference.py render",
    )
    rendered, meta = _pixels_of(render_dir / f"seed-{0}")
    assert meta["engine"] == "PAINTERLY"
    assert meta["shape"] == [size, size, film.RGBA_CHANNELS]
    assert meta["dtype"] == "float32"
    assert meta["size"] == size and meta["passes"] == passes
    assert meta["chain"] == PRESET_CHAIN and meta["seed"] == 0
    assert meta["units"] == "smallpaint" and meta["output_mode"] == "scene_linear"
    assert meta["exposure"] == PRESET_EXPOSURE
    assert meta["diffuse_gain"] == pytest.approx(0.1, rel=0, abs=1e-7)
    assert meta["spiral_frame"] == "camera"

    core_dir = tmp_path / "core"
    _run(
        _blender_command(blend, core_dir, "core", *overrides),
        blender_env,
        "run_exact_reference.py core",
    )
    k_core = np.load(core_dir / "k_consumed.npy")
    ids_core = np.load(core_dir / "object_id.npy")
    stats = json.loads((core_dir / "stats.json").read_text(encoding="utf-8"))

    render_oracle = run_oracle(
        tmp_path / "oracle",
        **oracle_options(size=size, passes=passes, jitter=_image_jitter(meta), halton="exact"),
    )

    expected = film.to_blender_rows(film.scene_linear(render_oracle.sum, passes, PRESET_EXPOSURE))
    assert rendered.shape == expected.shape
    assert rendered.dtype == expected.dtype
    assert np.array_equal(rendered, expected), (
        "the Blender render differs from the oracle at "
        f"{np.argwhere(rendered != expected)[:1].tolist()}"
    )
    assert rendered.tobytes() == expected.tobytes()
    assert np.array_equal(k_core, render_oracle.k_consumed), "the K counter differs"
    spec_ids = _spec_ids(ids_core, stats["object_ids"])
    assert np.array_equal(spec_ids, render_oracle.object_id), "the object ids differ"


@pytest.mark.slow
def test_the_fast_exact_reference_is_bit_for_bit_the_oracle(
    exact_blend: Path, blender_env: dict[str, str], tmp_path: Path
) -> None:
    """64 px at 4 passes: the only overrides are the size and the passes (T1, fast variant)."""
    _check_exact(
        exact_blend,
        blender_env,
        tmp_path,
        "--size",
        str(FAST_SIZE),
        "--passes",
        str(FAST_PASSES),
        size=FAST_SIZE,
        passes=FAST_PASSES,
    )


@pytest.mark.slow
def test_the_preset_exact_reference_is_bit_for_bit_the_oracle(
    exact_blend: Path, blender_env: dict[str, str], tmp_path: Path
) -> None:
    """400 px at 50 passes, the preset's own settings with no override (T1, the acceptance size)."""
    _check_exact(exact_blend, blender_env, tmp_path, size=PRESET_SIZE, passes=PRESET_PASSES)


@pytest.mark.slow
def test_the_exact_reference_ensemble_matches_the_oracle_and_the_ppm(
    exact_blend: Path, blender_env: dict[str, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """18 seeds of the file against 18 oracle seeds, measured per pair (T2 ensemble, card step
    4)."""
    monkeypatch.setenv("PAINTERLY_CACHE", str(CACHE_DIR))
    reference8 = read_ppm(REFERENCE_PPM)

    blender_dir = tmp_path / "blender"
    _run(
        _blender_command(
            exact_blend, blender_dir, "render", "--seeds", *[str(s) for s in ENSEMBLE_SEEDS]
        ),
        blender_env,
        "run_exact_reference.py render (ensemble)",
    )
    sums = []
    for seed in ENSEMBLE_SEEDS:
        pixels, meta = _pixels_of(blender_dir / f"seed-{seed}")
        assert meta["chain"] == PRESET_CHAIN and meta["passes"] == PRESET_PASSES
        jitter = _image_jitter(meta)
        # The inverse of film.to_blender_rows(film.scene_linear(sum, passes, 1)).
        sums.append(np.flipud(pixels)[..., :3].astype(np.float64) * film.BYTE_MAX * PRESET_PASSES)
    assert jitter == scenes.oracle_jitter(_scene()), (
        "the Blender jitter differs from the oracle's: the comparison would not be fair"
    )

    jobs = []
    for seed in ENSEMBLE_SEEDS:
        options = oracle_options(size=PRESET_SIZE, passes=PRESET_PASSES, jitter=jitter, halton=None)
        options["seed"] = seed
        jobs.append((tmp_path / f"oracle-{seed}", options))
    oracle_renders = run_many(jobs, workers=WORKERS)
    object_id = oracle_renders[0].object_id
    measure_map = object_id  # the oracle's SPEC §9 id map, as test_reference_blend.py uses it

    blender_runs = [
        metrics.measure(sums[2 * p], sums[2 * p + 1], PRESET_PASSES, reference8, measure_map)
        for p in range(ENSEMBLE_PAIRS)
    ]
    oracle_runs = [
        metrics.measure(
            oracle_renders[2 * p].sum,
            oracle_renders[2 * p + 1].sum,
            PRESET_PASSES,
            reference8,
            measure_map,
        )
        for p in range(ENSEMBLE_PAIRS)
    ]
    keys = sorted(oracle_runs[0])
    assert "all.block_rmse" in keys

    comparison = ensemble.compare_ensembles(blender_runs, oracle_runs, keys, alpha=ALPHA)
    rejected = sorted(key for key in keys if comparison.rejected[key])
    print(f"ensemble: {len(keys)} keys, rejected at alpha={ALPHA}: {rejected or 'none'}")
    print(f"ensemble: smallest attainable p {comparison.min_attainable_p:.4g}")

    # The PPM as a measured render: its 8-bit image as a sum at the passes of the render, so both
    # halves of a pair are the image (smallpaint_display of ref8 * passes / passes gives ref8).
    ppm_sum = reference8.astype(np.float64) * PRESET_PASSES
    ppm_run = metrics.measure(ppm_sum, ppm_sum, PRESET_PASSES, reference8, measure_map)
    asserted = []
    for key in keys:
        values = [run[key] for run in oracle_runs]
        low, high = ensemble.prediction_interval(values, ALPHA)
        inside = low <= ppm_run[key] <= high
        if inside:
            asserted.append(key)
        print(
            f"ppm {key:<24} ppm {ppm_run[key]:>12.6g}  oracle interval "
            f"[{low:.6g}, {high:.6g}]  {'inside' if inside else 'outside'}"
        )
    print(f"ensemble: keys asserted (PPM inside the oracle interval): {asserted or 'none'}")
    failed = [key for key in asserted if comparison.rejected[key]]
    assert not failed, f"the Blender ensemble differs from the oracle on {failed} at alpha={ALPHA}"


def _scene():
    """A bpy-free ``_painterly.Scene`` with the reference set, for the jitter of the oracle."""
    import _painterly

    return _painterly.Scene()


@pytest.mark.slow
def test_the_exact_reference_convergence_on_the_oracle_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Report the oracle's convergence to the PPM at 256 and 1024 passes (the card's Revision).

    The oracle renders the file's settings at seed 0 with the exact generator, so the figures are of
    the same bits, rendered faster than Blender would. Printed, not asserted.
    """
    monkeypatch.setenv("PAINTERLY_CACHE", str(CACHE_DIR))
    reference8 = read_ppm(REFERENCE_PPM)
    jitter = scenes.oracle_jitter(_scene())
    rows = {}
    for passes in CONVERGENCE_PASSES:
        render = run_oracle(
            tmp_path / f"converge-{passes}",
            **oracle_options(size=PRESET_SIZE, passes=passes, jitter=jitter, halton="exact"),
        )
        display = smallpaint_display(render.sum, passes).astype(np.float64)
        diff = display - reference8.astype(np.float64)
        rows[passes] = {
            "interior_mean_abs": float(np.mean(np.abs(diff[INTERIOR_ROWS, INTERIOR_COLS]))),
            "top_mean_abs": float(np.mean(np.abs(diff[TOP_ROWS, :]))),
            "interior_ms": float(np.mean(diff[INTERIOR_ROWS, INTERIOR_COLS] ** 2)),
            "top_ms": float(np.mean(diff[TOP_ROWS, :] ** 2)),
        }
        print(
            f"convergence P={passes}: interior mean |d| {rows[passes]['interior_mean_abs']:.6g}, "
            f"top mean |d| {rows[passes]['top_mean_abs']:.6g}"
        )
    # rms² = a/P + b through the two pass counts: a = (ms_1 − ms_2)/(1/P_1 − 1/P_2), b = ms_2 −
    # a/P_2.
    p1, p2 = CONVERGENCE_PASSES
    for region in ("interior", "top"):
        m1, m2 = rows[p1][f"{region}_ms"], rows[p2][f"{region}_ms"]
        a = (m1 - m2) / (1.0 / p1 - 1.0 / p2)
        b = m2 - a / p2
        print(f"floor fit {region}: rms^2 = {a:.6g}/P + {b:.6g}")
