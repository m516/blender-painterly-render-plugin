"""The film mappings of the data passes (V1X-PASSES, docs/tasks/V1X/PASSES-render-passes.md).

``film.py`` is pure numpy and is loaded by file path, as ``tests/core/test_film.py`` loads it, so
no ``bpy`` is needed. The expected values are Cycles' own: a depth of 0 reads as 1e10
(``intern/cycles/kernel/film/read.h:116``), and an index pass holds 0 where nothing was hit
(``kernel/film/data_passes.h:59-66`` writes only on a hit). Every comparison is exact.
"""

import importlib.util
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
_FILM_PATH = REPO_ROOT / "src" / "blender" / "addon" / "film.py"
_FILM_SPEC = importlib.util.spec_from_file_location("painterly_film_data_passes", _FILM_PATH)
assert _FILM_SPEC is not None
assert _FILM_SPEC.loader is not None
film = importlib.util.module_from_spec(_FILM_SPEC)
_FILM_SPEC.loader.exec_module(film)

# Cycles' depth of a pixel no camera ray hit (read.h:116), written here from Cycles' source rather
# than read from film.py.
CYCLES_DEPTH_MISS = np.float32(1e10)


def test_depth_pass_keeps_hits_and_maps_a_miss_to_cycles_value():
    depth = np.array([[5.0, 0.0], [0.25, 7.5]], dtype=np.float32)
    got = film.depth_pass(depth)
    assert got.shape == (2, 2, 1)
    assert got.dtype == np.float32
    expected = np.array([[5.0, CYCLES_DEPTH_MISS], [0.25, 7.5]], dtype=np.float32)
    np.testing.assert_array_equal(got[..., 0], expected)


def test_index_pass_maps_core_ids_to_pass_index_and_misses_to_zero():
    ids = np.array([[0, 1, -1], [2, 3, 1]], dtype=np.int32)
    # Core id 2 is a light (no entry); core id 3 has pass_index 0 explicitly.
    pass_indices = {0: 7, 1: 3, 3: 0}
    got = film.index_pass(ids, pass_indices)
    assert got.shape == (2, 3, 1)
    assert got.dtype == np.float32
    np.testing.assert_array_equal(got[..., 0], [[7.0, 3.0, 0.0], [0.0, 0.0, 3.0]])


def test_index_pass_of_an_all_miss_image_with_no_map():
    ids = np.full((2, 2), -1, dtype=np.int32)
    np.testing.assert_array_equal(film.index_pass(ids, {}), np.zeros((2, 2, 1), np.float32))


def test_index_pass_with_map_entries_beyond_the_image_ids():
    ids = np.array([[0]], dtype=np.int32)
    np.testing.assert_array_equal(film.index_pass(ids, {0: 4, 9: 2}), [[[4.0]]])
