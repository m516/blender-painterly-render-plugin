"""Fast contract tests for ``smallpaint_oracle`` (T1.3).

They pin determinism, thread invariance, exact Halton equivalence below the 2^23 period, the SPEC
§4 zero-length d at the 2^23 wrap, K accounting, the SPEC §9 scene geometry, the alpha and ghost
knobs, the default values of the gain, epsilon and depth knobs, and the meta.json keys that record
them. Renders are 64 pixels square unless a test says otherwise. Arrays and meta.json values are
compared for exact equality, so no tolerance is used anywhere in this file.
"""

import numpy as np
import pytest
from painterly_analysis import ensemble, smallpaint_display
from painterly_analysis.experiment import ORACLE_VERSION

SIZE = 64
# SPEC §2: the incremental Halton generator is exact for K below 2^23 and drifts from K = 2^23 on.
HALTON_PERIOD = 2**23
THREAD_CHAINS = ("row", "lane:16", "lane:5", "omp-restart:4", "pixel-major-omp:3")
# Lane lengths at or above the width (64). INT_MAX would overflow an unclamped lane count.
LANE_COVERING_ROW = ("lane:64", "lane:128", "lane:2147483647")
# Option sets that exercise the other knobs. Each render is SIZE pixels square with 2 passes unless
# the set says otherwise.
SMOKE_OPTIONS = (
    {"scene": "standalone", "size": 48, "passes": 2},
    {"ghost": "lights"},
    {"u2": "base3"},
    {"u2": "independent"},
    {"continue_after_emitter": False},
    {"chain": "pixel-major"},
)
SMOKE_IDS = (
    "standalone",
    "ghost-lights",
    "u2-base3",
    "u2-independent",
    "no-continue",
    "pixel-major",
)
GHOST_PASSES = 4
# Seeds 0..GHOST_SEEDS-1 render ghost=all and the next GHOST_SEEDS render ghost=none, so the two
# groups are independent.
GHOST_SEEDS = 8
# SPEC §4 zero-length d (T3.19). With --halton exact, the draw at K = 2^23 is vdc(2^23) = 0 (SPEC
# §2), so u1 = u2 = 0 and the spiral sample is s = (1, 0, 0). On the bottom plane, whose normal is
# (-1, 0, 0) (SPEC §9), d = N + s is then 0. In the image chain of ZERO_DRAW_SEED with
# ZERO_DRAW_ALPHA at SIZE pixels, the draw K = 2^23 falls on the bottom plane (pixel row 12, col
# 11, pass 128, depth 9). 128 passes consume 8375930 draws and 129 consume 8441263, so
# ZERO_DRAW_PASSES is the smallest pass count that reaches it. The oracle before T3.19 (commit
# 696dc0c) evaluated d * |d|^-alpha = 0 * inf there and left NaN in all three channels of that
# pixel.
ZERO_DRAW_SEED = 7
ZERO_DRAW_PASSES = 129
ZERO_DRAW_ALPHA = 0.5
# The T3.4 knobs at their defaults, the smallpaint literals: diffuse_gain 0.1
# (smallpaint_painterly.cpp:209-211), emission_gain 2 (:200), ray_epsilon 1e-4 (:39) and max_depth
# 20 (:190). They are the oracle's DEFAULT_* constants (src/app/CHANGES.md item 23).
KNOB_DEFAULTS = {"diffuse_gain": 0.1, "emission_gain": 2, "ray_epsilon": 1e-4, "max_depth": 20}
# Other values of the same knobs, for the meta.json round trip. float32(0.1) and float32(1e-4) as
# doubles are the reference knobs that the core passes to the oracle (T3.16). Printed with %g (6
# significant digits), each would read back as its default, so they also pin write_meta()'s %.17g.
KNOB_VALUES = {
    "diffuse_gain": float(np.float32(0.1)),
    "emission_gain": 2.5,
    "ray_epsilon": float(np.float32(1e-4)),
    "max_depth": 7,
}
# The keys of meta.json version ORACLE_VERSION, in the order write_meta() writes them.
META_KEYS = (
    "oracle_version",
    "scene",
    "width",
    "height",
    "passes",
    "refr",
    "seed",
    "chain",
    "halton",
    "ghost",
    "alpha",
    "u2",
    "continue_after_emitter",
    "jitter",
    "diffuse_gain",
    "emission_gain",
    "ray_epsilon",
    "max_depth",
    "threads",
    "wall_seconds",
    "total_k_consumed",
)


