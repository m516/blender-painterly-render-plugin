# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
#
# CONTRACT: Opus-owned. The public Python API of the native module `_painterly`
# (the counterpart of Cycles' `_cycles`). src/blender/python.cpp must implement exactly this.
# Arrays are numpy; shapes and dtypes are part of the contract. All positions/directions are
# world space unless noted. Indices returned by add_* are dense, starting at 0.
"""Native core of the Painterly render engine (mirrors Cycles' _cycles)."""

from collections.abc import Sequence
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

# Named mesh attributes (V1X binding revision 1, R10; Cycles' blender/mesh.cpp:90-318). The domain
# is the attribute's element: "vertex" (V, k), "face" (T, k), "corner" (T, 3, k), where T indexes
# the triangles of add_mesh and k is the number of components (1 to 4).
AttributeDomain = Literal["vertex", "face", "corner"]
# What the attribute is also known as. "uv": the active render UV map (ATTR_STD_UV), corner, k = 2.
# "vertex_color": the default colour attribute (ATTR_STD_VERTEX_COLOR), corner, k = 4.
# "uv_tangent" and "uv_tangent_sign": the tangent of the active render UV map, corner, k = 3 and
# k = 1 (ATTR_STD_UV_TANGENT, ATTR_STD_UV_TANGENT_SIGN, and their undisplaced twins, which are
# equal because Painterly has no true displacement).
# "pointiness" (ATTR_STD_POINTINESS, vertex, k = 1, float32: the Geometry node's Pointiness) and
# "random_per_island" (ATTR_STD_RANDOM_PER_ISLAND, face, k = 1, float32: the Geometry node's Random
# Per Island). Cycles' blender/mesh.cpp computes both host-side (attr_create_pointiness and
# attr_create_random_per_island).
AttributeStd = Literal[
    "",
    "uv",
    "vertex_color",
    "uv_tangent",
    "uv_tangent_sign",
    "pointiness",
    "random_per_island",
]
# (name, domain, std, data). data is float32, or uint8 (T, 3, 4) for a byte colour on "corner"
# (ATTR_ELEMENT_CORNER_BYTE: the kernel converts sRGB to linear, as Cycles' does).
MeshAttribute = tuple[
    str, AttributeDomain, AttributeStd, npt.NDArray[np.float32] | npt.NDArray[np.uint8]
]

