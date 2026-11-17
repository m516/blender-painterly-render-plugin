"""The Cycles-named render passes (V1X-PASSES, docs/tasks/V1X/PASSES-render-passes.md).

- The passes Painterly registers for a view layer are exactly Cycles' ``list_render_passes``
  entries (name, channel ids, channel type, order) for the passes Painterly supports.
- A Painterly render saved as a multilayer OpenEXR has a layer per registered pass under Cycles'
  names, and its Object Index is the hit object's ``pass_index``.
- On a plane filling the frame of a perspective camera, Painterly's Depth and Normal equal
  Cycles'. This needs the binding amendment of the card's Section 6 (``Session.data_pass``) and
  skips until it lands.

The EXR is written uncompressed (codec NONE) and read with the small scanline reader below, because
the project environment has no OpenEXR module and ``bpy.data.images.load`` exposes only one pass of
a multilayer file.
"""

from __future__ import annotations

import struct
from pathlib import Path
from types import ModuleType, SimpleNamespace

import bpy
import numpy as np
import pytest

from painterly import passes

# The scene: an 8 x 8 image of the plane z = 0 seen by a camera at (0, 0, CAMERA_Z) looking down
# -Z. The plane's half size is far beyond the frame (the default 50 mm lens on a 36 mm sensor sees
# about 1.8 m to each side at 5 m), so every pixel hits it.
SIZE = 8
CAMERA_Z = 5.0
PLANE_HALF_SIZE = 20.0
OBJECT_PASS_INDEX = 3
MATERIAL_PASS_INDEX = 5

# The data passes the scene enables: every one Painterly knows.
VIEW_LAYER_FLAGS = tuple(p.view_layer_property for p in passes.DATA_PASSES)

# OpenEXR's file layout (openexr.com, "OpenEXR File Layout"): the magic number, the version field's
# flag bits for tiled and multi-part files, and the channel pixel types.
EXR_MAGIC = 20000630
EXR_TILED_FLAG = 0x200
EXR_MULTIPART_FLAG = 0x1000
EXR_PIXEL_TYPES = {0: ("<u4", 4), 1: ("<f2", 2), 2: ("<f4", 4)}


def _read_header(data: bytes, offset: int) -> tuple[dict[str, bytes], int]:
    """One header's attributes (name → value bytes) and the offset after its terminating 0."""
    header: dict[str, bytes] = {}
    while data[offset] != 0:
        name_end = data.index(b"\0", offset)
        type_end = data.index(b"\0", name_end + 1)
        (size,) = struct.unpack_from("<i", data, type_end + 1)
        value_start = type_end + 5
        header[data[offset:name_end].decode()] = data[value_start : value_start + size]
        offset = value_start + size
    return header, offset + 1


def _channel_list(chlist: bytes) -> list[tuple[str, int]]:
    """The (name, pixel type) of each channel of a ``chlist`` attribute, in file order."""
    channels = []
    pos = 0
    while chlist[pos] != 0:
        end = chlist.index(b"\0", pos)
        (pixel_type,) = struct.unpack_from("<i", chlist, end + 1)
        channels.append((chlist[pos:end].decode(), pixel_type))
        # pixel type (4), pLinear and reserved (4), xSampling (4), ySampling (4).
        pos = end + 1 + 16
    return channels


def read_exr_channels(path: Path) -> dict[str, np.ndarray]:
    """Every channel of an uncompressed scanline OpenEXR file, single- or multi-part, as (H, W).

    A multi-part file (Blender 5.2 writes one part per pass) names a channel by its part's
    ``name`` attribute and the channel name, joined by a dot, unless the channel name already holds
    the part name. Rows are in the file's order (increasing y, the image's top row first).
    """
    data = path.read_bytes()
    magic, version = struct.unpack_from("<ii", data, 0)
    assert magic == EXR_MAGIC, f"{path} is not an OpenEXR file"
    assert not version & EXR_TILED_FLAG, "only scanline files"
    multipart = bool(version & EXR_MULTIPART_FLAG)
    offset = 8
    headers = []
    while True:
        header, offset = _read_header(data, offset)
        headers.append(header)
        if not multipart or data[offset] == 0:
            break
    if multipart:
        offset += 1

    parts = []
    for header in headers:
        assert header["compression"] == b"\0", "only uncompressed (codec NONE) files"
        xmin, ymin, xmax, ymax = struct.unpack("<iiii", header["dataWindow"])
        width, height = xmax - xmin + 1, ymax - ymin + 1
        # One scanline per chunk for NONE.
        chunks = struct.unpack("<i", header["chunkCount"])[0] if multipart else height
        table = struct.unpack_from(f"<{chunks}Q", data, offset)
        offset += 8 * chunks
        prefix = header["name"].rstrip(b"\0").decode() if multipart else ""
        parts.append((_channel_list(header["channels"]), width, ymin, height, table, prefix))

    out: dict[str, np.ndarray] = {}
    for channels, width, ymin, height, table, prefix in parts:
        names = [
            name if not prefix or name.startswith(prefix + ".") else f"{prefix}.{name}"
            for name, _ in channels
        ]
        planes = [np.empty((height, width), np.float32) for _ in channels]
        for chunk in table:
            pos = chunk + (4 if multipart else 0)
            y, _size = struct.unpack_from("<ii", data, pos)
            pos += 8
            for plane, (_name, pixel_type) in zip(planes, channels, strict=True):
                dtype, nbytes = EXR_PIXEL_TYPES[pixel_type]
                plane[y - ymin] = np.frombuffer(data, dtype, width, pos)
                pos += width * nbytes
        out.update(zip(names, planes, strict=True))
    return out


