# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender images for the core's image manager (M6b, B10): the colour-space class and the export.

The colour space of an image decides how the core stores it (``scene/image.h``, enum
``PainterlyImageColorSpace``). Upstream Cycles decides it with OpenColorIO in
``ColorSpaceManager::detect_known_colorspace()`` (``intern/cycles/util/colorspace.cpp:281-383``).
Painterly has no OCIO, so :func:`classify_colorspace` is a Python port of that function, and it
reads the configuration Cycles reads, OCIO's current one (whose ``scene_linear`` role is the file's
working colour space), through Blender's bundled ``PyOpenColorIO``. The class is
a storage decision, not a display transform: it says how the pixels are stored and sampled, and it
never changes a pixel's value.

Units and conventions: colour values are linear or encoded floats in ``[0, 1]`` as Blender holds
them; byte buffers are ``b / 255``; the class names are the lowercase words of
``PainterlyImageColorSpace`` (``scene_linear``, ``scene_linear_srgb``, ``data``, ``converted``).

The measurements behind the port are experiment 013 (X-colour,
``experiments/013-2026-11-03-colour``), which loads this module by file path, so it measures the
code the export uses.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import TYPE_CHECKING, Literal

import bpy
import numpy as np

if TYPE_CHECKING:
    from _painterly import Scene

ImageColorspace = Literal["scene_linear", "scene_linear_srgb", "data", "converted"]
ImageAlphaType = Literal["unassociated", "associated", "channel_packed", "ignore", "auto"]

# The builtin colour-space names of upstream's ColorSpaceManager (util/colorspace.h:15-21), with the
# class each one maps to (util/colorspace.cpp:321-326). Cycles' own 'srgb' is sRGB primaries with
# the sRGB transfer function, which is scene_linear_srgb on Blender's Rec.709 working space.
_BUILTIN_CLASSES: dict[str, ImageColorspace] = {
    "data": "data",
    "scene_linear": "scene_linear",
    "scene_linear_srgb": "scene_linear_srgb",
    "srgb": "scene_linear_srgb",
}

# The 256 byte levels that is_builtin_colorspace() scans (colorspace.cpp:385-448): 8-bit input.
_BYTE_LEVELS = 256
# colorspace.cpp:412-419: the crosstalk bound between channels, in float32.
_CROSSTALK_BOUND = np.float32(1e-5)
# colorspace.cpp:420-438: the abs_diff and ulp_diff of compare_floats (math_base.h:780) for the
# primaries and the channel equality.
_LINEAR_ABS_DIFF = np.float32(1e-6)
_LINEAR_ULP_DIFF = 64
# colorspace.cpp:440-442: the abs_diff of the sRGB transfer test.
_SRGB_ABS_DIFF = np.float32(1e-4)
# color.h:63-69 and util/color.h:319-326: the sRGB linear segment and its scale and exponent.
_SRGB_LINEAR_LIMIT = np.float32(0.04045)
_SRGB_LINEAR_SLOPE = np.float32(1.0) / np.float32(12.92)
_SRGB_OFFSET = np.float32(0.055)
_SRGB_GAMMA_SCALE = np.float32(1.0) / np.float32(1.055)
_SRGB_EXPONENT = np.float32(2.4)
# The byte scale: a byte b is b / 255 in Blender's buffer
# (kernel/device/cpu/image.h:54-58, b * (1 / 255)).
_BYTE_MAX = 255.0
# The core's ImageExtension names (python.cpp, image_extension_from_python) of the Cycles NodeEnum
# names of ImageTextureNode.inc:26-31: periodic is repeat, clamp is extend, black is clip, mirror is
# mirror. Scene.add_image takes the core names; the node table gives the Cycles ones.
_CORE_EXTENSION: dict[str, str] = {
    "periodic": "repeat",
    "clamp": "extend",
    "black": "clip",
    "mirror": "mirror",
}
# The defaults: Scene.add_image's own (python.cpp add_image's nb::arg), in the Cycles names.
_DEFAULT_INTERPOLATION = "linear"
_DEFAULT_EXTENSION = "black"
# Blender's Image.source of a UDIM image (one image with several tiles, each a file or a buffer).
TILED_SOURCE = "TILED"
# The classes of the current sync, by colour-space name; ``None`` outside a sync (no cache). A sync
# starts with :func:`begin_sync` (a :class:`~sync.material.MaterialTable` calls it) and ends with
# :func:`end_sync` (:func:`sync.world.sync_world`, the sync's last step, calls it).
_sync_classes: dict[str, ImageColorspace] | None = None


