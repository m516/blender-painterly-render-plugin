# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The golden scenes of V1X-COLOUR: an Image Texture per OCIO colour space and working space.

Each scene is N10's image scene (``golden_batch_10_scenes._image_texture_scene``: an emission
plane whose Emission Color is a packed 4x4 byte image read at Closest through the UV) with its own
near-grey byte image (:func:`byte_texel`), tagged with one of the colour spaces Blender 5.2.2 offers
an Image Texture, and the file's working colour space (``bpy.data.colorspace.working_space``) is set
without converting the file's colours. Cycles reads the bytes through OCIO's current
configuration, whose ``scene_linear`` role is the working space; Painterly's export
(``sync/image.py``) must read them the same way.

The registered scenes are :data:`COLOUR_SCENES`: every image colour space whose scene meets the
band in its domain under the default working space (Linear Rec.709), and
:data:`WORKING_SPACE_SET` under Linear Rec.2020 and ACEScg. The spaces that miss are listed in the
V1X-COLOUR card's measurements and the commit's Golden gaps table, not here.

This module imports ``bpy`` only inside the builders, so ``test_golden_colour.py`` can read
:data:`COLOUR_SCENES` outside Blender. ``golden_scenes.py`` registers each scene by name.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from types import ModuleType

# The image of every colour scene: IMAGE_SIZE x IMAGE_SIZE texels whose bytes are
# BYTE_BASE + BYTE_STEP * k, with k = column for red, row for green and IMAGE_SIZE - 1 - column for
# blue, so each channel takes four values (64, 80, 96, 112) and varies on its own. The texels are
# near grey (saturation at most 48/112), so a wide-gamut source stays inside Rec.709's gamut and
# Cycles' radiance stays non-negative (the band's domain). Each byte is a multiple of 16, a
# dyadic step; the base and the step were chosen from the V1X-COLOUR sweep, not tuned to pass.
IMAGE_SIZE = 4
BYTE_BASE = 64
BYTE_STEP = 16
# The byte maximum and the image's name (the render_golden snapshot key).
BYTE_MAX = 255
IMAGE_NAME = "golden_colour"

# The working colour spaces of Blender 5.2.2 (the enum of BlendFileColorspace.working_space).
REC709 = "Linear Rec.709"
REC2020 = "Linear Rec.2020"
ACESCG = "ACEScg"

# Under the other working spaces, one space per storage class and per kind of conversion that the
# working space changes: data (Non-Color), the sRGB transfer (sRGB, scene_linear_srgb under Linear
# Rec.709 only), the working space itself and the other two (scene_linear or a matrix), and a log
# encoding (Filmic Log). Every image colour space is covered under Linear Rec.709.
WORKING_SPACE_SET: tuple[str, ...] = (
    "Non-Color",
    "sRGB",
    "Linear Rec.709",
    "Linear Rec.2020",
    "ACEScg",
    "Filmic Log",
)

# The image colour spaces whose golden scene meets the band in the band's domain, per working
# space (V1X-COLOUR card, "Measurements"). Under Linear Rec.709 that is 34 of the 63 spaces; the
# other 29 are the card's Golden gaps (outside the domain, or one half-float ulp apart).
SPACES_BY_WORKING_SPACE: dict[str, tuple[str, ...]] = {
    REC709: (
        "ACES 1.3 sRGB",
        "ACES 2.0 sRGB",
        "ACEScg",
        "AgX Base sRGB",
        "Display P3",
        "Filmic Log",
        "Filmic sRGB",
        "Gamma 1.8 Encoded Rec.709",
        "Gamma 2.2 Encoded Rec.709",
        "Gamma 2.4 Encoded Rec.709",
        "Khronos PBR Neutral sRGB",
        "Linear ARRI Wide Gamut 3",
        "Linear ARRI Wide Gamut 4",
        "Linear Adobe RGB",
        "Linear Apple Wide Gamut",
        "Linear BMD WideGamut Gen5",
        "Linear CinemaGamut D55",
        "Linear D-Gamut",
        "Linear DCI-P3 D65",
        "Linear DaVinci WideGamut",
        "Linear FilmLight E-Gamut",
        "Linear REDWideGamutRGB",
        "Linear Rec.2020",
        "Linear Rec.709",
        "Linear S-Gamut3",
        "Linear S-Gamut3.Cine",
        "Linear V-Gamut",
        "Linear Venice S-Gamut3",
        "Linear Venice S-Gamut3.Cine",
        "Non-Color",
        "Rec.1886",
        "sRGB",
        "sRGB Encoded P3-D65",
        "scene_linear",
    ),
    REC2020: WORKING_SPACE_SET,
    ACESCG: WORKING_SPACE_SET,
}