class Scene:
    def __init__(self) -> None: ...
    def clear(self) -> None: ...
    # The scene's current time, for Scene Time (SPEC node batch 32). `frame` is the subframe-aware
    # frame; `seconds` is frame / (fps / fps_base). Cycles writes both into kernel_data.scene_time
    # (blender/sync.cpp:598-604, scene/scene_attributes.cpp:28-29, kernel/types.h:1362-1365).
    # Non-finite values are a ValueError. clear() resets both to 0.0. The values take effect at
    # the next device update.
    def set_time(self, seconds: float, frame: float) -> None: ...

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
    # three or four rows of four reals (TRANSFORM), a str, or, for the three array parameter types
    # of Cycles' node definitions, a sequence of those scalar values: a sequence of floats for
    # FLOAT_ARRAY and a sequence of 3-sequences for COLOR_ARRAY and VECTOR_ARRAY
    # (RGBRampNode.inc:5-6, RGBCurvesNode.inc:5, VectorCurvesNode.inc:5). A table parameter is
    # passed by member name, like every other parameter.
    # An image node's (`image_texture`, `environment_texture`) reserved parameter `image` is a
    # `Scene.add_image` index: the node samples that image. `pass_index` is the Material Index
    # output of Object Info (KernelShader.pass_id; Cycles' Shader::pass_id, scene/shader.cpp:79,
    # default 0). It is stored as a signed int, as Blender's Material.pass_index is.
    # An `ies_light` node (`ShaderNodeTexIES`) takes its reserved parameter `ies_slot`, a
    # `Scene.add_ies` index: the node reads that table (Cycles' IESLightNode::get_slot,
    # scene/shader_nodes.cpp:1446-1458; the add-on resolves the slot before the graph is added).
    # Cycles' own members `ies` and `filename` are not parameters here. Without `ies_slot` the node
    # reads the invalid table, so its Fac is 100 times Strength (kernel/util/ies.h:65-66). An
    # out-of-range index raises ValueError, a non-int TypeError.
    def add_shader(
        self,
        nodes: list[tuple[str, dict[str, object], dict[str, object]]],
        links: list[tuple[int, str, int, str]],
        pass_index: int = 0,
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
        # Named attributes. A name is unique per mesh, and so is each non-empty std. A std "uv"
        # entry and `corner_uvs` are alternatives (giving both is a ValueError), and a std fixes
        # its domain, component count and dtype (a mismatch is a ValueError). Shapes and dtypes are
        # validated as `corner_uvs` is: TypeError for a wrong dtype or rank, ValueError otherwise.
        attributes: Sequence[MeshAttribute] | None = None,
        # Per-triangle smooth flag (Cycles' Mesh::smooth, blender/mesh.cpp:719-752): a (T,) bool or
        # uint8 array, nonzero = smooth. Needs `corner_normals` (a ValueError without them). A
        # smooth triangle shades with its corner normals as Cycles packs them; a flat one with its
        # geometric normal (kernel/geom/primitive.h:69-75), whatever its corner normals say. None
        # (the default) infers the flag per triangle: a triangle whose three corner normals are
        # bitwise equal is flat, any other is smooth.
        tri_smooth: npt.NDArray[np.bool_] | npt.NDArray[np.uint8] | None = None,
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
    # --- IES light profiles (V1X-NODES batch 29; Cycles' LightManager::add_ies,
    # scene/light.cpp:1551-1589) ---
    # `text` is the raw bytes of an IES file (LM-63 text). Cycles reads the file as bytes
    # (path_read_text) and hashes them, so the bytes are passed as they are. The core parses the
    # text with the vendored IESFile (util/ies.cpp:20-28) and keeps the table in the device
    # scene's ies_lights. Returns the slot, dense from 0 for each distinct text: equal bytes give
    # the same slot (Cycles keys slots by a hash of the content, light.cpp:1556-1563), so two
    # nodes that read one file share one table. An empty or unparsable text still takes a slot,
    # and that slot is invalid (ies_is_valid is False). TypeError for a text that is not bytes.
    # clear() removes every slot.
    def add_ies(self, text: bytes) -> int: ...
    # True when the slot's table parsed (the table of an empty or unparsable text is the
    # invalid one). ValueError for an index that add_ies did not return.
    def ies_is_valid(self, slot: int) -> bool: ...
    # The defaults of color, alpha, pass_index and random_id are Cycles' socket defaults
    # (scene/object.cpp:82-85). They are what Object Info reads (Color, Alpha, Object Index,
    # Random). `random_id` is Cycles' unsigned Random ID (a negative one raises ValueError);
    # `pass_index` is signed, as Blender's Object.pass_index is.
    def add_object(
        self,
        mesh: int,
        object_to_world: npt.NDArray[np.float32],  # (3, 4) or (4, 4) row-major
        object_id: int = -1,
        color: tuple[float, float, float] = (0.0, 0.0, 0.0),
        alpha: float = 0.0,
        pass_index: int = 0,
        random_id: int = 0,
    ) -> int: ...
    # Incremental edits for the viewport. Both take an index that add_object returned; an unknown
    # or removed index raises ValueError. set_object_transform replaces the object's
    # object_to_world (the shapes of add_object). remove_object stops the object being intersected.
    # Neither changes any other index: a removed index is not reused, so add_object keeps
    # returning one more than the largest index so far.
    def set_object_transform(
        self,
        object: int,
        object_to_world: npt.NDArray[np.float32],  # (3, 4) or (4, 4) row-major
    ) -> None: ...
    def remove_object(self, object: int) -> None: ...
    # --- colour management (V1X-COLOUR, R6) ---
    # The scene-linear working space's rows, which Cycles derives from OCIO at start-up
    # (scene/shader.cpp:995-1023; util/colorspace.cpp:737-793): xyz_to_rgb[i] is Cycles'
    # xyz_to_r, xyz_to_g, xyz_to_b (i = 0, 1, 2) and rec709_to_rgb[i] its rec709_to_r,
    # rec709_to_g, rec709_to_b. Both are (3, 3) float32, row-major. The core derives rgb_to_y,
    # white_xyz and the thin-film table from them exactly as Cycles' init_xyz_transforms does.
    # Without a call, and after clear(), the rows are Linear Rec.709's: the oracle and the C++
    # tests rely on that.
    def set_colour_rows(
        self,
        xyz_to_rgb: npt.NDArray[np.float32],  # (3, 3)
        rec709_to_rgb: npt.NDArray[np.float32],  # (3, 3)
    ) -> None: ...

    # --- camera, world, integrator ---
    # Cameras take no jitter: the integrator socket `jitter` (a fraction of the fitted image side,
    # SPEC §7) is the only jitter knob, converted per camera type in the core. The perspective and
    # orthographic cameras also take the clip (clip_start, clip_end) of SPEC §7 (R8), in scene
    # units. The default (0.0, 1e30) clips nothing, so a call without it renders as before; the
    # add-on passes Blender's Camera.clip_start and clip_end. ValueError unless
    # 0 <= clip_start < clip_end.
    # set_camera_smallpaint: without camera_to_world the rays stay in smallpaint space (the built-in
    # reference scene, bit-identical to before). With a (3, 4) or (4, 4) row-major camera-to-world
    # matrix (Blender camera: -Z forward, +Y up) the rays follow the camera object (SPEC §7):
    # d = R(camera_to_world) . M_s->cam . d_s from the matrix translation. ValueError unless square.
    def set_camera_smallpaint(
        self,
        width: int,
        height: int,
        camera_to_world: npt.NDArray[np.float64] | None = None,
    ) -> None: ...
    def set_camera_perspective(
        self,
        width: int,
        height: int,
        raster_to_camera: npt.NDArray[np.float64],  # (4, 4) row-major
        camera_to_world: npt.NDArray[np.float64],  # (3, 4) or (4, 4) row-major
        # the fitted image side (Blender sensor_fit, resolved by the add-on)
        fit: Literal["horizontal", "vertical"],
        clip: tuple[float, float] = (0.0, 1.0e30),
    ) -> None: ...
    def set_camera_orthographic(
        self,
        width: int,
        height: int,
        raster_to_camera: npt.NDArray[np.float64],
        camera_to_world: npt.NDArray[np.float64],
        fit: Literal["horizontal", "vertical"],
        clip: tuple[float, float] = (0.0, 1.0e30),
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