def ocio_module():
    """Return Blender's bundled ``PyOpenColorIO`` module (ModuleNotFoundError when it is absent)."""
    import PyOpenColorIO

    return PyOpenColorIO


def colour_config():
    """Return the OCIO configuration Cycles reads: ``PyOpenColorIO.GetCurrentConfig()``.

    Cycles takes every colour-space decision from ``OCIO::GetCurrentConfig()``
    (``intern/cycles/util/colorspace.cpp:57, 101, 185, 289``). Blender installs its configuration
    there, with the ``scene_linear`` role set to the file's working colour space
    (``bpy.data.colorspace.working_space``: Linear Rec.709, Linear Rec.2020 or ACEScg). Blender's
    bundled ``PyOpenColorIO`` shares that current configuration: after
    ``bpy.ops.wm.set_working_color_space(working_space="ACEScg")`` its ``scene_linear`` is
    ``ACEScg`` (measured on Blender 5.2.2, V1X-COLOUR card). The file on disk,
    ``datafiles/colormanagement/config.ocio``, always says Linear Rec.709, so reading it classified
    an sRGB byte image as ``scene_linear_srgb`` under ACEScg, where Cycles converts it.

    When OCIO cannot give the configuration (``GetCurrentConfig()`` raises, as when ``$OCIO`` names
    a file it cannot read), the result is :class:`NoConfiguration`, which Cycles' own reading gives:
    no configuration at all (colorspace.cpp:57-62, 289-296), so every colour space is missing.

    Raises:
        RuntimeError: when PyOpenColorIO is not importable, as in painterly's project venv.
    """
    try:
        ocio = ocio_module()
    except ModuleNotFoundError as error:
        raise RuntimeError(
            "sync.image: PyOpenColorIO is not importable; the image colour space needs Blender's "
            "own Python"
        ) from error
    try:
        return ocio.GetCurrentConfig()
    except ocio.Exception:
        return NoConfiguration()


class NoConfiguration:
    """The configuration when OCIO gives none: no colour space, no role, and no processor.

    Cycles catches the OCIO error of ``GetCurrentConfig()`` and continues without a configuration
    (colorspace.cpp:57-62 for the cache, and 289-296 for the colour space, "OCIO config error").
    Here every colour space is missing (:data:`MISSING_COLOURSPACE_CLASS`), and ``hasRole`` is
    false, so the scene keeps the textbook colour rows (colour.py's ``xyz_to_scene_linear_rgb``), as
    a Cycles build without OCIO does (util/colorspace.cpp:739).
    """

    def getColorSpace(self, name: str):  # noqa: N802 (the PyOpenColorIO name)
        return None

    def getColorSpaces(self) -> list:  # noqa: N802 (the PyOpenColorIO name)
        return []

    def getRoleColorSpace(self, role: str) -> str:  # noqa: N802 (the PyOpenColorIO name)
        return ""

    def hasRole(self, role: str) -> bool:  # noqa: N802 (the PyOpenColorIO name)
        return False

    def getProcessor(self, source: str, destination: str):  # noqa: N802 (the PyOpenColorIO name)
        raise ocio_module().Exception(f"no colour configuration: {source!r} to {destination!r}")


def _compare_floats(a: np.float32, b: np.float32, abs_diff: np.float32, ulp_diff: int) -> bool:
    """Port of ``compare_floats()`` (util/math_base.h:780): an absolute or a ULP bound."""
    if np.float32(abs(a - b)) < abs_diff:
        return True
    if (a < 0) != (b < 0):
        return False
    bits_a = int(np.float32(a).view(np.int32))
    bits_b = int(np.float32(b).view(np.int32))
    return abs(bits_a - bits_b) < ulp_diff


