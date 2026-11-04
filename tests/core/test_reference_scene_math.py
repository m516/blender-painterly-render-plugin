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
import pytest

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

# The tolerance on a unit direction, derived from float32 round-off. u = 2^-24 is the float32 unit
# round-off, and every error below is in units of u. A pixel's unnormalised camera point is
# p = (x, y, −1), with x = a·X + b_x and y = a·Y + b_y, where a = 2/400 = 0.005 and the raster
# coordinates satisfy X, Y ≤ 399.5. The error terms of each component are:
#   shift:  the shift is rounded to float32, and b = −1 + 2·shift moves by 2·|shift| = 0.0025
#           (the same on both axes, since |shift| = 1/800);
#   scale:  the entry a is rounded to float32, so a·X moves by at most
#           a·X_max = 0.005·399.5 = 1.9975;
#   offset: the entries b_x = −1.0025 and b_y = −0.9975 are rounded to float32, at most 1.0025 and
#           0.9975;
#   fovx:   smallpaint's tan(float32(π/4)) = 1 + 0.7334·u (the constant is a float,
#           smallpaint_painterly.cpp:174), which moves the reference point by
#           |e| · 0.7334 ≤ 0.7334 on each axis, where e = (2·row − 400)/400 has |e| ≤ 1.
# The x terms sum to 1.9975 + 1.0025 + 0.0025 + 0.7334 = 3.7359, and the y terms to 3.7309. The z
# component is exactly −1 in both (its entries and raster coordinate are exact), so
# ‖p − p0‖₂ ≤ sqrt(3.7359² + 3.7309²)·u = 5.2797u. Since |p0| ≥ 1, the normalised directions satisfy
# ‖p/|p| − p0/|p0|‖₂ ≤ 2‖p − p0‖₂/|p0| ≤ 10.56u. The world rotation is a signed permutation, which
# keeps the ∞-norm, and ‖·‖∞ ≤ ‖·‖₂. The float64 arithmetic (the matrix product, the normalisation,
# the tan and the reference's arithmetic) is about a dozen roundings of magnitude ≤ 2, each at most
# 2^-52, so it adds at most 2^-48 = 2^-24·u. The bound is 10.56u + 2^-24·u < 11u, and the
# tolerance is DIRECTION_TOLERANCE = 11u, the least integer multiple of u above the closed form.
# Measured with this file's six CHECKED_PIXELS: the worst unflipped error is 7.96e-8 = 1.34u, at
# pixel (200, 200), and it is 1.48u over all 400 × 400 pixels. A flipped sign of either shift moves
# the camera-plane point by 2·(2·0.5/400) = 5e-3. The worst checked pixel is then the middle pair
# (199, 199) and (200, 200), at 5.00e-3 (about 7600 DIRECTION_TOLERANCE). The four corners give
# 1.93e-3 each (about 2900 DIRECTION_TOLERANCE).
FLOAT32_UNIT_ROUNDOFF = 2.0**-24
DIRECTION_TOLERANCE = 11 * FLOAT32_UNIT_ROUNDOFF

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


def test_the_uv_sphere_is_a_closed_manifold_with_outward_faces() -> None:
    """The UV sphere has Euler characteristic 2, every edge in two faces, and outward normals.

    The face normal is the sum of the cross products of consecutive vertices (Newell's method),
    which gives the outward side for a convex face. Every face of the sphere is convex, so its
    normal must have a positive dot product with its centroid. The counts are exact: 2 + 64 · 31
    vertices and 64 · 32 faces, so Euler's formula V − E + F = 2 gives E = 4032 edges.
    """
    segments = make_reference_scene.SPHERE_SEGMENTS
    rings = make_reference_scene.SPHERE_RINGS
    vertices, faces = make_reference_scene.uv_sphere_arrays(segments, rings)
    assert vertices.shape == (2 + segments * (rings - 1), 3)
    assert len(faces) == segments * rings
    edge_count: dict[frozenset[int], int] = {}
    for face in faces:
        for index in range(len(face)):
            edge = frozenset((face[index], face[(index + 1) % len(face)]))
            edge_count[edge] = edge_count.get(edge, 0) + 1
    assert all(count == 2 for count in edge_count.values())
    assert vertices.shape[0] - len(edge_count) + len(faces) == 2
    for face in faces:
        corners = vertices[list(face)]
        normal = np.zeros(3)
        for index in range(len(face)):
            normal += np.cross(corners[index], corners[(index + 1) % len(face)])
        assert float(np.dot(normal, corners.mean(axis=0))) > 0.0, f"face {face} faces inward"


def test_the_uv_sphere_order_depends_on_nothing_but_its_arguments() -> None:
    """Two calls give the same vertex array and the same face list, element for element.

    This is the property the reference scene needs (M5-FIX-T54b): Blender's BMesh gives its faces
    in an order that changes from run to run, while this function's order is fixed by its loops.
    """
    segments = make_reference_scene.SPHERE_SEGMENTS
    rings = make_reference_scene.SPHERE_RINGS
    first_vertices, first_faces = make_reference_scene.uv_sphere_arrays(segments, rings)
    second_vertices, second_faces = make_reference_scene.uv_sphere_arrays(segments, rings)
    assert np.array_equal(first_vertices, second_vertices)
    assert first_faces == second_faces


def test_the_uv_sphere_rejects_too_small_a_tessellation() -> None:
    """A sphere needs at least MIN_SPHERE_SEGMENTS segments and MIN_SPHERE_RINGS rings."""
    too_few_segments = make_reference_scene.MIN_SPHERE_SEGMENTS - 1
    with pytest.raises(ValueError):
        make_reference_scene.uv_sphere_arrays(too_few_segments, make_reference_scene.SPHERE_RINGS)
    too_few_rings = make_reference_scene.MIN_SPHERE_RINGS - 1
    with pytest.raises(ValueError):
        make_reference_scene.uv_sphere_arrays(make_reference_scene.SPHERE_SEGMENTS, too_few_rings)