@pytest.fixture()
def passes_scene(addon: ModuleType):  # noqa: ARG001 - the fixture registers the add-on
    """A scene of its own: the camera, the plane, every data pass on, multilayer float32 EXR."""
    scene = bpy.data.scenes.new("painterly_passes")
    camera = bpy.data.objects.new("camera", bpy.data.cameras.new("camera"))
    camera.location = (0.0, 0.0, CAMERA_Z)
    scene.collection.objects.link(camera)
    scene.camera = camera

    h = PLANE_HALF_SIZE
    mesh = bpy.data.meshes.new("plane")
    mesh.from_pydata([(-h, -h, 0.0), (h, -h, 0.0), (h, h, 0.0), (-h, h, 0.0)], [], [(0, 1, 2, 3)])
    material = bpy.data.materials.new("plane")
    material.pass_index = MATERIAL_PASS_INDEX
    mesh.materials.append(material)
    plane = bpy.data.objects.new("plane", mesh)
    plane.pass_index = OBJECT_PASS_INDEX
    scene.collection.objects.link(plane)
    scene.world = bpy.data.worlds.new("passes_world")

    render = scene.render
    render.resolution_x = SIZE
    render.resolution_y = SIZE
    render.resolution_percentage = 100
    # Blender 5.2 selects a multilayer file by media type, then the format.
    render.image_settings.media_type = "MULTI_LAYER_IMAGE"
    render.image_settings.file_format = "OPEN_EXR_MULTILAYER"
    render.image_settings.color_depth = "32"
    render.image_settings.exr_codec = "NONE"
    scene.painterly.passes = 1
    scene.cycles.samples = 1
    view_layer = scene.view_layers[0]
    for flag in VIEW_LAYER_FLAGS:
        setattr(view_layer, flag, True)
    try:
        yield scene
    finally:
        bpy.data.scenes.remove(scene)
        bpy.data.objects.remove(plane)
        bpy.data.objects.remove(camera)
        bpy.data.meshes.remove(mesh)
        bpy.data.materials.remove(material)


def render_channels(scene, engine: str, path: Path) -> dict[str, np.ndarray]:
    """Render ``scene`` with ``engine``, save the multilayer EXR to ``path`` and read it back."""
    scene.render.engine = engine
    bpy.ops.render.render(scene=scene.name)
    bpy.data.images["Render Result"].save_render(str(path), scene=scene)
    return read_exr_channels(path)


def test_registered_passes_are_cycles_entries(passes_scene) -> None:
    """Painterly's passes are Cycles' own tuples, in Cycles' order, for the passes it supports."""
    import cycles.engine

    view_layer = passes_scene.view_layers[0]
    ours = list(passes.list_render_passes(view_layer))
    supported_names = {passes.COMBINED_PASS} | {
        p.name for p in passes.DATA_PASSES if passes.supported(p)
    }
    theirs = [
        (name, channels, kind)
        for name, channels, kind in cycles.engine.list_render_passes(passes_scene, view_layer)
        if name in supported_names
    ]
    assert ours == theirs
    # Object Index works with the current binding, so it is always among them.
    assert ("Object Index", "X", "VALUE") in ours
    # The whole table, supported or not, is Cycles' entries in Cycles' order, so a pass that the
    # binding amendment enables later is registered exactly as Cycles registers it.
    names = {p.name for p in passes.DATA_PASSES}
    table = [(p.name, p.channels, p.channel_type) for p in passes.DATA_PASSES]
    cycles_entries = cycles.engine.list_render_passes(passes_scene, view_layer)
    assert [entry for entry in cycles_entries if entry[0] in names] == table


def test_multilayer_exr_has_the_cycles_layers(passes_scene, tmp_path: Path) -> None:
    """Every registered pass is a layer of the EXR, under Cycles' name and channel ids."""
    channels = render_channels(passes_scene, "PAINTERLY", tmp_path / "painterly.exr")
    layer = passes_scene.view_layers[0].name
    for name, channel_ids, _kind in passes.list_render_passes(passes_scene.view_layers[0]):
        for channel in channel_ids:
            assert f"{layer}.{name}.{channel}" in channels, sorted(channels)
    # The plane fills the frame, so every pixel holds its object's pass_index.
    np.testing.assert_array_equal(
        channels[f"{layer}.Object Index.X"], np.full((SIZE, SIZE), OBJECT_PASS_INDEX, np.float32)
    )