def _srgb_to_linear(c: np.float32) -> np.float32:
    """Port of ``color_srgb_to_linear()`` (util/color.h:63-69) in float32."""
    if c < _SRGB_LINEAR_LIMIT:
        return np.float32(0.0) if c < 0 else np.float32(c * _SRGB_LINEAR_SLOPE)
    base = np.float32((c + _SRGB_OFFSET) * _SRGB_GAMMA_SCALE)
    return np.float32(np.power(base, _SRGB_EXPONENT))


def _is_builtin_colorspace(config, name: str) -> tuple[bool, bool]:
    """Port of ``is_builtin_colorspace()`` (colorspace.cpp:385-448).

    Returns ``(is_scene_linear, is_scene_linear_srgb)``: whether the colour space, converted to the
    scene linear role, is the identity, or the sRGB transfer function of it. A colour space with
    no processor to the scene linear role is neither.
    """
    ocio = ocio_module()
    try:
        processor = config.getProcessor(name, "scene_linear").getDefaultCPUProcessor()
    except ocio.Exception:
        return False, False
    is_scene_linear = True
    is_scene_linear_srgb = True
    for level in range(_BYTE_LEVELS):
        v = np.float32(level) / np.float32(_BYTE_LEVELS - 1)
        red = np.array([v, 0.0, 0.0], np.float32)
        green = np.array([0.0, v, 0.0], np.float32)
        blue = np.array([0.0, 0.0, v], np.float32)
        white = np.array([v, v, v], np.float32)
        for rgb in (red, green, blue, white):
            processor.applyRGB(rgb)
        # No channel crosstalk (colorspace.cpp:412-419).
        if (
            abs(red[1]) > _CROSSTALK_BOUND
            or abs(red[2]) > _CROSSTALK_BOUND
            or abs(green[0]) > _CROSSTALK_BOUND
            or abs(green[2]) > _CROSSTALK_BOUND
            or abs(blue[0]) > _CROSSTALK_BOUND
            or abs(blue[1]) > _CROSSTALK_BOUND
        ):
            return False, False
        # The three primaries combine linearly, and the three channels behave identically
        # (colorspace.cpp:420-438).
        if not (
            _compare_floats(red[0], white[0], _LINEAR_ABS_DIFF, _LINEAR_ULP_DIFF)
            and _compare_floats(green[1], white[1], _LINEAR_ABS_DIFF, _LINEAR_ULP_DIFF)
            and _compare_floats(blue[2], white[2], _LINEAR_ABS_DIFF, _LINEAR_ULP_DIFF)
            and _compare_floats(white[0], white[1], _LINEAR_ABS_DIFF, _LINEAR_ULP_DIFF)
            and _compare_floats(white[1], white[2], _LINEAR_ABS_DIFF, _LINEAR_ULP_DIFF)
        ):
            return False, False
        out_v = np.float32((white[0] + white[1] + white[2]) * (np.float32(1.0) / np.float32(3.0)))
        if not _compare_floats(v, out_v, _LINEAR_ABS_DIFF, _LINEAR_ULP_DIFF):
            is_scene_linear = False
        if not _compare_floats(_srgb_to_linear(v), out_v, _SRGB_ABS_DIFF, _LINEAR_ULP_DIFF):
            is_scene_linear_srgb = False
    return is_scene_linear, is_scene_linear_srgb


def begin_sync() -> None:
    """Start a sync: its colour-space classes are cached by name until :func:`end_sync` (ADDON-3).

    A sync that starts while another is open empties the cache, so a sync never answers from the
    classes of an earlier one.
    """
    global _sync_classes
    _sync_classes = {}


def end_sync() -> None:
    """End a sync: drop its colour-space classes, so each later call classifies afresh (ADDON-3)."""
    global _sync_classes
    _sync_classes = None


