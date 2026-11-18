# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender's materials → the core's constant lobe mixtures (T5.3, SPEC §6).

Mirrors Cycles' reading of a material: the surface shader linked to the Cycles output node
(``get_output_node('CYCLES')``) decides the material. A material whose node tree the node table
can export is a node graph evaluated per hit (B8, SPEC §6; see below). Any other material takes the
constant mapping of this module: only constant values are read, every input that is linked to
another node is not followed, and its default value is used instead, with a warning.

- The Principled BSDF becomes up to three lobes: ``diffuse``, ``mirror`` and ``glass``, weighted by
  its Base Color, Metallic and Transmission Weight; its emission is Emission Color times Emission
  Strength. A lobe of zero weight is dropped, but one lobe is always kept.
- The plain shaders map one to one (see :data:`CONSTANT_SHADERS`).
- Any other shader is grey diffuse, with a warning that names it once per sync.
- A face with no material is Blender's default grey. A material whose Cycles output is missing, or
  whose Surface is unlinked, is black, as Cycles renders it (ADDON-2). A material whose Volume is
  linked and whose Surface is not is a transparent boundary (D6), and the volume itself is not
  rendered: each such material warns once.

B8 adds the node path: a material whose node tree the node table can export (see
:mod:`sync.shader.export`) becomes a node material, and any other material falls back to the
constant mapping above with one warning naming the node that the table lacks (BRIEF.md:230-232).

