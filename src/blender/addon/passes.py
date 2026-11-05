# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The engine's render passes: Combined and the Cycles-named data passes (V1X-PASSES).

Mirrors Cycles' ``list_render_passes`` (``intern/cycles/blender/addon/engine.py:177-214``): each
data pass a view layer enables is registered under Cycles' name, channel ids and channel type, in
Cycles' order, so the compositor's Render Layers node and the multilayer OpenEXR output carry the
same layers as with Cycles. The definitions and Painterly's first-hit values are in
``docs/tasks/V1X/PASSES-render-passes.md``.

"Pass" here is a render pass (an output layer), not the sample pass of SPEC §0.
"""

from __future__ import annotations

from dataclasses import dataclass

import _painterly

# Blender's name of the engine's beauty pass. Every render engine has it.
COMBINED_PASS = "Combined"
COMBINED_CHANNELS = "RGBA"


@dataclass(frozen=True)
class DataPass:
    """One Cycles data pass.

    Attributes:
        name: the pass name Cycles registers (engine.py:190-214).
        channels: Cycles' channel ids; their count is the pass's channel count.
        channel_type: ``"VALUE"``, ``"VECTOR"`` or ``"COLOR"``, as Cycles registers it.
        view_layer_property: the ``ViewLayer`` boolean that enables the pass.
        core_name: the name of the pass in ``Session.data_pass``, or ``None`` for Object Index,
            which comes from ``Session.object_id()``.
    """

    name: str
    channels: str
    channel_type: str
    view_layer_property: str
    core_name: str | None


# Cycles' data passes that Painterly writes, in Cycles' order (engine.py:190-214).
DATA_PASSES = (
    DataPass("Depth", "Z", "VALUE", "use_pass_z", "depth"),
    DataPass("Position", "XYZ", "VECTOR", "use_pass_position", "position"),
    DataPass("Normal", "XYZ", "VECTOR", "use_pass_normal", "normal"),
    DataPass("Object Index", "X", "VALUE", "use_pass_object_index", None),
    DataPass("Material Index", "X", "VALUE", "use_pass_material_index", "material_index"),
    DataPass("Diffuse Color", "RGB", "COLOR", "use_pass_diffuse_color", "diffuse_color"),
    DataPass("Emission", "RGB", "COLOR", "use_pass_emit", "emission"),
)


def native_has_data_passes() -> bool:
    """Whether the native module computes the first-hit data passes.

    ``Session.data_pass`` is the binding amendment proposed in
    ``docs/tasks/V1X/PASSES-render-passes.md`` Section 6. Until it lands, only Object Index, which
    the existing ``Session.object_id()`` gives, can be written.
    """
    return hasattr(_painterly.Session, "data_pass")


def supported(data_pass: DataPass) -> bool:
    """Whether the engine can write ``data_pass`` with this native module."""
    return data_pass.core_name is None or native_has_data_passes()


def enabled_data_passes(view_layer) -> list[DataPass]:
    """The data passes ``view_layer`` enables and the engine can write, in Cycles' order.

    A view layer without one of the properties (a test's stand-in) enables none of its passes.
    """
    return [
        p for p in DATA_PASSES if getattr(view_layer, p.view_layer_property, False) and supported(p)
    ]


def list_render_passes(view_layer):
    """Yield ``(name, channel ids, channel type)`` for every pass of ``view_layer``.

    Combined first, then the enabled data passes, as Cycles' ``list_render_passes`` does.
    """
    yield (COMBINED_PASS, COMBINED_CHANNELS, "COLOR")
    for data_pass in enabled_data_passes(view_layer):
        yield (data_pass.name, data_pass.channels, data_pass.channel_type)


def core_requests(data_passes: list[DataPass]) -> list[str]:
    """The ``data_passes`` names for ``Session.start``: every enabled pass but Object Index."""
    return [p.core_name for p in data_passes if p.core_name is not None]