def classify_colorspace(colorspace: str) -> ImageColorspace:
    """Return the storage class of ``colorspace``, once per name within a sync.

    Between :func:`begin_sync` and :func:`end_sync` each name is classified once, however many
    image nodes and images use it. Outside a sync every call classifies (see :func:`_classify`).
    The OCIO configuration changes only with the file's working colour space, which does not change
    during a sync, so a cached class is the class a fresh call would give.

    Args:
        colorspace: a colour-space name of Blender's configuration, such as ``"sRGB"``.

    Returns:
        The class of :func:`_classify`; ``"scene_linear"`` for a name the configuration lacks.

    Raises:
        RuntimeError: when PyOpenColorIO is not importable.
    """
    if _sync_classes is None:
        return _classify(colorspace)
    if colorspace not in _sync_classes:
        _sync_classes[colorspace] = _classify(colorspace)
    return _sync_classes[colorspace]


# Colour spaces the configuration lacks (V1X-OCIO-FALLBACK). Blender 5.2.2 in colour-management
# fallback mode, measured with BLENDER_SYSTEM_DATAFILES pointing at an unreadable config.ocio (the
# message "Using fallback mode for management"; "[OpenColorIO Info]: Color management disabled"):
#   - GetCurrentConfig() is OCIO's one-space configuration: "raw" (isData), with no scene_linear
#     role and no sRGB, Non-Color or Linear space. Blender's colour-space enum still offers
#     'Linear', 'Non-Color', 'sRGB' and 'scene_linear' (a normal build offers 63 names).
#   - image.pixels of a byte image is byte / 255 in both modes: 64 reads 0.25098 as sRGB, as
#     Non-Color and as Linear. A float image reads its stored values in both modes.
#   - A Cycles render (image texture into an emission, Raw in normal mode and Standard in fallback,
#     written to EXR) reads a byte sRGB image unconverted, as Non-Color and Linear do: the first
#     texel is 0.0363, 0.3277, 0.8152 in all three. The normal-mode sRGB render decodes it to
#     0.0255, 0.0971, 0.6846. A float image renders the same in both modes.
#   - Cycles logs "Colorspace sRGB not found, using scene linear instead" (WARNING) and reads the
#     colour space as scene linear (detect_known_colorspace, colorspace.cpp:364).
# So a colour space the configuration lacks is "scene_linear" here, as Cycles and Blender read it.
# A data space (is_data) never reaches the configuration (:func:`image_class`).
MISSING_COLOURSPACE_CLASS: ImageColorspace = "scene_linear"


def _classify(colorspace: str) -> ImageColorspace:
    """Return the storage class of ``colorspace`` in Blender's current configuration.

    The order is upstream's (``detect_known_colorspace()``, colorspace.cpp:281-383): the builtin
    names, then ``colorspace_is_data()`` (colorspace.cpp:171-206), then ``is_builtin_colorspace()``.
    A colour space in none of the three classes is ``"converted"``. A colour space the configuration
    lacks is :data:`MISSING_COLOURSPACE_CLASS` (see the note above). This scans 256 byte levels on
    each call, so callers go through :func:`classify_colorspace`.

    Args:
        colorspace: a colour-space name of Blender's configuration, such as ``"sRGB"``.

    Raises:
        RuntimeError: when PyOpenColorIO is not importable.
    """
    if colorspace in _BUILTIN_CLASSES:
        return _BUILTIN_CLASSES[colorspace]
    config = colour_config()
    space = config.getColorSpace(colorspace)
    if space is None:
        return MISSING_COLOURSPACE_CLASS
    if space.isData():
        return "data"
    is_scene_linear, is_scene_linear_srgb = _is_builtin_colorspace(config, colorspace)
    if is_scene_linear:
        return "scene_linear"
    if is_scene_linear_srgb:
        return "scene_linear_srgb"
    return "converted"


# Blender's Image.alpha_mode as ImageAlphaType (util/types_image.h:60-68): the cast of
# blender/shader.cpp:106-110. The enum's values are 0 STRAIGHT, 1 PREMUL, 2 CHANNEL_PACKED, 3 NONE.
_ALPHA_TYPE: dict[str, ImageAlphaType] = {
    "STRAIGHT": "unassociated",
    "PREMUL": "associated",
    "CHANNEL_PACKED": "channel_packed",
    "NONE": "ignore",
}


