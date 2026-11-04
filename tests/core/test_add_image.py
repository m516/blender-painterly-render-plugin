# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""``Scene.add_image`` on the built module (M6b B10, ``src/blender/_painterly.pyi``).

Six tests of the binding: the dense indices (pyi:7), the two array dtypes and a one-row image, the
rejected dtype and shapes, the converted class's pixels, and the unknown names. The arrays are numpy
arrays of the pyi's shapes, and every expected outcome is the exception or the index that the
contract states.
"""

import numpy as np
import pytest
from _painterly import Scene


def byte_pixels(height: int, width: int, value: int = 128) -> np.ndarray:
    """A (H, W, 4) uint8 image of one value."""
    return np.full((height, width, 4), value, dtype=np.uint8)


def float_pixels(height: int, width: int, value: float = 0.5) -> np.ndarray:
    """A (H, W, 4) float32 image of one value."""
    return np.full((height, width, 4), value, dtype=np.float32)


def test_add_image_returns_dense_indices():
    scene = Scene()
    assert scene.add_image(byte_pixels(2, 2)) == 0
    assert scene.add_image(float_pixels(2, 2)) == 1


def test_add_image_accepts_a_byte_and_a_float_array():
    scene = Scene()
    assert scene.add_image(byte_pixels(2, 2)) == 0
    assert scene.add_image(float_pixels(1, 1)) == 1
    # A (H, W, 4) array with one row is an ordinary image, not a special case.
    assert scene.add_image(byte_pixels(1, 2)) == 2


def test_add_image_rejects_a_wrong_dtype():
    scene = Scene()
    with pytest.raises(TypeError) as error:
        scene.add_image(np.zeros((2, 2, 4), dtype=np.float64))
    message = str(error.value)
    assert "pixels" in message
    assert "uint8" in message
    assert "float32" in message


def test_add_image_rejects_a_wrong_shape():
    scene = Scene()
    wrong_channels = np.zeros((2, 2, 3), dtype=np.uint8)
    flat = np.zeros((4, 4), dtype=np.uint8)
    non_contiguous = np.zeros((2, 2, 8), dtype=np.uint8)[:, :, ::2]
    for pixels in (wrong_channels, flat, non_contiguous):
        with pytest.raises(TypeError) as error:
            scene.add_image(pixels)
        assert "(H, W, 4)" in str(error.value)


def test_add_image_requires_converted_pixels_for_the_converted_class():
    scene = Scene()
    # colorspace "converted" without converted: a ValueError that names the two.
    with pytest.raises(ValueError) as missing:
        scene.add_image(byte_pixels(2, 2), colorspace="converted")
    assert "converted" in str(missing.value)
    # converted given for a class that does not take it: the same ValueError.
    with pytest.raises(ValueError) as unexpected:
        scene.add_image(byte_pixels(2, 2), colorspace="data", converted=float_pixels(2, 2))
    assert "converted" in str(unexpected.value)
    # converted of the wrong dtype: a TypeError.
    with pytest.raises(TypeError):
        scene.add_image(
            byte_pixels(2, 2),
            colorspace="converted",
            converted=np.zeros((2, 2, 4), dtype=np.float64),
        )


def test_add_image_rejects_unknown_enum_names():
    scene = Scene()
    for keyword, name in (
        ("colorspace", "not_a_space"),
        ("alpha_type", "not_an_alpha"),
        ("interpolation", "not_an_interpolation"),
        ("extension", "not_an_extension"),
    ):
        with pytest.raises(ValueError) as error:
            scene.add_image(byte_pixels(2, 2), **{keyword: name})
        assert name in str(error.value)


def test_an_image_parameter_takes_the_index_of_add_image():
    """The reserved `image` parameter of an image node is a Scene.add_image index (M6b N10)."""
    scene = Scene()
    index = scene.add_image(float_pixels(2, 2))
    assert scene.add_shader([("image_texture", {"image": index}, {})], []) == 0


def test_an_image_index_add_image_did_not_give_is_a_value_error():
    scene = Scene()
    scene.add_image(float_pixels(2, 2))
    with pytest.raises(ValueError):
        scene.add_shader([("image_texture", {"image": 1}, {})], [])
    with pytest.raises(ValueError):
        scene.add_shader([("image_texture", {"image": -1}, {})], [])


def test_the_image_parameter_is_unknown_on_a_node_that_is_not_an_image():
    """`image` on an Emission is an unknown parameter (ValueError), as it was before N10."""
    scene = Scene()
    scene.add_image(float_pixels(2, 2))
    with pytest.raises(ValueError):
        scene.add_shader([("emission", {"image": 0}, {})], [])


def test_clear_forgets_the_image_indices():
    scene = Scene()
    scene.add_image(float_pixels(2, 2))
    scene.clear()
    with pytest.raises(ValueError):
        scene.add_shader([("image_texture", {"image": 0}, {})], [])
