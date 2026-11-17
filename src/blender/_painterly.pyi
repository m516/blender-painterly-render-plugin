# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
#
# CONTRACT: Opus-owned. The public Python API of the native module `_painterly`
# (the counterpart of Cycles' `_cycles`). src/blender/python.cpp must implement exactly this.
# Arrays are numpy; shapes and dtypes are part of the contract. All positions/directions are
# world space unless noted. Indices returned by add_* are dense, starting at 0.
"""Native core of the Painterly render engine (mirrors Cycles' _cycles)."""

from typing import Literal, TypedDict

import numpy as np
import numpy.typing as npt

class VersionInfo(TypedDict):
    version: str
    compiler: str
    build_type: str
    stable_abi: bool

def version_info() -> VersionInfo: ...
def selftest() -> dict: ...

class SocketInfo(TypedDict):
    name: str  # socket identifier, e.g. "lane_length"
    type: Literal["boolean", "int", "uint", "float", "enum", "vector"]
    # bool | int | float | str (enum identifier) | tuple[float, float, float] (vector)
    default: object
    enum_items: list[str]  # empty unless type == "enum"; identifiers in C++ enum value order
    min: float | None
    max: float | None
    soft_min: float | None
    soft_max: float | None
    ui_name: str
    description: str
    group: Literal["Sampling", "Brush", "Path", "Lights", "Film"]

def integrator_sockets() -> list[SocketInfo]:
    """Reflection of PainterlyIntegrator (SPEC §8). Blender properties are generated from this."""

LobeKind = Literal["diffuse", "mirror", "glass", "transparent"]
# (kind, weight, ior); ior is ignored unless kind is "glass"
Lobe = tuple[LobeKind, tuple[float, float, float], float]

ImageColorspace = Literal["scene_linear", "scene_linear_srgb", "data", "converted"]
# (types_image.h:60-68, lowercased: the alpha type of ImageParams, not Blender's alpha_mode
# spelling.)
ImageAlphaType = Literal["unassociated", "associated", "channel_packed", "ignore", "auto"]
ImageInterpolation = Literal["linear", "closest", "cubic", "smart"]  # types_image.h:23-29
ImageExtension = Literal["repeat", "extend", "clip", "mirror"]  # types_image.h:79-91