def _slug(text: str) -> str:
    """A file-stem form of ``text``: every run of characters other than a letter or a digit is one
    underscore (``render_golden.py`` saves ``<name>.blend``)."""
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def scene_name(colorspace: str, working_space: str) -> str:
    """The registry name of a colour scene: ``colour_<space>__<working space>``, lowercase."""
    return f"colour_{_slug(colorspace)}__{_slug(working_space)}"


# Registry name -> (image colour space, working space).
COLOUR_SCENES: dict[str, tuple[str, str]] = {
    scene_name(space, working): (space, working)
    for working, spaces in SPACES_BY_WORKING_SPACE.items()
    for space in spaces
}


def byte_texel(row: int, column: int) -> tuple[int, int, int]:
    """The (R, G, B) bytes of the colour image at (row, column); row 0 is the bottom scanline."""
    return (
        BYTE_BASE + BYTE_STEP * column,
        BYTE_BASE + BYTE_STEP * row,
        BYTE_BASE + BYTE_STEP * (IMAGE_SIZE - 1 - column),
    )


def _batch_10() -> ModuleType:
    """``golden_batch_10_scenes.py`` loaded by path (it imports ``bpy``)."""
    path = Path(__file__).resolve().with_name("golden_batch_10_scenes.py")
    spec = importlib.util.spec_from_file_location("golden_batch_10_scenes", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# V1X-COLOUR-ROWS: the colour-to-float scenes. An sRGB byte image's Color drives the Emission's
# Strength (a colour-to-float link, which Cycles converts with rgb_to_y, kernel/svm/convert.h:37),
# under each working space. The name is ``colour_to_float__<working space>``.
COLOUR_TO_FLOAT_SCENES: dict[str, str] = {
    f"colour_to_float__{_slug(working)}": working for working in (REC709, REC2020, ACESCG)
}
COLOUR_TO_FLOAT_IMAGE_SPACE = "sRGB"


def _set_working_space(working_space: str) -> None:
    """Set the file's working colour space without converting the file's colours.

    The operator cancels when the file is already in the requested space (measured: Linear
    Rec.709 after the factory reset), so it runs only for a change.
    """
    import bpy

    if bpy.data.colorspace.working_space != working_space:
        result = bpy.ops.wm.set_working_color_space(
            convert_colors=False, working_space=working_space
        )
        if result != {"FINISHED"}:
            raise RuntimeError(f"set_working_color_space({working_space!r}) returned {result}")
    if bpy.data.colorspace.working_space != working_space:
        raise RuntimeError(
            f"the working space is {bpy.data.colorspace.working_space!r}, not {working_space!r}"
        )


def build_colour_to_float_scene(name: str):
    """Build the colour-to-float scene ``name`` of :data:`COLOUR_TO_FLOAT_SCENES`.

    The byte image of :func:`build_colour_scene` (sRGB) is the Image Texture's Color, linked to the
    Emission's Strength instead of its Color (the Emission Color stays white).
    """
    working_space = COLOUR_TO_FLOAT_SCENES[name]
    batch = _batch_10()
    scene = batch._image_texture_scene(
        lambda: _byte_image(COLOUR_TO_FLOAT_IMAGE_SPACE), batch.BYTE_UV_SCALE
    )
    _set_working_space(working_space)
    tree = scene.objects["GoldenPlane"].data.materials[0].node_tree
    emit = tree.nodes["emit"]
    for link in list(tree.links):
        if link.to_node == emit and link.to_socket == emit.inputs["Color"]:
            tree.links.remove(link)
    tree.links.new(tree.nodes["image"].outputs["Color"], emit.inputs["Strength"])
    return scene


def build_colour_scene(name: str):
    """Build the colour scene ``name`` of :data:`COLOUR_SCENES` and return its ``bpy`` scene.

    The working space is set after the scene is built, because ``build()`` starts from a factory
    reset, which restores Linear Rec.709. ``convert_colors=False`` keeps every colour of the file
    as it is: the scene's only colours are the image's bytes, which no working space converts.
    """
    import bpy

    colorspace, working_space = COLOUR_SCENES[name]
    # N10's helper takes the UV map's scale since M6b-FIX-TQ7c; byte images use BYTE_UV_SCALE.
    batch = _batch_10()
    batch._image_texture_scene(lambda: _byte_image(colorspace), batch.BYTE_UV_SCALE)
    _set_working_space(working_space)
    return bpy.context.scene


def _byte_image(colorspace: str):
    """The IMAGE_NAME byte image in ``colorspace``, packed, with the bytes of :func:`byte_texel`."""
    import bpy

    image = bpy.data.images.new(IMAGE_NAME, IMAGE_SIZE, IMAGE_SIZE, alpha=True)
    image.colorspace_settings.name = colorspace
    pixels: list[float] = []
    for row in range(IMAGE_SIZE):
        for column in range(IMAGE_SIZE):
            red, green, blue = byte_texel(row, column)
            pixels.extend((red / BYTE_MAX, green / BYTE_MAX, blue / BYTE_MAX, 1.0))
    image.pixels.foreach_set(pixels)
    image.pack()
    return image


# V1X-FLOAT-COLOUR: a float image in a colour space, the same emission plane as the byte scenes.
# Cycles does not convert a float image: it reads Blender's float buffer and calls it scene linear
# (intern/cycles/blender/image.cpp:72-84, "Float images are already converted on the Blender side").
# Blender does the conversion when it reads a float that is not scene linear back from a file.
# Measured on Blender 5.2.2: a packed float tagged sRGB reads 0.25 before the save and 0.0509 after
# the save and reopen (test_golden_colour.py). Painterly's export takes the buffer as scene linear
# (sync/image.py export_image). The scenes check that the two engines agree on the reopened file for
# a float image whose colour space is not scene linear: sRGB, ACEScg, Linear Rec.2020, Non-Color (a
# data space) and Filmic Log, under Linear Rec.709. The texels are near grey, as the byte image's
# are, so a wide-gamut space converts inside Rec.709's gamut (a saturated texel gives negative
# radiance, outside the band's domain). Every value is exact in float32: a multiple of FLOAT_STEP.
FLOAT_IMAGE_NAME = "golden_colour_float"
FLOAT_BASE = 0.25
FLOAT_STEP = 0.0625
FLOAT_COLOUR_SPACES: tuple[str, ...] = (
    "sRGB",
    "ACEScg",
    "Linear Rec.2020",
    "Non-Color",
    "Filmic Log",
)
FLOAT_COLOUR_SCENES: dict[str, tuple[str, str]] = {
    f"float_{_slug(space)}__{_slug(REC709)}": (space, REC709) for space in FLOAT_COLOUR_SPACES
}


def float_texel(row: int, column: int) -> tuple[float, float, float]:
    """The (R, G, B) floats of the float colour image at (row, column); row 0 is the bottom row.

    Each channel is FLOAT_BASE plus a multiple of FLOAT_STEP (0.25 to 0.4375) and varies on its own,
    as byte_texel's do.
    """
    return (
        FLOAT_BASE + FLOAT_STEP * column,
        FLOAT_BASE + FLOAT_STEP * row,
        FLOAT_BASE + FLOAT_STEP * (IMAGE_SIZE - 1 - column),
    )


def build_float_colour_scene(name: str):
    """Build the float colour scene ``name`` of :data:`FLOAT_COLOUR_SCENES` and return its scene."""
    import bpy

    colorspace, working_space = FLOAT_COLOUR_SCENES[name]
    batch = _batch_10()
    batch._image_texture_scene(lambda: _float_colour_image(colorspace), batch.BYTE_UV_SCALE)
    _set_working_space(working_space)
    return bpy.context.scene


def _float_colour_image(colorspace: str):
    """The FLOAT_IMAGE_NAME float image in ``colorspace``, packed, with the values of
    :func:`float_texel` (alpha 1)."""
    import bpy

    image = bpy.data.images.new(FLOAT_IMAGE_NAME, IMAGE_SIZE, IMAGE_SIZE, float_buffer=True)
    image.colorspace_settings.name = colorspace
    pixels: list[float] = []
    for row in range(IMAGE_SIZE):
        for column in range(IMAGE_SIZE):
            red, green, blue = float_texel(row, column)
            pixels.extend((red, green, blue, 1.0))
    image.pixels.foreach_set(pixels)
    image.pack()
    return image
