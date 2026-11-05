# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The viewport's GPU drawing (V1X-VIEWPORT).

Mirrors Cycles' ``intern/cycles/blender/display_driver.cpp`` (``:66-75``, ``:145-159``) and
Blender's documented render-engine template: one RGBA half-float texture over the region, drawn with
Blender's builtin image shader between ``bind_display_space_shader`` and
``unbind_display_space_shader``, so the scene's view transform applies to the scene-linear pixels as
it does to the Render Result. Premultiplied-alpha blending, as Cycles draws.

This is the only module with ``gpu`` calls. bpy's ``gpu`` module does not work headless, so it is
imported only from ``view_draw`` and nothing here is unit-tested; every decision about what to
draw is :mod:`viewport`'s.
"""

from __future__ import annotations

import gpu
import numpy as np
from gpu_extras.presets import draw_texture_2d

# The texture format of Cycles' viewport (display_driver.cpp:145-150, GPU_RGBA16F).
TEXTURE_FORMAT = "RGBA16F"


class ViewportDisplay:
    """The texture of the last drawable pixels.

    Attributes:
        texture: the ``gpu.types.GPUTexture``, or ``None`` before the first pixels.
    """

    def __init__(self) -> None:
        self.texture = None

    def upload(self, pixels: np.ndarray) -> None:
        """Replace the texture with ``pixels``.

        Args:
            pixels: an (H, W, 4) float32 scene-linear image, bottom row first (``film_rgba``).
        """
        height, width, channels = pixels.shape
        flat = np.ascontiguousarray(pixels, dtype=np.float32).ravel()
        buffer = gpu.types.Buffer("FLOAT", width * height * channels, flat)
        self.texture = gpu.types.GPUTexture((width, height), format=TEXTURE_FORMAT, data=buffer)

    def draw(self, engine, scene) -> None:
        """Draw the texture over the region, through the scene's display transform."""
        if self.texture is None:
            return
        gpu.state.blend_set("ALPHA_PREMULT")
        engine.bind_display_space_shader(scene)
        draw_texture_2d(self.texture, (0, 0), self.texture.width, self.texture.height)
        engine.unbind_display_space_shader()
        gpu.state.blend_set("NONE")