def image_class(image: bpy.types.Image) -> ImageColorspace:
    """The class of ``image``'s colour-space setting, before the float rule of :func:`export_image`.

    A setting with ``is_data`` set (Blender's Non-Color and every other data space) is ``"data"``,
    and the configuration is not consulted: that is what ``is_data`` means, and it lets a data image
    export with no OCIO at all. Any other setting is :func:`classify_colorspace` of its name.
    """
    if image.colorspace_settings.is_data:
        return "data"
    return classify_colorspace(image.colorspace_settings.name)


def unconfigured_colourspace(image: bpy.types.Image) -> tuple[str, bool] | None:
    """The colour space of ``image`` when Blender's configuration lacks it, or ``None``.

    The result is ``(name, fallback)``: ``fallback`` is True when the configuration is Blender's
    fallback configuration (colour management disabled, see the note above
    :data:`MISSING_COLOURSPACE_CLASS`). A data image, a builtin name, and an image whose
    configuration is not available (no PyOpenColorIO, as in the project venv) give ``None``: the
    export reports a missing PyOpenColorIO itself.

    Args:
        image: a Blender image.
    """
    settings = image.colorspace_settings
    if settings.is_data or settings.name in _BUILTIN_CLASSES:
        return None
    try:
        config = colour_config()
    except RuntimeError:
        return None
    if config.getColorSpace(settings.name) is not None:
        return None
    # The fallback configuration's scene_linear role is empty (measured on Blender 5.2.2).
    fallback = not config.getRoleColorSpace("scene_linear")
    return settings.name, fallback


def alpha_type_of(image: bpy.types.Image) -> ImageAlphaType:
    """Return the ``ImageAlphaType`` name of ``image``'s ``alpha_mode`` (B10 rulings, ruling 3).

    Args:
        image: a Blender image; its ``alpha_mode`` is one of the four identifiers of
            :data:`_ALPHA_TYPE`.

    Returns:
        ``"unassociated"`` for STRAIGHT, ``"associated"`` for PREMUL, ``"channel_packed"`` for
        CHANNEL_PACKED and ``"ignore"`` for NONE. Painterly's ``add_image`` takes these names.
    """
    return _ALPHA_TYPE[image.alpha_mode]


# Blender's Image.source of a sequence of files, and of a movie (blender/shader.cpp:296-302).
ANIMATED_SOURCES = ("MOVIE", "SEQUENCE")
SEQUENCE_SOURCE = "SEQUENCE"


def is_image_animated(image: bpy.types.Image, image_user: bpy.types.ImageUser) -> bool:
    """Port of ``is_image_animated()`` (``intern/cycles/blender/shader.cpp:296-302``).

    An image is animated when its source is a movie or a sequence and its image user has
    ``use_auto_refresh`` (``IMA_ANIM_ALWAYS``, "Always refresh image on frame changes").
    """
    return image.source in ANIMATED_SOURCES and bool(image_user.use_auto_refresh)


def frame_file_of(image: bpy.types.Image, image_user: bpy.types.ImageUser) -> str | None:
    """The file Cycles reads for ``image`` at the frame of ``image_user``, or ``None``.

    Cycles gives a file-backed image the path ``image_user_file_path()`` computes for the scene
    frame (``intern/cycles/blender/shader.cpp:966``, ``util.h:306-316``). Blender computes the
    frame of an image user at evaluation (``ImageUser.frame_current``, for an image user with
    ``use_auto_refresh``), so the path is ``Image.filepath_from_user()`` of the evaluated image
    user. A sequence that is packed is read from memory, as is a movie, and their pixels are the
    image's own (``None``).

    Args:
        image: the Blender image of a shader node.
        image_user: the node's ``image_user`` of the evaluated node tree, whose ``frame_current``
            is the frame of the scene's current frame. On an original (unevaluated) node, or with
            no ``use_auto_refresh``, it is 0 (measured on Blender 5.2.2).

    Returns:
        The frame's file path, or ``None`` when the image is not a sequence or is packed.
    """
    if image.source != SEQUENCE_SOURCE or image.packed_file is not None:
        return None
    return image.filepath_from_user(image_user=image_user)


