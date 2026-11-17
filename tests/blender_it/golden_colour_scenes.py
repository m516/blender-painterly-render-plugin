# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The golden scenes of V1X-COLOUR: an Image Texture per OCIO colour space and working space.

Each scene is N10's byte image scene (``golden_batch_10_scenes._image_texture_scene`` at its
``BYTE_UV_SCALE``: an emission plane whose Emission Color is a packed 4x4 byte image read at Closest
through UVs in [0, 1], so no texel reaches the extension) with its own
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


def scene_name(colorspace: str, working_space: str) -> str:
    """The registry name of a colour scene: ``colour_<space>__<working space>``, lowercase.

    Every run of characters other than a letter or a digit becomes one underscore, so the name is
    a file stem (``render_golden.py`` saves ``<name>.blend``).
    """

    def slug(text: str) -> str:
        return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")

    return f"colour_{slug(colorspace)}__{slug(working_space)}"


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


def build_colour_scene(name: str):
    """Build the colour scene ``name`` of :data:`COLOUR_SCENES` and return its ``bpy`` scene.

    The working space is set after the scene is built, because ``build()`` starts from a factory
    reset, which restores Linear Rec.709. ``convert_colors=False`` keeps every colour of the file
    as it is: the scene's only colours are the image's bytes, which no working space converts.
    """
    import bpy

    colorspace, working_space = COLOUR_SCENES[name]
    batch = _batch_10()

    def make_image():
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

    # The unit-square UV (BYTE_UV_SCALE): texel (row, column) lands at its own pixel,
    # as in N10's byte scene.
    # N10 gained a required uv_scale in M6b-FIX-TQ7c (golden_batch_10_scenes.py:159); the colour
    # scenes are the byte image over the unit square, i.e. BYTE_UV_SCALE (1.0), the geometry they
    # were written against.
    # N10's byte scene's UV scale (1): the UVs stay in [0, 1], so no texel reaches the extension.
    batch._image_texture_scene(make_image, batch.BYTE_UV_SCALE)
    # The operator cancels when the file is already in the requested space (measured: Linear
    # Rec.709 after the factory reset), so it runs only for a change.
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
    return bpy.context.scene