def test_deterministic(oracle, tmp_path) -> None:
    first = tmp_path / "first"
    second = tmp_path / "second"
    oracle.run_oracle(first, size=SIZE, passes=2, seed=7)
    oracle.run_oracle(second, size=SIZE, passes=2, seed=7)
    for name in ("sum.npy", "k_consumed.npy"):
        assert (first / name).read_bytes() == (second / name).read_bytes()


@pytest.mark.parametrize("chain", THREAD_CHAINS)
def test_thread_invariance(oracle, tmp_path, chain: str) -> None:
    one = oracle.run_oracle(tmp_path / "one", size=SIZE, passes=2, chain=chain, threads=1)
    four = oracle.run_oracle(tmp_path / "four", size=SIZE, passes=2, chain=chain, threads=4)
    assert np.array_equal(one.sum, four.sum)
    assert np.array_equal(one.k_consumed, four.k_consumed)


def test_halton_exact_equals_incremental_below_period(oracle, tmp_path) -> None:
    exact = oracle.run_oracle(
        tmp_path / "exact", size=SIZE, passes=2, chain="image", halton="exact"
    )
    incremental = oracle.run_oracle(
        tmp_path / "incremental", size=SIZE, passes=2, chain="image", halton="incremental"
    )
    # Both assertions keep the render below the period, where the two generators are bit-identical.
    assert exact.meta["total_k_consumed"] < HALTON_PERIOD
    assert incremental.meta["total_k_consumed"] < HALTON_PERIOD
    assert np.array_equal(exact.sum, incremental.sum)
    assert np.array_equal(exact.k_consumed, incremental.k_consumed)


def test_zero_length_diffuse_direction_stays_finite(oracle, tmp_path) -> None:
    # SPEC §4: d = 0 stays 0, so the zero draw on the bottom plane adds nothing, and no NaN appears.
    # The image chain is one chain (SPEC §3), so --threads must not change the output.
    options = {
        "size": SIZE,
        "passes": ZERO_DRAW_PASSES,
        "seed": ZERO_DRAW_SEED,
        "chain": "image",
        "halton": "exact",
        "alpha": ZERO_DRAW_ALPHA,
    }
    one = oracle.run_oracle(tmp_path / "one", **options, threads=1)
    four = oracle.run_oracle(tmp_path / "four", **options, threads=4)
    # The render reaches the zero draw K = 2^23 and stops before the next one, K = 2 * 2^23.
    assert HALTON_PERIOD <= one.meta["total_k_consumed"] < 2 * HALTON_PERIOD
    assert np.all(np.isfinite(one.sum))
    assert np.array_equal(one.sum, four.sum)
    assert np.array_equal(one.k_consumed, four.k_consumed)


def test_total_k_matches_k_consumed(oracle, tmp_path) -> None:
    render = oracle.run_oracle(tmp_path / "k", size=SIZE, passes=2, chain="image")
    assert render.meta["total_k_consumed"] == int(render.k_consumed.sum())