# The bound of the Depth comparison. Cycles computes the hit and its camera-space z in float32
# (kernel/camera/camera.h:549-553 on float3): the camera ray's direction is normalised, the
# triangle hit gives t, P = O + t D, and the world-to-camera transform takes a dot product of P with
# a row and adds the translation. Each of these is at most a few float32 roundings of quantities no
# larger than CAMERA_Z + the image-plane extent, i.e. below 2^3. Counting generously, 16 roundings
# of half an ulp each, relative to 2^3, bound the error by 16 * 2^-24 * 2^3 = 2^-17. Painterly's
# depth is float64 rounded once to float32 (half an ulp of 5, 2^-22), inside the same bound.
DEPTH_BOUND = 2.0**-17


@pytest.mark.skipif(
    not passes.native_has_data_passes(), reason="needs the V1X-PASSES binding amendment"
)
def test_depth_and_normal_match_cycles(passes_scene, tmp_path: Path) -> None:
    """On the plane, Painterly's Depth and Normal equal Cycles' (Normal exactly)."""
    layer = passes_scene.view_layers[0].name
    ours = render_channels(passes_scene, "PAINTERLY", tmp_path / "painterly.exr")
    theirs = render_channels(passes_scene, "CYCLES", tmp_path / "cycles.exr")
    depth_ours = ours[f"{layer}.Depth.Z"]
    depth_theirs = theirs[f"{layer}.Depth.Z"]
    np.testing.assert_array_equal(depth_ours, np.full((SIZE, SIZE), CAMERA_Z, np.float32))
    assert np.max(np.abs(depth_ours - depth_theirs)) <= DEPTH_BOUND
    for channel in "XYZ":
        # The plane's normal is (0, 0, 1) exactly in both: an axis-aligned quad's cross product
        # has two exact zeros, and normalising (0, 0, c) gives (0, 0, 1).
        np.testing.assert_array_equal(
            ours[f"{layer}.Normal.{channel}"], theirs[f"{layer}.Normal.{channel}"]
        )


class FakeCoreSession:
    """A ``_painterly.Session`` stand-in with the amended ``data_pass`` (card Section 6)."""

    def __init__(self, values: dict[str, np.ndarray], object_id: np.ndarray) -> None:
        self.values = values
        self._object_id = object_id

    def data_pass(self, name: str) -> np.ndarray:
        return self.values[name]

    def object_id(self) -> np.ndarray:
        return self._object_id


def test_data_pass_pixels_maps_each_pass(addon: ModuleType) -> None:  # noqa: ARG001
    """The render loop's per-pass mapping, on a 1 x 2 image whose second pixel is a miss."""
    from painterly.sync.geometry import SyncStats

    from painterly import session

    core = FakeCoreSession(
        {
            "depth": np.array([[4.0, 0.0]], np.float32),
            "normal": np.array([[[0.0, 0.0, 1.0], [0.0, 0.0, 0.0]]], np.float32),
            "material_index": np.array([[1, -1]], np.int32),
            "emission": np.array([[[2.0, 4.0, 8.0], [0.0, 0.0, 0.0]]], np.float32),
        },
        np.array([[0, -1]], np.int32),
    )
    stats = SyncStats(object_pass_indices={0: 6}, material_pass_indices={1: 9})
    # Blender units at exposure 1 and gain 2: the emission term E * 2 maps back to E (SPEC §8).
    settings = SimpleNamespace(
        units="blender", reference_scene=False, emission_gain=2.0, exposure=1.0
    )
    by_name = {p.name: p for p in passes.DATA_PASSES}

    def pixels(name: str) -> np.ndarray:
        return session.data_pass_pixels(by_name[name], core, settings, stats)

    np.testing.assert_array_equal(pixels("Depth"), [[[4.0], [np.float32(1e10)]]])
    np.testing.assert_array_equal(pixels("Normal"), core.values["normal"])
    np.testing.assert_array_equal(pixels("Object Index"), [[[6.0], [0.0]]])
    np.testing.assert_array_equal(pixels("Material Index"), [[[9.0], [0.0]]])
    np.testing.assert_array_equal(pixels("Emission"), [[[1.0, 2.0, 4.0], [0.0, 0.0, 0.0]]])


def test_the_sync_records_the_pass_indices(passes_scene) -> None:
    """The sync maps the plane's core object id and material index to their ``pass_index``."""
    from painterly.sync.geometry import SyncStats

    from painterly import sync

    # A scene that is not the context's has no depsgraph until it is evaluated; frame_set does it.
    passes_scene.frame_set(passes_scene.frame_current)
    depsgraph = passes_scene.view_layers[0].depsgraph
    stats = SyncStats()
    sync.build_scene(depsgraph, passes_scene.painterly, SIZE, SIZE, stats)
    plane_id = stats.object_ids["plane"]
    assert stats.object_pass_indices == {plane_id: OBJECT_PASS_INDEX}
    assert list(stats.material_pass_indices.values()) == [MATERIAL_PASS_INDEX]
