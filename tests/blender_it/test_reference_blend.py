"""The reference scene authored in Blender, rendered through the extension, against the oracle.

The exact test of the Painterly test render built through Blender's interface (V1X-EXACT-08) is
``test_exact_reference_blend.py``: bit identity at 400 px and 50 passes, and the 18-seed ensemble.
This file is the statistical look test of the earlier checkbox-free ``.blend``, kept as it was.

``make blender-it`` builds the extension zip and the reference ``.blend`` (``make reference-blend``,
``tools/make_reference_scene.py``). The two tests below install the zip in an isolated Blender
profile, then open the ``.blend`` with ``run_reference_blend.py``:

- The look test renders 8 pairs at 400 px, P = 32, with the chain ``row`` (Blender's default, SPEC
  §3), and compares the ensemble with the oracle's ``--ghost lights --chain row`` ensemble of the
  same size. Each Blender render goes through ``metrics.measure`` as a SPEC §7 sum, so the two
  ensembles are measured the same way. The decision is ``compare_ensembles`` at ``alpha = 0.01``
  on ``metrics.realization_free_key_family(metrics.diffuse_key_family(keys))``, the family that
  does not depend on one realization of the texture. Holm runs over the whole family, and the
  assertion is the card's: no key of the plane regions ``r3``-``r7`` is rejected. The regions
  ``r2`` and the ``all.*`` keys are reported with their effect summaries and not asserted, because
  a UV sphere is not an analytic sphere (r2) and the globals include the sphere edges.
- The primary-hit test renders the object ids of the Blender scene at 64 px through the core
  (``sync.build_scene`` with a ``SyncStats``), maps them to SPEC §9 ids by object name, and compares
  them with the oracle's ``object_id``. The interior plane pixels, those whose oracle id is a plane
  and whose 3×3 oracle neighbourhood holds the same id, must agree exactly. The sphere edges
  legitimately differ, and so do background pixels (oracle id −1) and plane-edge pixels, so their
  counts are reported, not asserted. At 64 px the render carries the 400 px half-pixel shift of
  T5.4, which is HALF_PIXEL / IMAGE_SIZE of the image side, so it is 0.08 px here (64 / 800 px),
  not a half pixel. The pixel centres of this check are therefore 0.08 px off the corner grid.

The tests here are slow and skip when their inputs are missing, so ``make test-slow`` and
``make check`` stay green on a machine without them:

- no executable at ``$BLENDER`` (the Makefile exports it; ``make blender`` fetches Blender);
- no ``build/extension/zip_path.txt`` (``make blender-it``'s extension step writes it);
- no ``build/scenes/smallpaint_reference.blend`` (``make reference-blend`` writes it).

Nothing here is a tolerance. The renders are float32 EXR, which round-trips exactly, and the
decision is the statistical one of ``ensemble.py``.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
RUN_SCRIPT = Path(__file__).with_name("run_reference_blend.py")
# `make extension` writes the zip path here (tools/build_extension.py).
ZIP_PATH_FILE = REPO_ROOT / "build" / "extension" / "zip_path.txt"
# `make reference-blend` writes the scene here (tools/make_reference_scene.py).
BLEND_PATH = REPO_ROOT / "build" / "scenes" / "smallpaint_reference.blend"
# The golden reference of SPEC §0, the reference image of the metrics.
REFERENCE_PPM = REPO_ROOT / "tests" / "data" / "reference" / "smallpaint_painterly.ppm"
# The render cache of the oracle: this clone's own git-ignored .cache directory (R7).
CACHE_DIR = REPO_ROOT / ".cache" / "test-renders"

# R12: in a worker clone this project's own analysis package must be the one under test, so it is
# put first on sys.path and any copy already imported is dropped (as test_triangle_path.py does).
_ANALYSIS_DIR = REPO_ROOT / "analysis"
if str(_ANALYSIS_DIR) in sys.path:
    sys.path.remove(str(_ANALYSIS_DIR))
sys.path.insert(0, str(_ANALYSIS_DIR))
for _stale in [name for name in sys.modules if name.split(".")[0] == "painterly_analysis"]:
    del sys.modules[_stale]

import _painterly  # noqa: E402
from painterly_analysis import DIFFUSE_REGION_IDS, ensemble, metrics, report  # noqa: E402
from painterly_analysis.experiment import ensemble_jobs, load, run_jobs  # noqa: E402
from painterly_analysis.io import read_ppm  # noqa: E402
from painterly_analysis.oracle import run_oracle  # noqa: E402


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

# The card's render configuration: 400 px, P = 32 passes, 8 pairs, the chain row (SPEC §3).
SIZE = 400
PASSES = 32
PAIRS = 8
CHAIN = "row"
# The oracle's ghost policy: only the lights are ghosts, as in Blender (SPEC §5).
GHOST = "lights"
# The family-wise level of the decision. Its value is T3.17's (docs/tasks/M3/T3.17-triangle-path.md:
# compare_ensembles alpha=0.01) and the analysis convention ensemble.DEFAULT_ALPHA (0.01,
# analysis/painterly_analysis/ensemble.py:35). It is the statistical level, not the oracle's --alpha
# knob, which is 0 (SPEC §4).
ALPHA = 0.01
# The seed block of the ensemble: a block is 16 seeds (one per half render of the 8 pairs), and the
# base seed is 16 times the block index. Block 79 is the first block after the last one used by the
# triangle-path checks (78, M3-FIX-T3.17a), so no seed is shared with an earlier test.
SEED_BLOCK = 79
SEEDS_PER_BLOCK = 16
BASE_SEED = SEEDS_PER_BLOCK * SEED_BLOCK
# The renders that run at the same time on the oracle side (one thread each).
WORKERS = 4
# The object-id check's image side (the card: 64 px), and the plane and sphere ids of SPEC §9.
OBJECT_ID_SIZE = 64
PLANE_IDS = (3, 4, 5, 6, 7, 8)
SPHERE_IDS = (0, 1, 2, 9)
# The plane regions whose realization-free keys are hard-asserted (the card: r3-r7).
ASSERTED_PLANE_REGIONS = (3, 4, 5, 6, 7)
# The oracle's object id of a background pixel, where the unjittered primary ray hits nothing
# (src/app/smallpaint_oracle.cpp:395 writes -1).
BACKGROUND_ID = -1
_REGION_KEY = re.compile(r"r(\d+)\.")


def _single_id_neighbourhood(object_id: np.ndarray) -> np.ndarray:
    """The pixels whose whole 3×3 window lies inside the image and holds one id (T5.4's criterion).

    A border pixel has no full window, so it is not interior. The result is a boolean array of the
    image's shape.
    """
    height, width = object_id.shape
    uniform = np.ones((height, width), dtype=bool)
    rows = np.arange(height)
    cols = np.arange(width)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            shifted_rows = rows + dy
            shifted_cols = cols + dx
            valid = ((shifted_rows >= 0) & (shifted_rows < height))[:, None] & (
                (shifted_cols >= 0) & (shifted_cols < width)
            )[None, :]
            neighbour = object_id[
                np.ix_(
                    np.clip(shifted_rows, 0, height - 1),
                    np.clip(shifted_cols, 0, width - 1),
                )
            ]
            uniform &= (neighbour == object_id) & valid
    return uniform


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
            f"no {ZIP_PATH_FILE.relative_to(REPO_ROOT)}; run `make blender-it`, which builds the "
            "extension (when no painterly-core wheel can be built, it writes no zip)"
        )
    zip_path = Path(ZIP_PATH_FILE.read_text(encoding="utf-8").strip())
    if not zip_path.is_file():
        pytest.skip(
            f"{ZIP_PATH_FILE.name} names {zip_path}, which does not exist; rerun `make extension`"
        )
    return zip_path


def _blend() -> Path:
    """The reference ``.blend`` of ``make reference-blend``, or a skip when there is none."""
    if not BLEND_PATH.is_file():
        pytest.skip(f"no {BLEND_PATH.relative_to(REPO_ROOT)}; run `make reference-blend`")
    return BLEND_PATH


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
    """The environment of every Blender run here, with the extension installed in its own profile.

    One isolated Blender profile for the module, so the install touches no user directory, and
    ``--factory-startup`` then reads exactly the preferences the install wrote.
    """
    blender = _blender()
    zip_path = _zip()
    _blend()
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


def _blender_command(out_dir: Path, *mode: str) -> list[str]:
    """The Blender command line of ``run_reference_blend.py`` for ``mode`` into ``out_dir``."""
    return [
        str(_blender()),
        "-b",
        "--factory-startup",
        "--python-exit-code",
        "1",
        "--python",
        str(RUN_SCRIPT),
        "--",
        str(_blend()),
        str(out_dir),
        *mode,
    ]


def reference_jitter() -> float:
    """The oracle's ``--jitter`` for the reference scene: ``2 · float32(socket jitter)`` (SPEC §7).

    The core's default jitter socket is 1/1400 of the fitted side, and the oracle's image-plane
    jitter is twice that. The value is the same one ``tests/core/scenes.py`` derives.
    """
    return scenes.oracle_jitter(_painterly.Scene())


def _print_table(
    effects: dict[str, dict[str, float | None]],
    comparison: ensemble.Comparison,
    keys: list[str],
) -> None:
    """The table of the comparison: both ensembles' means, the effect and the p-value per key."""
    print(
        f"{'key':<22}{'mean blender':>14}{'sd blender':>12}{'mean oracle':>13}{'sd oracle':>11}"
        f"{'rel diff':>12}{'cohen d':>11}{'p':>12}  rejected"
    )
    for key in keys:
        effect = effects[key]
        rel_diff = effect["rel_diff"]
        cohen_d = effect["cohen_d"]
        print(
            f"{key:<22}"
            f"{effect['mean_a']:>14.6g}{effect['sd_a']:>12.4g}"
            f"{effect['mean_b']:>13.6g}{effect['sd_b']:>11.4g}"
            f"{('n/a' if rel_diff is None else format(rel_diff, '.4g')):>12}"
            f"{('n/a' if cohen_d is None else format(cohen_d, '.4g')):>11}"
            f"{comparison.pvalues[key]:>12.4g}  {comparison.rejected[key]}"
        )


def _region_of(key: str) -> int | None:
    """The SPEC §9 region id of a ``r{id}.*`` key, or None for an ``all.*`` key."""
    match = _REGION_KEY.match(key)
    return None if match is None else int(match.group(1))


@pytest.mark.slow
def test_the_reference_blend_renders_the_look_of_the_oracle(
    blender_env: dict[str, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Blender render's ensemble against the oracle's, on the realization-free family.

    The decision is the card's: ``compare_ensembles`` at ``alpha = 0.01`` on
    ``metrics.realization_free_key_family(metrics.diffuse_key_family(keys))``. The plane regions
    ``r3``-``r7`` must reject nothing. The table is printed for every key, and the report names the
    plane key with the largest ``|Cohen's d|`` (the largest plane effect, asserted or not).
    """
    monkeypatch.setenv("PAINTERLY_CACHE", str(CACHE_DIR))
    reference8 = read_ppm(REFERENCE_PPM)
    seeds = [BASE_SEED + index for index in range(2 * PAIRS)]

    # The Blender renders: 16 seeds, one process, each a SPEC §7 sum from the float32 pixels.
    blender_dir = tmp_path / "blender"
    _run(
        _blender_command(
            blender_dir,
            "render",
            "--chain",
            CHAIN,
            "--passes",
            str(PASSES),
            "--seeds",
            *[str(seed) for seed in seeds],
        ),
        blender_env,
        "run_reference_blend.py render",
    )
    sums = []
    for seed in seeds:
        seed_dir = blender_dir / f"seed-{seed}"
        pixels = np.load(seed_dir / "blender.npy")
        meta = json.loads((seed_dir / "blender.json").read_text(encoding="utf-8"))
        assert meta["engine"] == "PAINTERLY"
        assert meta["shape"] == [SIZE, SIZE, film.RGBA_CHANNELS]
        assert meta["dtype"] == "float32"
        assert meta["chain"] == CHAIN and meta["passes"] == PASSES
        assert meta["output_mode"] == "scene_linear" and meta["exposure"] == 1.0
        # The inverse of film.to_blender_rows(film.scene_linear(sum, passes, 1)): the rows are
        # flipped back to the core's top-down order, and 255 · passes restores the radiance sum.
        sums.append(np.flipud(pixels)[..., :3].astype(np.float64) * film.BYTE_MAX * PASSES)
    blender_jitter = meta["jitter"]
    assert 2 * float(np.float32(blender_jitter)) == reference_jitter(), (
        "the Blender render's jitter differs from the oracle's: the comparison would not be fair"
    )

    # The oracle's ensemble: the same seeds, chain, passes and pairs, with the exact generator
    # (SPEC §2) and the reference knobs. The masks are the oracle's object-id map.
    jobs = ensemble_jobs(
        "reference_blend_oracle",
        PAIRS,
        base_seed=BASE_SEED,
        size=SIZE,
        passes=PASSES,
        chain=CHAIN,
        ghost=GHOST,
        alpha=0.0,
        u2="same",
        continue_after_emitter=True,
        jitter=reference_jitter(),
        **scenes.ORACLE_EXACT_KNOBS,
    )
    run_jobs(jobs, workers=WORKERS)
    oracle_object_id = load(jobs[0]).object_id
    measure_map = report.diffuse_only(oracle_object_id, DIFFUSE_REGION_IDS)
    oracle_runs = report.ensemble_metrics(
        jobs, reference8, regions=DIFFUSE_REGION_IDS, object_id=oracle_object_id
    )

    blender_runs = [
        metrics.measure(sums[2 * pair], sums[2 * pair + 1], PASSES, reference8, measure_map)
        for pair in range(PAIRS)
    ]

    keys = metrics.realization_free_key_family(metrics.diffuse_key_family(oracle_runs[0]))
    for region in ASSERTED_PLANE_REGIONS:
        for suffix in (".mean.R", ".mean.G", ".mean.B", ".structure_std"):
            assert f"r{region}{suffix}" in keys, f"r{region}{suffix} is not in the family"
    comparison = ensemble.compare_ensembles(blender_runs, oracle_runs, keys, alpha=ALPHA)
    effects = ensemble.effect_summary(blender_runs, oracle_runs, keys)
    _print_table(effects, comparison, keys)

    reported = sorted({key for key in keys if comparison.rejected[key]})
    print(f"rejected keys at alpha={ALPHA}: {reported or 'none'}")
    print(f"smallest attainable p: {comparison.min_attainable_p:.4g}")
    # The largest plane effect: the plane key of the family with the largest |Cohen's d| (a key
    # with no Cohen's d is left out), named with its effect and its decision.
    plane_d = {
        key: effects[key]["cohen_d"]
        for key in keys
        if _region_of(key) in ASSERTED_PLANE_REGIONS and effects[key]["cohen_d"] is not None
    }
    if plane_d:
        largest = max(plane_d, key=lambda key: abs(plane_d[key]))
        print(
            f"largest plane effect: {largest} (cohen d {plane_d[largest]:.4g}, "
            f"rejected {comparison.rejected[largest]})"
        )

    asserted = [key for key in keys if _region_of(key) in ASSERTED_PLANE_REGIONS]
    rejected_planes = [key for key in asserted if comparison.rejected[key]]
    assert not rejected_planes, (
        f"the plane keys {rejected_planes} differ between the Blender render and the oracle "
        f"at alpha={ALPHA}"
    )


@pytest.mark.slow
def test_the_reference_blend_primary_hits_match_the_oracle_on_the_interior_planes(
    blender_env: dict[str, str], tmp_path: Path
) -> None:
    """The Blender scene's object ids equal the oracle's exactly on the interior plane pixels.

    The ids of the core are mapped to SPEC §9 ids through the object names, which the generator
    gives as ``sp_NN_…``. The interior pixels are those whose oracle id is a plane and whose 3×3
    oracle neighbourhood holds the same id. The sphere-edge pixels legitimately differ (a UV sphere
    is not an analytic sphere), so their count is reported.
    """
    blender_dir = tmp_path / "object-id"
    _run(
        _blender_command(blender_dir, "object-id"),
        blender_env,
        "run_reference_blend.py object-id",
    )
    blender_core_ids = np.load(blender_dir / "object_id.npy")
    stats = json.loads((blender_dir / "stats.json").read_text(encoding="utf-8"))
    object_ids: dict[str, int] = stats["object_ids"]

    # The name of each object gives its SPEC §9 id: the first two digits after "sp_".
    spec_of_core: dict[int, int] = {}
    for name, core_id in object_ids.items():
        match = re.match(r"sp_(\d{2})_", name)
        assert match is not None, f"object {name!r} is not a SPEC §9 object"
        spec_of_core[core_id] = int(match.group(1))
    assert len(spec_of_core) == len(object_ids) == 10, "the scene must hold the ten SPEC §9 objects"

    lookup = np.full(max(spec_of_core) + 1, -1, dtype=np.int64)
    for core_id, spec_id in spec_of_core.items():
        lookup[core_id] = spec_id
    blender_spec_ids = np.where(blender_core_ids < 0, -1, lookup[np.maximum(blender_core_ids, 0)])

    oracle_run = run_oracle(
        tmp_path / "oracle-object-id",
        size=OBJECT_ID_SIZE,
        passes=1,
        chain=CHAIN,
        ghost=GHOST,
        seed=BASE_SEED,
        alpha=0.0,
        u2="same",
        continue_after_emitter=True,
        jitter=reference_jitter(),
        threads=1,
        **scenes.ORACLE_EXACT_KNOBS,
    )
    oracle_ids = oracle_run.object_id
    assert blender_spec_ids.shape == oracle_ids.shape

    interior_planes = _single_id_neighbourhood(oracle_ids) & np.isin(oracle_ids, PLANE_IDS)
    differing = blender_spec_ids != oracle_ids
    assert np.array_equal(blender_spec_ids[interior_planes], oracle_ids[interior_planes]), (
        f"{int(np.count_nonzero(differing & interior_planes))} interior plane pixels of "
        f"{int(np.count_nonzero(interior_planes))} carry a different object id"
    )

    sphere_edge_differing = int(np.count_nonzero(differing & np.isin(oracle_ids, SPHERE_IDS)))
    plane_edge = differing & np.isin(oracle_ids, PLANE_IDS) & ~interior_planes
    plane_edge_differing = int(np.count_nonzero(plane_edge))
    background_differing = int(np.count_nonzero(differing & (oracle_ids == BACKGROUND_ID)))
    print(
        f"primary hits at {OBJECT_ID_SIZE} px: "
        f"{int(np.count_nonzero(interior_planes))} interior plane "
        f"pixels compared, 0 mismatches; differing sphere-edge pixels: {sphere_edge_differing}; "
        f"differing plane-edge pixels: {plane_edge_differing}; "
        f"differing background pixels: {background_differing}"
    )


# The generator of the reference scene, run twice by the determinism test below.
GENERATOR_PATH = REPO_ROOT / "tools" / "make_reference_scene.py"
# SPEC §9's meshes: three UV spheres and six planes (the light is a point light, not a mesh).
EXPECTED_MESHES = 9
# Run inside Blender on a saved .blend: every mesh's vertex coordinates, the vertex index of each
# loop, each polygon's loop range and its smooth flag, saved to one .npz keyed by object name.
DUMP_MESHES_SCRIPT = """
import sys

import bpy
import numpy as np

args = sys.argv[sys.argv.index("--") + 1 :]
bpy.ops.wm.open_mainfile(filepath=args[0])
arrays = {}
for obj in bpy.data.objects:
    if obj.type != "MESH":
        continue
    mesh = obj.data
    coordinates = np.empty(3 * len(mesh.vertices), dtype=np.float32)
    mesh.vertices.foreach_get("co", coordinates)
    loop_vertices = np.empty(len(mesh.loops), dtype=np.int32)
    mesh.loops.foreach_get("vertex_index", loop_vertices)
    loop_starts = np.empty(len(mesh.polygons), dtype=np.int32)
    mesh.polygons.foreach_get("loop_start", loop_starts)
    loop_totals = np.empty(len(mesh.polygons), dtype=np.int32)
    mesh.polygons.foreach_get("loop_total", loop_totals)
    smooth = np.empty(len(mesh.polygons), dtype=np.int32)
    mesh.polygons.foreach_get("use_smooth", smooth)
    arrays[obj.name + "__vertices"] = coordinates
    arrays[obj.name + "__loop_vertices"] = loop_vertices
    arrays[obj.name + "__loop_starts"] = loop_starts
    arrays[obj.name + "__loop_totals"] = loop_totals
    arrays[obj.name + "__smooth"] = smooth
np.savez(args[1], **arrays)
"""


def _build_dir() -> Path:
    """The CMake build directory of PAINTERLY_BUILD_DIR, or a skip without its _painterly module."""
    build = Path(os.environ.get("PAINTERLY_BUILD_DIR", "build/dev"))
    if not build.is_absolute():
        build = REPO_ROOT / build
    if not list((build / "src" / "blender").glob("_painterly*.so")):
        pytest.skip(f"no _painterly*.so under {build}; run `make build`")
    return build


@pytest.mark.slow
def test_the_reference_scene_generator_writes_identical_meshes(tmp_path: Path) -> None:
    """Two runs of the generator save the same vertex and polygon arrays, element for element.

    Each run is a separate Blender process, as ``make reference-blend`` runs it, so the second run
    allocates its meshes at other addresses. Every mesh of each saved file is dumped (its vertex
    coordinates, its loops' vertex indices, its polygons' loop ranges and smooth flags), and the two
    dumps must agree exactly: ``np.array_equal`` on the same dtype, with no tolerance.
    """
    blender = _blender()
    build_dir = _build_dir()
    dump_script = tmp_path / "dump_meshes.py"
    dump_script.write_text(DUMP_MESHES_SCRIPT, encoding="utf-8")
    env = dict(os.environ)
    dumps: list[dict[str, np.ndarray]] = []
    for run in (1, 2):
        blend = tmp_path / f"reference-run{run}.blend"
        _run(
            [
                str(blender),
                "-b",
                "--factory-startup",
                "--python-exit-code",
                "1",
                "--python",
                str(GENERATOR_PATH),
                "--",
                str(build_dir),
                str(blend),
            ],
            env,
            f"the generator, run {run}",
        )
        npz = tmp_path / f"meshes-run{run}.npz"
        _run(
            [
                str(blender),
                "-b",
                "--factory-startup",
                "--python-exit-code",
                "1",
                "--python",
                str(dump_script),
                "--",
                str(blend),
                str(npz),
            ],
            env,
            f"the mesh dump of run {run}",
        )
        with np.load(npz) as data:
            dumps.append({key: data[key] for key in data.files})

    meshes = {key.split("__")[0] for key in dumps[0]}
    assert len(meshes) == EXPECTED_MESHES, f"the scene holds {len(meshes)} meshes, not 9"
    assert dumps[0].keys() == dumps[1].keys(), "the two runs save different arrays"
    for key in sorted(dumps[0]):
        first, second = dumps[0][key], dumps[1][key]
        assert first.dtype == second.dtype, f"{key}: dtype differs between the runs"
        assert np.array_equal(first, second), f"{key} differs between the two runs"