def test_object_id_geometry(oracle, tmp_path) -> None:
    # Size 400, SPEC §9 scene, camera with tan((double)float(PI/4)) ≈ 1 (SPEC §7).
    # Pixel (row 200, col 200) has cam = (0, 0, -1). It looks straight down -z and hits the back
    # plane, object 4 (z = -5.5).
    # The light centre (-1.9, 0, -3) lies on the ray through cam = (-1.9/3, 0, -1), since
    # (-1.9, 0, -3) / 3 = (-1.9/3, 0, -1). So cam.x = -1.9/3.
    # From cam.x = (2 row - w)/w with w = 400, row = (1 - 1.9/3) * 200 ≈ 73.3.
    # Row 73 therefore sees the light, object 9.
    render = oracle.run_oracle(tmp_path / "geometry", size=400, passes=1)
    assert render.object_id[200, 200] == 4
    assert render.object_id[73, 200] == 9


@pytest.mark.parametrize("lane", LANE_COVERING_ROW)
def test_lane_covering_row_equals_row(oracle, tmp_path, lane: str) -> None:
    # A lane of length L >= width is one lane per row, which is the row chain (SPEC §3).
    row = oracle.run_oracle(tmp_path / "row", size=SIZE, passes=2, chain="row")
    covering = oracle.run_oracle(tmp_path / "lane", size=SIZE, passes=2, chain=lane)
    assert np.array_equal(row.sum, covering.sum)
    assert np.array_equal(row.k_consumed, covering.k_consumed)


def test_pixel_major_omp_one_equals_pixel_major(oracle, tmp_path) -> None:
    # One virtual thread walks every row in order, which is the non-OpenMP pixel-major chain.
    plain = oracle.run_oracle(tmp_path / "plain", size=SIZE, passes=2, chain="pixel-major")
    one_thread = oracle.run_oracle(
        tmp_path / "one-thread", size=SIZE, passes=2, chain="pixel-major-omp:1"
    )
    assert np.array_equal(plain.sum, one_thread.sum)
    assert np.array_equal(plain.k_consumed, one_thread.k_consumed)


def test_omp_restart_one_equals_image_for_one_pass(oracle, tmp_path) -> None:
    # With one thread and one pass, the restart at each pass start is the image chain's start.
    image_one = oracle.run_oracle(tmp_path / "image-1", size=SIZE, passes=1, chain="image")
    restart_one = oracle.run_oracle(
        tmp_path / "restart-1", size=SIZE, passes=1, chain="omp-restart:1"
    )
    assert np.array_equal(image_one.sum, restart_one.sum)
    # With two passes, the restart resets K to 0 before pass 2, while the image chain does not.
    image_two = oracle.run_oracle(tmp_path / "image-2", size=SIZE, passes=2, chain="image")
    restart_two = oracle.run_oracle(
        tmp_path / "restart-2", size=SIZE, passes=2, chain="omp-restart:1"
    )
    assert not np.array_equal(image_two.sum, restart_two.sum)


@pytest.mark.parametrize("dyn_cost", ["vertices", "k"])
def test_omp_dynamic_one_equals_restart_one(oracle, tmp_path, dyn_cost: str) -> None:
    # With one virtual thread the dynamic schedule hands every row to thread 0 in order, and K
    # continues across the rows of a pass, which is the omp-restart:1 chain for any number of passes.
    restart = oracle.run_oracle(tmp_path / "restart", size=SIZE, passes=2, chain="omp-restart:1")
    dynamic = oracle.run_oracle(
        tmp_path / "dynamic", size=SIZE, passes=2, chain="omp-dynamic:1", dyn_cost=dyn_cost
    )
    assert np.array_equal(restart.sum, dynamic.sum)
    assert np.array_equal(restart.k_consumed, dynamic.k_consumed)


@pytest.mark.parametrize("dyn_cost", ["vertices", "k"])
def test_omp_dynamic_is_thread_invariant(oracle, tmp_path, dyn_cost: str) -> None:
    # The virtual schedule is simulated in row order inside one unit, so --threads cannot change it.
    one = oracle.run_oracle(
        tmp_path / "one", size=SIZE, passes=2, chain="omp-dynamic:3", dyn_cost=dyn_cost, threads=1
    )
    four = oracle.run_oracle(
        tmp_path / "four", size=SIZE, passes=2, chain="omp-dynamic:3", dyn_cost=dyn_cost, threads=4
    )
    assert np.array_equal(one.sum, four.sum)
    assert np.array_equal(one.k_consumed, four.k_consumed)