def scene_linear_processor(colorspace: str) -> Callable[[np.ndarray], np.ndarray]:
    """Return a function applying Blender's default CPU processor, ``colorspace`` to scene linear.

    The function takes float32 RGBA of any shape ending in 4 and returns a new float32 array of the
    same shape. OCIO converts RGB; the alpha is passed through.
    """
    processor = colour_config().getProcessor(colorspace, "scene_linear").getDefaultCPUProcessor()

    def apply(rgba: np.ndarray) -> np.ndarray:
        buffer = np.array(rgba, dtype=np.float32, copy=True)
        processor.applyRGBA(buffer)
        return buffer

    return apply


def converted_pixels(
    pixels: np.ndarray, alpha_type: str, apply: Callable[[np.ndarray], np.ndarray]
) -> np.ndarray:
    """The scene-linear floats of a converted image, by the alpha rules of ``image.h:57-75``.

    ``pixels`` is float32 (H, W, 4) as Blender holds it. For ``"associated"`` (premultiplied)
    pixels, upstream converts ``conv(c * (1 / a)) * a`` in float32, and ``conv(c)`` where ``a <= 0``
    or ``a == 1`` (colorspace.cpp:498-503, 524-528). For every other alpha type the straight values
    are converted, ``conv(c)``; an unassociated image's alpha is associated by ``add_image``
    afterwards (image.h:57-75).
    """
    rgba = np.array(pixels, dtype=np.float32, copy=True)
    if alpha_type != "associated":
        return apply(rgba)
    alpha = rgba[..., 3:4]
    scaled = (alpha > 0) & (alpha != 1)
    inverse = np.float32(1) / np.where(scaled, alpha, np.float32(1))
    rgb_in = np.where(scaled, rgba[..., :3] * inverse, rgba[..., :3])
    out = apply(np.concatenate([rgb_in, alpha], axis=-1))
    out_rgb = np.where(scaled, out[..., :3] * alpha, out[..., :3])
    return np.concatenate([out_rgb, out[..., 3:4]], axis=-1).astype(np.float32)


# The largest finite half float: float_to_half_image clamps to it (util/half.h:284-287).
_HALF_MAX = np.float32(65504.0)


def byte_pixels_as_half(pixels: np.ndarray) -> np.ndarray:
    """The byte image's pixels as Cycles hands them to OCIO: each ``b / 255`` rounded to half.

    A byte image in a converted colour space is stored as half floats, and Cycles widens the bytes
    to half *before* the conversion: ``load_half_pixels`` writes
    ``float_to_half_image(b * (1 / 255))`` (``intern/cycles/blender/image.cpp:135-153, 208``; the
    type is chosen at ``util/image_metadata.cpp:139-146``), and ``processor_apply_pixels_rgba``
    reads those halves back as floats (``util/colorspace.cpp:470-500``). ``float_to_half_image``
    clamps to +-65504 and rounds to nearest (``util/half.h:195, 284-287``), as numpy's float16
    cast does. Converting the float32 ``b / 255`` instead moves a texel by one half ulp (V1X-COLOUR
    card, "Measurements").

    Args:
        pixels: float32 RGBA as Blender holds a byte image, ``b * (1 / 255)``.

    Returns:
        A new float32 array of the same shape, each value exactly a half float.
    """
    clamped = np.clip(np.asarray(pixels, dtype=np.float32), -_HALF_MAX, _HALF_MAX)
    return clamped.astype(np.float16).astype(np.float32)


