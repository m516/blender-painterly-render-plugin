"""Bit-exact parity between the core's smallpaint_gui chain and the oracle's omp-dynamic chain.

V1X-EXACT-11 (SPEC §3, the chain ``smallpaint_gui``; SPEC §9 T1). The core's chain with
``gui_threads`` T and ``gui_timing_noise`` E must render the same as ``smallpaint_oracle --chain
omp-dynamic:T --dyn-cost k --dyn-noise E`` (src/app/smallpaint_oracle.cpp, ChainKind::omp_dynamic),
bit for bit: Combined, ``k_consumed`` and ``object_id``. The oracle runs with ``--halton exact``
(SPEC §2) and one thread, as in ``test_oracle_parity.py``. No tolerance is used.
"""

import importlib.util
from pathlib import Path

import _painterly
import numpy as np
import pytest
from painterly_analysis import oracle as oracle_module

# pytest runs with --import-mode=importlib, so the scene builder is loaded by path (as in
# test_oracle_parity.py).
_SCENES_PATH = Path(__file__).with_name("scenes.py")
_SCENES_SPEC = importlib.util.spec_from_file_location("scenes", _SCENES_PATH)
assert _SCENES_SPEC is not None
assert _SCENES_SPEC.loader is not None
scenes = importlib.util.module_from_spec(_SCENES_SPEC)
_SCENES_SPEC.loader.exec_module(scenes)

# The number of passes of every test of this file.
PASSES = 4
# The (image side, gui_threads T, gui_timing_noise E) cases. The first five are the card's (T, E)
# pairs at 64 px: one thread, the thread counts 2 and 8 without noise, the preset's 8 with noise 4,
# and an odd thread count with a fractional noise. E is a float32 value of the core's socket, so the
# oracle's text form ("0", "4", "1.5") carries it exactly. The cases of small images with a noise
# are the ones where two threads finish at the same simulated time, so the tie rule of SPEC §3 (the
# lowest thread id) decides the schedule (checked by mutating the rule, V1X-EXACT-11 mutant 1). With
# noise 0 a tie always joins two threads with equal K, so the rule cannot change the output there.
GUI_CASES: tuple[tuple[int, int, float, str], ...] = (
    (64, 1, 0.0, "0"),
    (64, 2, 0.0, "0"),
    (64, 8, 0.0, "0"),
    (64, 8, 4.0, "4"),
    (64, 3, 1.5, "1.5"),
    (12, 3, 0.0, "0"),
    (20, 8, 0.0, "0"),
    (8, 4, 4.0, "4"),
    (12, 2, 4.0, "4"),
    (20, 8, 4.0, "4"),
    (19, 8, 1.5, "1.5"),
)


def _bits(array: np.ndarray) -> bytes:
    """The bytes of the array in its own byte order (equal bytes mean equal bits)."""
    return np.ascontiguousarray(array).tobytes()


def _assert_bit_equal(name: str, core: np.ndarray, oracle: np.ndarray) -> None:
    """The core's buffer and the oracle's are the same shape, values and bit patterns."""
    assert core.shape == oracle.shape, f"{name}: shapes {core.shape} and {oracle.shape} differ"
    assert np.array_equal(core, oracle), f"{name}: the core and the oracle differ"
    assert _bits(core) == _bits(oracle), f"{name}: same values, different bit patterns"


# The pass batches of one render: the core restarts K at every pass whatever the batch (SPEC §3), so
# a batch of one pass and a batch of all the passes give the same output.
BATCHES = (1, PASSES)


@pytest.mark.parametrize("batch", BATCHES, ids=[f"batch{batch}" for batch in BATCHES])
@pytest.mark.parametrize(
    ("size", "threads", "noise", "noise_text"),
    GUI_CASES,
    ids=[f"{size}px-T{threads}-E{text}" for size, threads, _, text in GUI_CASES],
)
def test_the_core_gui_chain_matches_the_oracle_bit_for_bit(
    tmp_path: Path, size: int, threads: int, noise: float, noise_text: str, batch: int
) -> None:
    """The core's smallpaint_gui chain equals the oracle's omp-dynamic chain for (size, T, E),
    rendered in passes of ``batch``."""
    scene = _painterly.Scene()
    scenes.build_smallpaint_scene(scene, size=size, ghost="all")
    scene.set_integrator(
        chain="smallpaint_gui",
        gui_threads=threads,
        gui_timing_noise=noise,
        seed=0,
    )

    session = _painterly.Session(scene, 1)
    session.start(PASSES, batch)
    assert session.wait() is True, "the core's render did not finish"

    options = {
        "size": size,
        "passes": PASSES,
        "chain": f"omp-dynamic:{threads}",
        "dyn_cost": "k",
        "dyn_noise": noise_text,
        "seed": 0,
        "ghost": "all",
        "alpha": scenes.oracle_float(0.0),
        "u2": "same",
        "continue_after_emitter": True,
        "jitter": scenes.oracle_jitter(scene),
        "threads": 1,
        **scenes.ORACLE_EXACT_KNOBS,
    }
    render = oracle_module.run_oracle(tmp_path, **options)

    _assert_bit_equal("combined", session.combined(), render.sum)
    _assert_bit_equal("k_consumed", session.k_consumed(), render.k_consumed)
    _assert_bit_equal("object_id", session.object_id(), render.object_id)