class Scene:
    def __init__(self) -> None: ...
    def clear(self) -> None: ...

    # --- materials: lobe mixtures (SPEC §6), and SVM node graphs. ---
    def add_material(
        self,
        lobes: list[Lobe],  # at least one lobe
        emission: tuple[float, float, float] = (0.0, 0.0, 0.0),
    ) -> int: ...
    # One node is (Cycles type name, parameters by member name, linkable input defaults by UI
    # name). One link is (from node, output UI name, to node, input UI name); to-node -1 is the
    # graph's output. Unknown type, parameter, socket or enum names raise ValueError naming them;
    # a wrong value type raises TypeError. Returns the shader index.
    # A parameter's value is a bool, an int, a float, a 3-sequence of reals (COLOR, VECTOR, POINT),
    # three or four rows of four reals (TRANSFORM), a str, or, for the two array parameter types of
    # Cycles' node definitions, a sequence of those scalar values: a sequence of floats for
    # FLOAT_ARRAY and a sequence of 3-sequences for COLOR_ARRAY (RGBRampNode.inc:5-6,
    # RGBCurvesNode.inc:5). A table parameter is passed by member name, like every other parameter.
    # An image node's (`image_texture`, `environment_texture`) reserved parameter `image` is a
    # `Scene.add_image` index: the node samples that image.
    def add_shader(
        self,
        nodes: list[tuple[str, dict[str, object], dict[str, object]]],
        links: list[tuple[int, str, int, str]],
    ) -> int: ...
    # A material whose lobes and emission come from `shader` (BRIEF.md:35). Returns the material
    # index.
    def add_node_material(self, shader: int) -> int: ...

    # --- analytic primitives, kept in call order (SPEC §5, §9) ---
    def add_sphere(
        self,
        center: tuple[float, float, float],
        radius: float,
        material: int,
        intersection: Literal["ghost", "exact"] = "ghost",
        object_id: int = -1,
        # (axis, cos_half_angle, blend); axis: unit vector (normalized by the caller)
        spot: tuple[tuple[float, float, float], float, float] | None = None,
    ) -> int: ...
    def add_plane(
        self,
        normal: tuple[float, float, float],
        d: float,
        material: int,
        object_id: int = -1,
    ) -> int: ...

    # --- triangle meshes and instances ---
    # corner_uvs is one UV pair per triangle corner and generated one position per vertex, both in
    # object space (M6b B3). A mesh without them has no UV and no Generated attribute.
    def add_mesh(
        self,
        vertices: npt.NDArray[np.float32],  # (V, 3) object space
        triangles: npt.NDArray[np.uint32],  # (T, 3) vertex indices
        tri_material: npt.NDArray[np.int32],  # (T,) scene material indices
        corner_normals: npt.NDArray[np.float32] | None = None,  # (T, 3, 3) object space
        corner_uvs: npt.NDArray[np.float32] | None = None,  # (T, 3, 2) the active render UV map
        generated: npt.NDArray[np.float32] | None = None,  # (V, 3) Blender's texture space
    ) -> int: ...
    # --- images for shader graphs (BRIEF.md:259-262) ---
    # `pixels` is (H, W, 4): uint8 for a byte image, float32 for a float image, row 0 at v = 0,
    # which is Blender's `Image.pixels` order (image.h:95-98). `colorspace` is the class of the
    # image's colour space (image.h:46-77); "converted" needs `converted`, the (H, W, 4) float32
    # pixels converted to scene linear by the caller (image.h:57-75). `alpha_type` is ImageParams'
    # (image.h:33-40). Returns the image's index into the kernel array image_textures, dense from
    # 0. Raises TypeError for a wrong dtype or shape, ValueError for an unknown name or for
    # `converted` missing or given where it does not belong.
    def add_image(
        self,
        pixels: npt.NDArray[np.uint8] | npt.NDArray[np.float32],
        colorspace: ImageColorspace = "scene_linear",
        alpha_type: ImageAlphaType = "auto",
        interpolation: ImageInterpolation = "linear",
        extension: ImageExtension = "clip",
        converted: npt.NDArray[np.float32] | None = None,
    ) -> int: ...
    def add_object(
        self,
        mesh: int,
        object_to_world: npt.NDArray[np.float32],  # (3, 4) or (4, 4) row-major
        object_id: int = -1,
    ) -> int: ...

    # --- camera, world, integrator ---
    # Cameras take no jitter: the integrator socket `jitter` (a fraction of the fitted image side,
    # SPEC §7) is the only jitter knob, converted per camera type in the core.
    def set_camera_smallpaint(self, width: int, height: int) -> None: ...
    def set_camera_perspective(
        self,
        width: int,
        height: int,
        raster_to_camera: npt.NDArray[np.float64],  # (4, 4) row-major
        camera_to_world: npt.NDArray[np.float64],  # (3, 4) or (4, 4) row-major
        # the fitted image side (Blender sensor_fit, resolved by the add-on)
        fit: Literal["horizontal", "vertical"],
    ) -> None: ...
    def set_camera_orthographic(
        self,
        width: int,
        height: int,
        raster_to_camera: npt.NDArray[np.float64],
        camera_to_world: npt.NDArray[np.float64],
        fit: Literal["horizontal", "vertical"],
    ) -> None: ...
    def set_background(self, radiance: tuple[float, float, float]) -> None: ...
    # The world's node material: `shader` is a `Scene.add_shader` index whose graph is evaluated on
    # a miss instead of the constant radiance (BRIEF.md:182-190). -1 restores `set_background`.
    def set_background_shader(self, shader: int) -> None: ...
    def set_spiral_object(
        self,
        # (3, 3) row-major rotation, used when spiral_frame == "object" (SPEC §1)
        rotation: npt.NDArray[np.float64],
    ) -> None: ...
    def add_sun(
        self,
        # toward the sun, world space (normalized by the core)
        direction: tuple[float, float, float],
        angle: float,  # angular diameter, radians (Blender sun `angle`)
        radiance: tuple[float, float, float],
    ) -> int: ...
    def set_integrator(self, **knobs: object) -> None:
        """Set PainterlyIntegrator sockets by name; unknown names or bad values raise ValueError."""
    def get_integrator(self) -> dict[str, object]: ...

# The first-hit data passes (V1X-PASSES, SPEC §0): taken, like object_id, from the unjittered
# primary hit.
DataPass = Literal["depth", "position", "normal", "diffuse_color", "emission", "material_index"]

class Session:
    """One render of a Scene snapshot. The snapshot is taken in start()."""

    def __init__(self, scene: Scene, threads: int = 0) -> None:
        """threads=0 means hardware concurrency."""
    def start(self, passes: int, batch: int = 1, data_passes: list[DataPass] = []) -> None:
        """Begin rendering asynchronously. `data_passes` names the first-hit data passes to compute;
        an unknown name raises ValueError.

        Output is bit-identical for any threads/batch (SPEC §3); data passes never change
        combined().
        """
    def wait(self, timeout: float | None = None) -> bool:
        """Block (GIL released) until done/cancelled/error or timeout; True if finished."""
    def cancel(self) -> None: ...
    def progress(self) -> dict:
        """{'state': 'idle'|'rendering'|'done'|'cancelled'|'error', 'passes_done': int,
        'passes_total': int, 'elapsed': float, 'error': str}"""
    def combined(self) -> npt.NDArray[np.float64]:
        """(H, W, 3) per-pixel radiance SUMS over completed passes; row 0 = top (SPEC §0)."""
    def k_consumed(self) -> npt.NDArray[np.uint64]:
        """(H, W) diffuse draws consumed per pixel over completed passes."""
    def object_id(self) -> npt.NDArray[np.int32]:
        """(H, W) object_id of the unjittered primary hit, -1 on miss."""
    def data_pass(self, name: DataPass) -> npt.NDArray[np.float32] | npt.NDArray[np.int32]:
        """The data pass `name` of the unjittered primary hit, row 0 = top (SPEC §0): (H, W) float32
        for "depth" (0 on a miss); (H, W, 3) float32 for "position", "normal", "diffuse_color" and
        "emission" (the emission term E·emission_gain), each 0 on a miss; (H, W) int32 core material
        index for "material_index" (-1 on a miss). Raises ValueError for an unknown name or one not
        requested in start()."""