:class:`MaterialTable` is the mapper that :func:`sync.build_scene` gives to
:func:`sync.geometry.sync_geometry`. It creates each material the first time the sync asks for
it and returns the same index after that.
"""

from __future__ import annotations

import warnings
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from .image import begin_sync
from .shader.export import (
    animated_image_messages,
    batch_19_messages,
    colourspace_messages,
    deferred_closure_messages,
    eevee_only_messages,
    export_material,
    raycast_attribute_messages,
    tiled_image_messages,
    unprovided_output_messages,
    unsynced_attribute_messages,
)
from .shader.flatten import PainterlyUnsupportedNode, flatten_tree
from .shader.node_table import PainterlyUnknownNode

if TYPE_CHECKING:
    from .geometry import SyncStats

# Blender's default material grey: the Principled BSDF's Base Color default, 0.8 in each channel,
# which is also Blender's own default ``Material.diffuse_color`` (RGB). T5.2's provisional mapper
# uses the same grey, and ``sync/__init__`` re-exports it.
DEFAULT_GREY = (0.8, 0.8, 0.8)

# The colour of the world and of a scene with no world: Blender renders black there.
BLACK = (0.0, 0.0, 0.0)

# A lobe weight of zero, for the lobe an emitter keeps (SPEC §6: emission only).
NO_WEIGHT = (0.0, 0.0, 0.0)

# The output node a Cycles render reads when a tree holds several (Blender's ``get_output_node``).
CYCLES_TARGET = "CYCLES"

# The input of an output node that takes the shader, and the node types this module reads.
SURFACE_INPUT = "Surface"
VOLUME_INPUT = "Volume"
PRINCIPLED = "ShaderNodeBsdfPrincipled"
EMISSION = "ShaderNodeEmission"
HOLDOUT = "ShaderNodeHoldout"

# Shader node types that map to one lobe: node type → (lobe kind, the input that holds the colour).
# A Glass or Refraction BSDF also reads its IOR (see :func:`_shader`). The Metallic BSDF is
# Blender's own metal shader, whose tint is Base Color. The Glossy BSDF (labelled "Glossy BSDF" in
# the UI) has the bpy 5.2.2 idname ``ShaderNodeBsdfAnisotropic``, which
# ``nodes.new("ShaderNodeBsdfGlossy")`` gives; Cycles maps that idname to its Glossy BSDF
# (``intern/cycles/blender/shader.cpp:645``).
CONSTANT_SHADERS = {
    "ShaderNodeBsdfDiffuse": ("diffuse", "Color"),
    "ShaderNodeBsdfAnisotropic": ("mirror", "Color"),
    "ShaderNodeBsdfMetallic": ("mirror", "Base Color"),
    "ShaderNodeBsdfGlass": ("glass", "Color"),
    "ShaderNodeBsdfRefraction": ("glass", "Color"),
    "ShaderNodeBsdfTransparent": ("transparent", "Color"),
}
GLASS_LOBES = frozenset({"glass"})

Lobe = tuple[str, tuple[float, float, float], float]
"""One lobe of ``_painterly.Scene.add_material``: (kind, weight RGB, ior)."""

Warn = Callable[[str], None]


class WarnOnce:
    """Emits each distinct message once. One sync makes one of these, so each problem warns once.

    A later sync makes a new one, so a problem is reported again for the next frame. That is
    deliberate: the warning says what the frame was rendered with.
    """

    def __init__(self) -> None:
        self._seen: set[str] = set()

    def __call__(self, message: str) -> None:
        if message in self._seen:
            return
        self._seen.add(message)
        warnings.warn(message, stacklevel=2)


def rgb(value: Any) -> tuple[float, float, float]:
    """The first three channels of a colour value (RGB or RGBA), as Python floats."""
    return (float(value[0]), float(value[1]), float(value[2]))


def scaled(colour: tuple[float, float, float], factor: float) -> tuple[float, float, float]:
    """``colour`` multiplied channel by channel by the scalar ``factor``."""
    return (colour[0] * factor, colour[1] * factor, colour[2] * factor)


def linked_node(socket) -> Any:
    """The node that feeds ``socket``, or ``None`` when nothing is linked to it."""
    if not socket.is_linked:
        return None
    return socket.links[0].from_node


def output_surface_node(tree) -> Any:
    """The node linked to the Cycles output's Surface input, or ``None``.

    Args:
        tree: a node tree (a material's or a world's ``node_tree``).

    Returns:
        The linked node, or ``None`` if the tree has no Cycles output or nothing is linked.
    """
    output = tree.get_output_node(CYCLES_TARGET)
    if output is None:
        return None
    return linked_node(output.inputs[SURFACE_INPUT])


def volume_message(tree, name: str) -> str | None:
    """The warning for a material whose Cycles output has its Volume input linked, or ``None``.

    Volumes are not rendered (SPEC §6, "Blender extras"). With the Surface unlinked too, the
    material is a volume boundary and passes rays through (D6, :func:`_volume_boundary`); with a
    Surface linked, the volume is ignored, as Cycles ignores volume closures on a surface.

    Args:
        tree: the material's node tree.
        name: the material's name, for the message.

    Returns:
        ``None`` when there is no Cycles output or its Volume input is unlinked; otherwise one
        message starting ``Painterly: the volume``.
    """
    output = tree.get_output_node(CYCLES_TARGET)
    if output is None or not output.inputs[VOLUME_INPUT].is_linked:
        return None
    if output.inputs[SURFACE_INPUT].is_linked:
        return (
            f"Painterly: the volume of material {name!r} is not rendered and is ignored beside its "
            "surface: the surface is used as it is (see docs/install.md)"
        )
    return (
        f"Painterly: the volume of material {name!r} is not rendered: the material has no surface, "
        "so it is a transparent boundary and rays pass through it (see docs/install.md)"
    )


def input_value(node, name: str, warn: Warn) -> Any:
    """The default value of input ``name`` of ``node``, warning if a link feeds it.

    The constant mapping does not follow a linked input, so its default value is the one used.

    Args:
        node: a node of the tree being read.
        name: the input's identifier, e.g. ``"Base Color"``.
        warn: where the warning goes.

    Returns:
        The socket's ``default_value``.
    """
    socket = node.inputs[name]
    if socket.is_linked:
        warn(
            f"Painterly: the input {name!r} of the node {node.name!r} is linked to another node, "
            "which is not followed yet; its default value is used. Use only supported nodes in "
            "this material, or set the value on the node (see docs/install.md)"
        )
    return socket.default_value


def _grey() -> tuple[list[Lobe], tuple[float, float, float]]:
    """The fallback material: grey diffuse, not emitting."""
    return [("diffuse", DEFAULT_GREY, 0.0)], NO_WEIGHT


def _black() -> tuple[list[Lobe], tuple[float, float, float]]:
    """A material with no shader: one black diffuse lobe, not emitting.

    Cycles gives a material with a node tree but no shader linked to its Cycles output no closure,
    so it renders black (``intern/cycles/blender/shader.cpp:1349``, the output node lookup, and
    ``:1451``, where only that node's Surface input becomes the graph's output). Blender's default
    grey is for a face with no material, which Cycles gives ``default_surface``
    (``shader.cpp:1644``).
    """
    return [("diffuse", NO_WEIGHT, 0.0)], NO_WEIGHT


def _volume_boundary() -> tuple[list[Lobe], tuple[float, float, float]]:
    """A material with a linked Volume and no Surface: one transparent lobe of weight 1 (D6).

    Cycles marks such a shader SD_HAS_ONLY_VOLUME and passes the ray through
    (``intern/cycles/scene/shader.cpp:656-658``, ``kernel/integrator/shade_surface.h:637-648``).
    The core's closure collector does the same on the node path (``collect.h``). The medium itself
    is not rendered.
    """
    return [("transparent", (1.0, 1.0, 1.0), 0.0)], NO_WEIGHT


def _principled(node, warn: Warn) -> tuple[list[Lobe], tuple[float, float, float]]:
    """The lobes and emission of a Principled BSDF (see the module docstring).

    The weights are b·(1−m)·(1−t) for diffuse, b·m for mirror and b·(1−m)·t for glass, with
    b = Base Color, m = Metallic and t = Transmission Weight. The glass lobe takes the IOR.
    """
    base = rgb(input_value(node, "Base Color", warn))
    metallic = float(input_value(node, "Metallic", warn))
    transmission = float(input_value(node, "Transmission Weight", warn))
    ior = float(input_value(node, "IOR", warn))
    emission = scaled(
        rgb(input_value(node, "Emission Color", warn)),
        float(input_value(node, "Emission Strength", warn)),
    )

    # The unit of the lobe weights is the Principled BSDF's own: each weight is a fraction of
    # Base Color, and the three fractions of a pure metal or a pure glass are 1, 0 and 0.
    diffuse = tuple(channel * (1.0 - metallic) * (1.0 - transmission) for channel in base)
    mirror = tuple(channel * metallic for channel in base)
    glass = tuple(channel * (1.0 - metallic) * transmission for channel in base)
    candidates: list[Lobe] = [
        ("diffuse", diffuse, 0.0),
        ("mirror", mirror, 0.0),
        ("glass", glass, ior),
    ]
    # A lobe is dropped only when all three of its channels are exactly zero (no tolerance).
    kept = [lobe for lobe in candidates if any(lobe[1])]
    return (kept or [("diffuse", NO_WEIGHT, 0.0)]), emission


def _shader(node, warn: Warn) -> tuple[list[Lobe], tuple[float, float, float]]:
    """The lobes and emission of the shader linked to a material or world output."""
    kind = node.bl_idname
    if kind == PRINCIPLED:
        return _principled(node, warn)
    if kind == EMISSION:
        colour = rgb(input_value(node, "Color", warn))
        strength = float(input_value(node, "Strength", warn))
        return [("diffuse", NO_WEIGHT, 0.0)], scaled(colour, strength)
    if kind == HOLDOUT:
        # A holdout has no lobe and emits nothing: black, as Cycles renders it with Film >
        # Transparent off (D7, SPEC §6). The constant mapping cannot write the holdout's alpha.
        warn(
            f"Painterly: the holdout node {node.name!r} renders black, as Cycles does with Film "
            "Transparent off; the constant mapping has no holdout alpha (see docs/install.md)"
        )
        return _black()
    if kind in CONSTANT_SHADERS:
        lobe_kind, colour_input = CONSTANT_SHADERS[kind]
        colour = rgb(input_value(node, colour_input, warn))
        ior = float(input_value(node, "IOR", warn)) if lobe_kind in GLASS_LOBES else 0.0
        return [(lobe_kind, colour, ior)], NO_WEIGHT
    warn(
        f"Painterly: the shader node {node.name!r} ({kind}) is not supported yet; its material "
        "renders as grey diffuse: replace the node with a supported one (see docs/install.md)"
    )
    return _grey()


def volume_linked_only(tree) -> bool:
    """True when the Cycles output's Volume is linked and its Surface is not (D6).

    Args:
        tree: a node tree.

    Returns:
        Whether ``tree`` is a volume-only material, which passes rays through.
    """
    output = tree.get_output_node(CYCLES_TARGET)
    return (
        output is not None
        and output.inputs[VOLUME_INPUT].is_linked
        and not output.inputs[SURFACE_INPUT].is_linked
    )


def material_lobes(material, warn: Warn) -> tuple[list[Lobe], tuple[float, float, float]]:
    """The lobes and emission of one material, as ``_painterly.Scene.add_material`` takes them.

    Args:
        material: a ``bpy.types.Material``, or ``None`` for a face with no material.
        warn: where the warnings go; one call per distinct message is the caller's to limit.

    Returns:
        ``(lobes, emission)``. ``None`` (a face with no material) is Blender's default grey. A
        material whose node tree has no Cycles output, or whose Cycles output has no Surface link,
        is black, as Cycles renders it (see :func:`_black`), unless its Volume is linked: then it
        is one transparent lobe (see :func:`_volume_boundary`). Blender 5.2 always evaluates a
        material's nodes (``Material.use_nodes`` is deprecated), so there is no separate path for a
        material without them.
    """
    if material is None:
        return _grey()
    tree = material.node_tree
    message = volume_message(tree, material.name)
    if message is not None:
        warn(message)
    node = output_surface_node(tree)
    if node is None:
        if volume_linked_only(tree):
            return _volume_boundary()
        return _black()
    return _shader(node, warn)


def fallback_message(error: PainterlyUnknownNode | PainterlyUnsupportedNode, subject: str) -> str:
    """The warning for a node graph that falls back to constant values, with the fix (DOCS-3).

    Args:
        error: the exception the export raised for the unsupported node or zone.
        subject: what takes the fallback, e.g. ``"material 'Glass'"`` or ``"the world 'Sky'"``.

    Returns:
        ``Painterly: <what is unsupported>; <subject> uses constant values instead of its node
        graph: replace the node with a supported one (see docs/install.md)``. It names no milestone.
    """
    if isinstance(error, PainterlyUnknownNode):
        what = f"the node {error.node_name!r} ({error.idname}) is not supported yet"
    elif error.zone == "group":
        what = f"the node group {error.node_name!r} contains itself, which is not supported"
    else:
        what = f"the {error.zone} zone of node {error.node_name!r} is not supported yet"
    return (
        f"Painterly: {what}; {subject} uses constant values instead of its node graph: "
        "replace the node with a supported one (see docs/install.md)"
    )


class MaterialTable:
    """Maps Blender materials to core material indices, adding each one on first use.

    The cache is keyed by the material datablock itself, so two faces that share a material share
    one core material. ``None`` (a face with no material) has its own entry. A material is first
    exported as a node graph (B8); one that cannot be is added with the constant mapping, and its
    fallback is cached like any other, so its warning is emitted once.

    Making the table starts a sync, which empties the colour-space cache
    (:func:`~sync.image.begin_sync`, ADDON-3). The sync ends with :func:`~sync.world.sync_world`,
    the last step of :func:`sync.build_scene`, which makes one table per sync.

    Args:
        scene_core: the ``_painterly.Scene`` the materials are added to.
        warn: where the constant mapping's own warnings go. Defaults to a :class:`WarnOnce`, so each
            message is reported once per table, which is once per sync.
        stats: the :class:`~sync.geometry.SyncStats` whose ``warnings`` receive each node-graph
            fallback's message. ``None`` keeps the messages in :attr:`warnings` instead. Each
            fallback is also emitted once through ``warn``, so the user sees it in the console.

    Attributes:
        warnings: the fallback messages, when no ``stats`` was given; empty otherwise.
    """

    def __init__(
        self, scene_core, warn: Warn | None = None, stats: SyncStats | None = None
    ) -> None:
        self._scene = scene_core
        self._index: dict[Any, int] = {}
        # The images of this sync, as {(image, interpolation, extension): index}: each is added once
        # (N10 rulings; the key keeps the sampling mode, see export._export_images).
        self.images: dict[Any, int] = {}
        self._warn = WarnOnce() if warn is None else warn
        self.stats = stats
        self.warnings: list[str] = []
        begin_sync()

    def material_index_of(self, material) -> int:
        """The core material index of ``material``, adding the material on the first call.

        Args:
            material: a ``bpy.types.Material`` or ``None``.

        Returns:
            The index ``add_material`` (or ``add_node_material``) returned for it.
        """
        index = self._index.get(material)
        if index is None:
            index = self._node_material_index(material)
            if index is None:
                lobes, emission = material_lobes(material, self._warn)
                index = self._scene.add_material(lobes=lobes, emission=emission)
            self._index[material] = index
            if self.stats is not None and material is not None:
                self.stats.material_pass_indices[index] = material.pass_index
        return index

    def _node_material_index(self, material) -> int | None:
        """The index of the material's node graph, or ``None`` when it takes the constant mapping.

        Args:
            material: a ``bpy.types.Material`` or ``None``.

        Returns:
            The index ``export_material`` returned, or ``None`` when the material has no Cycles
            output or its graph holds a node the table cannot export (a fallback, with a warning).
        """
        tree = None if material is None else material.node_tree
        if tree is None or tree.get_output_node(CYCLES_TARGET) is None:
            return None
        flat = None
        try:
            flat = flatten_tree(tree)
            pending = tiled_image_messages(flat, self.images)
            pending += colourspace_messages(flat, self.images)
            pending += animated_image_messages(flat)
            pending += [
                f"{message}; material {material.name!r}"
                for message in [
                    *unprovided_output_messages(flat),
                    *unsynced_attribute_messages(flat),
                    *raycast_attribute_messages(flat),
                    *eevee_only_messages(flat),
                ]
            ]
            index = export_material(self._scene, flat, self.images, pass_index=material.pass_index)
        except (PainterlyUnsupportedNode, PainterlyUnknownNode) as error:
            self._record(fallback_message(error, f"material {material.name!r}"))
            # The v2 closures warn whether or not the graph exports (D10): a hair node has no row,
            # so its material takes the constant fallback, and the warning still applies.
            if flat is not None:
                self._record_deferred(flat, material)
            return None
        for message in pending:
            self._record(message)
        volume = volume_message(tree, material.name)
        if volume is not None:
            self._record(volume)
        for message in batch_19_messages(flat, material.name, material.displacement_method):
            self._record(message)
        self._record_deferred(flat, material)
        return index

    def _record_deferred(self, flat, material) -> None:
        """Record the v2 closure warnings of one material (:func:`deferred_closure_messages`)."""
        for message in deferred_closure_messages(flat, material.name):
            self._record(message)

    def _record(self, message: str) -> None:
        """Keep one sync message in the stats (or the table, with no stats) and warn once.

        Args:
            message: a fallback's message, naming the node and the material, or a tiled image's
                message (see :func:`~sync.shader.export.tiled_image_messages`).
        """
        (self.warnings if self.stats is None else self.stats.warnings).append(message)
        self._warn(message)
