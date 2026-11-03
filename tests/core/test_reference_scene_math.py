"""The Blender camera of the reference scene is the inverse of SPEC §1's smallpaint frame (T5.4).

``tools/make_reference_scene.py`` authors SPEC §9 in Blender. Its camera rotation must map camera
coordinates to smallpaint coordinates, so that ``spiral_frame = camera`` gives F = I. The lens shift
must put Blender's pixel centres on smallpaint's pixel corners. The test runs without ``bpy``: the
generator is loaded by file path, and only its ``bpy``-free functions are used.
"""

import importlib.util
import math
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
GENERATOR_PATH = REPO_ROOT / "tools" / "make_reference_scene.py"

_SPEC = importlib.util.spec_from_file_location("make_reference_scene", GENERATOR_PATH)
assert _SPEC is not None
assert _SPEC.loader is not None
make_reference_scene = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(make_reference_scene)

# SPEC §1: M_s→cam has the columns (0,−1,0), (1,0,0), (0,0,1), that is the camera coordinates of
# x̂_s = −Y_cam, ŷ_s = +X_cam and ẑ_s = +Z_cam. Written column by column, so the test does not
# depend on the generator's own matrix.
COLUMNS = np.array([[0.0, -1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]])
SMALLPAINT_TO_CAMERA = COLUMNS.T.copy()

# The Blender camera of the generator: 18 mm lens, 36 mm sensor, a square 400 px image.
LENS_MM = make_reference_scene.CAMERA_LENS_MM
SENSOR_MM = make_reference_scene.SENSOR_WIDTH_MM
SIZE = make_reference_scene.IMAGE_SIZE

# smallpaint's fovx = PI/4 is a float (smallpaint_painterly.cpp:174), and tan is taken in double.
SMALLPAINT_TAN = math.tan(float(np.float32(math.pi / 4)))

# The tolerance on a unit direction, derived from float32 round-off. Blender stores the shift and
# its projection matrix as float32, with unit roundoff u = 2^-24. A pixel's camera x (or y) is
# a·X + b, with a = 2/400 and X ≤ 400, so |a·X| ≤ 2, and b = −1 + 2·shift ≈ −1. Each entry's
# rounding therefore gives at most (2 + 1)·u = 3u of absolute error. The rest of Blender's
# computation adds a few more roundings of the same size, and the normalisation (norm ≥ 1) does not
# amplify them. The tolerance is 16u = 2^-20, which covers those roundings with a margin.
# smallpaint's tan(float(π/4)) differs from 1 by about 4.4e-8, inside the same bound. A flipped
# sign moves the camera-plane point by 2·(2·0.5/400) = 5e-3, which leaves a unit direction about
# 2e-3 away (measured 1.93e-3 for the worst pixel), roughly 2000 times the tolerance.
FLOAT32_UNIT_ROUNDOFF = 2.0**-24
DIRECTION_TOLERANCE = 16 * FLOAT32_UNIT_ROUNDOFF

# Pixels checked: the four corners, and the two pixels at the middle of the image (400 px has no
# pixel centred on the image centre, so the two central pixels straddle it).
CHECKED_PIXELS = [
    (0, 0),
    (0, SIZE - 1),
    (SIZE - 1, 0),
    (SIZE - 1, SIZE - 1),
    (199, 199),
    (200, 200),
]


def blender_raster_to_camera(shift_x: float, shift_y: float) -> np.ndarray:
    """The 3×3 matrix Q with ``Q @ (X, Y, 1) = (x, y, −1)``, the camera point at the image plane.

    This is the frustum of Blender's perspective camera with its shift, as ``calc_matrix_camera``
    builds it: the view plane runs from ``−SENSOR/2 + shift·SENSOR`` to ``SENSOR/2 + shift·SENSOR``
    in millimetres at focal distance ``LENS``. Blender's raster Y goes up from the bottom row. The
    shift is rounded to float32 first, and so are the entries of Q, as in Blender's float32 matrix.
    """
    shift_x32 = float(np.float32(shift_x))
    shift_y32 = float(np.float32(shift_y))
    scale = SENSOR_MM / (SIZE * LENS_MM)
    entries = np.array(
        [
            [scale, 0.0, (-SENSOR_MM / 2 + shift_x32 * SENSOR_MM) / LENS_MM],
            [0.0, scale, (-SENSOR_MM / 2 + shift_y32 * SENSOR_MM) / LENS_MM],
            [0.0, 0.0, -1.0],
        ]
    )
    return entries.astype(np.float32).astype(np.float64)


def blender_pixel_centre_direction(row: int, col: int, shift: tuple[float, float]) -> np.ndarray:
    """The unit camera-space direction of Blender's ray through the centre of pixel (row, col).

    ``row`` counts from the top, as smallpaint does and as the output is flipped (T5.4). The
    centre of the top-down pixel is at raster (col + 1/2, SIZE − row − 1/2), because Blender's
    raster Y goes up.
    """
    q = blender_raster_to_camera(*shift)
    raster = np.array([col + 0.5, SIZE - row - 0.5, 1.0])
    point = q @ raster
    return point / np.linalg.norm(point)


def smallpaint_direction(row: int, col: int) -> np.ndarray:
    """The unit world direction of smallpaint's camera at the integer raster point (row, col).

    This is smallpaint's camcr(x = row, y = col) of smallpaint_painterly.cpp:171-179, with the image
    plane at z = −1 and fovy = fovx for a square image. It evaluates at the pixel corner.
    """
    x = ((2 * row - SIZE) / SIZE) * SMALLPAINT_TAN
    y = ((2 * col - SIZE) / SIZE) * SMALLPAINT_TAN
    point = np.array([x, y, -1.0])
    return point / np.linalg.norm(point)


def test_the_camera_rotation_is_the_transpose_of_the_smallpaint_to_camera_matrix() -> None:
    """``reference_camera_rotation()`` equals M_s→camᵀ exactly, since every entry is 0 or ±1."""
    rotation = make_reference_scene.reference_camera_rotation()
    assert rotation.shape == (3, 3)
    assert rotation.dtype == np.float64
    assert np.array_equal(rotation, SMALLPAINT_TO_CAMERA.T)


def test_the_camera_rotation_undoes_the_smallpaint_to_camera_matrix() -> None:
    """``R_cam→world · M_s→cam`` is the identity, exactly, so F = I (``spiral_frame = camera``)."""
    rotation = make_reference_scene.reference_camera_rotation()
    assert np.array_equal(rotation @ SMALLPAINT_TO_CAMERA, np.eye(3))


def test_the_lens_shift_puts_pixel_centres_on_smallpaint_corners() -> None:
    """Blender's pixel-centre ray, rotated to smallpaint's frame, is smallpaint's corner ray.

    The check runs over the corners and the middle pixels. Each Blender direction is mapped by
    ``reference_camera_rotation()`` into smallpaint's world frame, and compared with smallpaint's
    direction at the integer (row, col). The shift's sign and magnitude both decide the match, so
    a flipped sign fails it (see DIRECTION_TOLERANCE for the bound).
    """
    rotation = make_reference_scene.reference_camera_rotation()
    shift = make_reference_scene.reference_camera_shift()
    worst = 0.0
    for row, col in CHECKED_PIXELS:
        world = rotation @ blender_pixel_centre_direction(row, col, shift)
        error = float(np.max(np.abs(world - smallpaint_direction(row, col))))
        worst = max(worst, error)
        assert error < DIRECTION_TOLERANCE, f"pixel ({row}, {col}): direction error {error:.3e}"
    assert worst < DIRECTION_TOLERANCE