def test_alpha_default_is_zero_and_hook_is_live(oracle, tmp_path) -> None:
    default = oracle.run_oracle(tmp_path / "default", size=SIZE, passes=2)
    alpha_zero = oracle.run_oracle(tmp_path / "alpha-zero", size=SIZE, passes=2, alpha=0)
    alpha_one = oracle.run_oracle(tmp_path / "alpha-one", size=SIZE, passes=2, alpha=1)
    assert default.meta["alpha"] == 0
    assert np.array_equal(default.sum, alpha_zero.sum)
    assert not np.array_equal(default.sum, alpha_one.sum)


def test_new_knobs_default_identity(oracle, tmp_path) -> None:
    # Passing KNOB_DEFAULTS explicitly must give the same sum.npy bytes as omitting them. The
    # values travel as the decimal text Python prints, which strtod reads back to the same double.
    oracle.run_oracle(tmp_path / "omitted", size=SIZE, passes=2, seed=7)
    oracle.run_oracle(tmp_path / "explicit", size=SIZE, passes=2, seed=7, **KNOB_DEFAULTS)
    omitted = (tmp_path / "omitted" / "sum.npy").read_bytes()
    explicit = (tmp_path / "explicit" / "sum.npy").read_bytes()
    assert omitted == explicit


def test_meta_json_records_the_knobs(oracle, tmp_path) -> None:
    # meta.json version ORACLE_VERSION (src/app/CHANGES.md item 23) records the four T3.4 knobs:
    # the defaults when the flags are omitted, and the given values otherwise. write_meta() prints
    # each double with %.17g, which reads back to the same double, so == is exact.
    omitted = oracle.run_oracle(tmp_path / "omitted", size=SIZE, passes=1, seed=7)
    given = oracle.run_oracle(tmp_path / "given", size=SIZE, passes=1, seed=7, **KNOB_VALUES)
    for render in (omitted, given):
        assert tuple(render.meta) == META_KEYS
        assert render.meta["oracle_version"] == ORACLE_VERSION
    assert {key: omitted.meta[key] for key in KNOB_DEFAULTS} == KNOB_DEFAULTS
    assert {key: given.meta[key] for key in KNOB_VALUES} == KNOB_VALUES


def test_ghost_none_darkens(oracle, tmp_path) -> None:
    jobs = []
    for seed in range(2 * GHOST_SEEDS):
        ghost = "all" if seed < GHOST_SEEDS else "none"
        options = {"size": SIZE, "passes": GHOST_PASSES, "seed": seed, "ghost": ghost}
        jobs.append((tmp_path / f"ghost-{ghost}-{seed}", options))
    renders = oracle.run_many(jobs)
    image_means = [float(np.mean(smallpaint_display(r.sum, r.passes))) for r in renders]
    ghost_all = image_means[:GHOST_SEEDS]
    ghost_none = image_means[GHOST_SEEDS:]
    # Claim: the mean with ghost=all is greater than the mean with ghost=none. separated() uses the
    # ensemble module's default alpha, and no threshold is chosen here.
    assert ensemble.separated(ghost_all, ghost_none, "greater")


@pytest.mark.parametrize("options", SMOKE_OPTIONS, ids=SMOKE_IDS)
def test_smoke_knob_renders_with_consistent_k(oracle, tmp_path, options) -> None:
    # run_oracle raises RuntimeError on a non-zero exit, so a render that succeeds has exit 0.
    render = oracle.run_oracle(tmp_path / "smoke", **{"size": SIZE, "passes": 2, **options})
    assert np.all(np.isfinite(render.sum))
    assert render.meta["total_k_consumed"] == int(render.k_consumed.sum())