def _pixel_source(image: bpy.types.Image, frame_file_path: str | None) -> bpy.types.Image:
    """The image whose pixels a sequence's frame is read from: the frame's file, or ``image``.

    A frame whose file exists is loaded as a new image (the caller removes it). Otherwise the
    image's own pixels are read, which is the frame Blender holds for it now.
    """
    if frame_file_path is not None and os.path.isfile(frame_file_path):
        return bpy.data.images.load(frame_file_path, check_existing=False)
    return image


def export_image(
    scene_core: Scene,
    image: bpy.types.Image,
    interpolation: str = _DEFAULT_INTERPOLATION,
    extension: str = _DEFAULT_EXTENSION,
    frame_file: str | None = None,
) -> int:
    """Add ``image`` to ``scene_core`` and return its index (``Scene.add_image``'s).

    The pixels are read with ``foreach_get`` in Blender's row order: row 0 is the bottom scanline
    (``v = 0``), so there is no flip. A tiled (UDIM) image exports its first tile: ``Image.pixels``
    and ``Image.size`` read the first tile whichever tile is active (checked on Blender 5.2.2), and
    the sync warns once per image (:func:`~sync.shader.export.tiled_image_messages`). A byte image
    exports ``round(255 * p)`` as uint8, which is the file's byte (experiment 013, H3). A float
    image exports its float32 bits, and its class is ``data`` for a data colour space and
    ``scene_linear`` otherwise, because a float buffer is already converted on the Blender side
    (intern/cycles/blender/image.cpp:72-84). A byte image's class is :func:`classify_colorspace` of
    its colour space (image.cpp:85-91). The alpha type is
    ``image.alpha_mode`` through :data:`_ALPHA_TYPE`. A converted byte image also passes its
    scene-linear pixels as ``converted``, converted from the source pixels rounded to half as
    Cycles rounds them (:func:`byte_pixels_as_half`).

    Args:
        scene_core: the core ``Scene`` the image is added to.
        image: the Blender image, loaded or generated.
        interpolation: the core's ``ImageInterpolation`` name of the sampling node (the node's
            ``interpolation``). The core stores it with the image, so a node reads the image with
            it.
        extension: the Cycles ``NodeEnum`` name of the sampling node's ``extension`` (``periodic``,
            ``clamp``, ``black`` or ``mirror``, see :data:`_CORE_EXTENSION`). The core stores it
            with the image: a node whose extension differs needs its own image entry (N10 rulings;
            the bug this fixes read ``clip`` for ``periodic``).
        frame_file: the file of the frame Cycles reads for the node (:func:`frame_file_of`), when
            the image is a sequence. Its pixels, size and float-ness are read from that file
            (loaded and removed again here), so the core gets the frame of the scene. The colour
            space and the alpha mode are the image's own. A missing file, or ``None``, exports the
            image's current pixels (see :func:`~sync.shader.export.animated_image_messages`).

    Returns:
        The index of the image in the core's image_textures (dense from 0).
    """
    source = _pixel_source(image, frame_file)
    try:
        width, height = source.size
        buffer = np.empty(len(source.pixels), dtype=np.float32)
        source.pixels.foreach_get(buffer)
        is_float = source.is_float
    finally:
        if source is not image:
            bpy.data.images.remove(source)
    pixels = buffer.reshape(height, width, 4)
    setting_class = image_class(image)
    alpha_type = alpha_type_of(image)
    if is_float:
        # intern/cycles/blender/image.cpp:72-84: a float buffer is data for a data colour space and
        # scene_linear otherwise, because "float images are already converted on the Blender side".
        # Only a byte buffer takes its class from the setting (:85-91).
        colorspace = "data" if setting_class == "data" else "scene_linear"
        source = pixels
    else:
        colorspace = setting_class
        source = np.rint(pixels.astype(np.float64) * _BYTE_MAX).astype(np.uint8)
    converted = None
    if colorspace == "converted":
        apply = scene_linear_processor(image.colorspace_settings.name)
        converted = converted_pixels(byte_pixels_as_half(pixels), alpha_type, apply)
    return scene_core.add_image(
        source,
        colorspace=colorspace,
        alpha_type=alpha_type,
        interpolation=interpolation,
        extension=_CORE_EXTENSION[extension],
        converted=converted,
    )
