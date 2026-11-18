# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender's flat shader graph → B6's two lists, and the material and world it makes (B8).

:func:`export_graph` takes the :class:`~sync.shader.flatten.FlattenedTree` of B7 and returns the
``(nodes, links)`` that ``Scene.add_shader`` takes (B6, BRIEF.md:200-202). It follows Cycles'
``add_nodes_inlined`` (``intern/cycles/blender/shader.cpp:1334-1523``) on the flat graph:

- only the nodes the output reaches are exported, as Cycles' ``ShaderGraph::clean`` removes the
  others (``intern/cycles/scene/shader_graph.cpp:801-860``): an unreached node is dropped without a
  row check, so an unknown node that feeds nothing does not raise
  (see :func:`~sync.shader.flatten.reached_nodes`);
- a node is exported as ``(Cycles type name, parameters, linkable input defaults)``: the parameters
  come from the row's getter, and each unlinked, available, non-closure input whose socket has a
  Cycles name gives one default (``shader.cpp:1461-1478``); a row with a ``cycles_class`` getter
  (Mix, Map Range: N16b) gives the type and appends that class's internal defaults;
- the output node (a row of Cycles type ``output``) is not a node: Cycles exports only *the* output
  and gives every other output node ``nullptr`` (``shader.cpp:1180``, ``:1196-1200``,
  ``:1451-1453``), so its links are dropped (``:1510-1521``);
- a link keeps its names only when both sockets have a Cycles name in their rows, and a link whose
  from-node or to-node was not exported is dropped; the tree's output is to-node ``-1``.

The lists come out in the flattened order, and a skipped node does not shift the indices of the
others. Nothing here reads a socket that is not in a row: an unknown node raises
:class:`~sync.shader.node_table.PainterlyUnknownNode` and a zone raises B7's
:class:`~sync.shader.flatten.PainterlyUnsupportedNode`.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Final

from ..image import TILED_SOURCE, export_image, unconfigured_colourspace
from .flatten import OUTPUT_NODE, FlattenedTree, reached_nodes
from .node_table import (
    CYCLES_OUTPUT,
    DROPPED_NODES,
    NODE_TABLE,
    UNPROVIDED_OUTPUTS,
    PainterlyUnknownNode,
    socket_name,
)

if TYPE_CHECKING:
    import bpy
    from _painterly import Scene

# One node of B6's list: (Cycles type name, parameters by member name, linkable input defaults by UI
# name), as ``Scene.add_shader`` takes it (BRIEF.md:200-202).
NodeSpec = tuple[str, dict[str, object], dict[str, object]]

# One link of B6's list: (from node, output UI name, to node, input UI name), with to-node -1 for
# the graph's output (B7's OUTPUT_NODE).
LinkSpec = tuple[int, str, int, str]

# The Cycles NodeEnum name of the extension an image is sampled with when its node has no
# `extension` member, as Environment Texture has none: EnvironmentTextureNode::image_params fixes
# EXTENSION_REPEAT (EnvironmentTextureNode.image_params.inc:7), which is ImageTextureNode.inc's
# `periodic` (ImageTextureNode.inc:26-31). The core stores it with the image (N10 rulings).
NO_EXTENSION_MEMBER: Final = "periodic"

# The socket type of a closure (a shader). It has no value form, so no default is exported for it
# (B6-shader-graph-api.md step 1; shader.cpp:1461-1464).
SHADER_SOCKET_TYPE: Final = "SHADER"


def _default_of(socket) -> object | None:
    """The default value of an input socket as B6 takes it (Cycles' ``set_default_value``).

    ``VALUE`` → ``float``; ``INT`` → ``int``; ``BOOLEAN`` → ``int`` 0 or 1, because B6's ``INT``
    branch refuses a Python bool (``shader.cpp:239-244``); ``RGBA`` and ``VECTOR`` → the first three
    floats; ``STRING`` → ``str``. Any other type has no value form and gives ``None``.

    Args:
        socket: a ``bpy.types.NodeSocket`` of a graph node.

    Returns:
        The value, or ``None`` when the socket type has no value form.
    """
    kind = socket.type
    value = socket.default_value
    if kind == "VALUE":
        return float(value)
    if kind == "INT":
        return int(value)
    if kind == "BOOLEAN":
        return int(bool(value))
    if kind in ("RGBA", "VECTOR"):
        return (float(value[0]), float(value[1]), float(value[2]))
    if kind == "STRING":
        return str(value)
    return None


def _node_spec(flat_node, released: frozenset[str] = frozenset()) -> NodeSpec:
    """The ``(type, parameters, defaults)`` of one exported graph node (rule 4, step 6).

    Args:
        flat_node: the node, from the flat graph.
        released: the identifiers of its linked inputs whose link :func:`export_graph` drops
            because the link comes from an EEVEE-only node. Cycles sets every available input's
            default, linked or not (``set_default_value``, shader.cpp:1461-1478), and a dropped
            link leaves the default in force, so these inputs get one too.
    """
    row = NODE_TABLE[flat_node.idname]
    parameters = {} if row.parameters is None else dict(row.parameters(flat_node.node))
    defaults: dict[str, object] = {}
    for socket in flat_node.node.inputs:
        if socket.is_unavailable or socket.type == SHADER_SOCKET_TYPE:
            continue
        if socket.is_linked and socket.identifier not in released:
            continue
        name = socket_name(flat_node.idname, socket.identifier, "in")
        if name is None:
            continue
        value = _default_of(socket)
        if value is not None:
            defaults[name] = value
    if row.hidden_inputs is not None:
        defaults.update(row.hidden_inputs(flat_node.node))
    if row.cycles_class is None:
        return row.cycles_type, parameters, defaults
    # N16b: a node whose Cycles class depends on its settings (Mix, Map Range; shader.cpp:467-493,
    # :518-532) takes the class's type, and the class's internal defaults follow the socket ones.
    picked = row.cycles_class(flat_node.node)
    defaults.update(picked.internal_defaults)
    return picked.cycles_type, parameters, defaults


def export_graph(tree: FlattenedTree) -> tuple[list[NodeSpec], list[LinkSpec]]:
    """Export a flat shader graph as B6's two lists (rule 4).

    Args:
        tree: the flat graph of a material's or a world's node tree, from
            :func:`~sync.shader.flatten.flatten_tree`.

    Returns:
        ``(nodes, links)`` in the flattened order. A node the output does not reach is dropped
        without a check (Cycles' clean), and so is a node of an output row, with its links; a link
        whose socket has no Cycles name in its row is dropped, and so is a link from an output that
        Painterly does not provide (:data:`~sync.shader.node_table.UNPROVIDED_OUTPUTS`).

    Raises:
        PainterlyUnknownNode: a reached node whose type has no row in
            :data:`~sync.shader.node_table.NODE_TABLE`; its ``node_name`` is the node's name.
    """
    released: dict[int, set[str]] = {}
    for link in tree.links:
        if tree.nodes[link.from_node].idname in DROPPED_NODES:
            released.setdefault(link.to_node, set()).add(link.to_socket)

    reached = reached_nodes(tree)
    nodes: list[NodeSpec] = []
    new_index: dict[int, int] = {}
    for index, flat_node in enumerate(tree.nodes):
        if index not in reached:
            continue
        if flat_node.idname in DROPPED_NODES:
            continue  # Cycles does not sync it (node_table.DROPPED_NODES); its links go below.
        row = NODE_TABLE.get(flat_node.idname)
        if row is None:
            raise PainterlyUnknownNode(flat_node.name, flat_node.idname)
        if row.cycles_type == CYCLES_OUTPUT:
            continue
        nodes.append(_node_spec(flat_node, frozenset(released.get(index, ()))))
        new_index[index] = len(nodes) - 1

    links: list[LinkSpec] = []
    for link in tree.links:
        if link.from_node not in new_index:
            continue
        from_idname = tree.nodes[link.from_node].idname
        if (from_idname, link.from_socket) in UNPROVIDED_OUTPUTS:
            continue
        from_name = socket_name(from_idname, link.from_socket, "out")
        if link.to_node == OUTPUT_NODE:
            to_index, to_idname = OUTPUT_NODE, tree.output_idname
        elif link.to_node in new_index:
            to_index, to_idname = new_index[link.to_node], tree.nodes[link.to_node].idname
        else:
            continue
        to_name = socket_name(to_idname, link.to_socket, "in")
        if from_name is not None and to_name is not None:
            links.append((new_index[link.from_node], from_name, to_index, to_name))
    return nodes, links


def _export_images(
    scene_core: Scene,
    nodes: list[NodeSpec],
    images: dict[ImageKey, int],
) -> list[NodeSpec]:
    """Swap each node's ``image`` parameter for the index of its image in the core (N10 rulings).

    The image is added with :func:`~sync.image.export_image` the first time ``images`` sees it, so
    one dict added to by a whole sync adds each image once. A sequence's frame is part of the key
    (N10b): two nodes that read two frames of one sequence hold two core images.

    Args:
        scene_core: the ``_painterly.Scene`` the images are added to.
        nodes: the nodes of :func:`export_graph`; an image node's ``image`` is a
            ``bpy.types.Image``, and its ``image_frame_file`` (a sequence's frame) is removed here.
        images: the indices of the images already added in this sync, updated in place.

    Returns:
        The nodes, with each ``image`` parameter an int index (the core's ``Scene.add_image``).
    """
    exported: list[NodeSpec] = []
    for cycles_type, parameters, defaults in nodes:
        if "image" in parameters:
            image = parameters["image"]
            # The core keeps interpolation and extension with the image (ImageParams), so a node
            # shares an entry only with a node that samples the image the same way.
            extension = parameters.get("extension", NO_EXTENSION_MEMBER)
            frame = parameters.get("image_frame_file")
            key = (image, parameters["interpolation"], extension, frame)
            if key not in images:
                images[key] = export_image(
                    scene_core,
                    image,
                    interpolation=parameters["interpolation"],
                    extension=extension,
                    frame_file=frame,
                )
            parameters = {
                name: value for name, value in parameters.items() if name != "image_frame_file"
            }
            parameters["image"] = images[key]
        exported.append((cycles_type, parameters, defaults))
    return exported


def _export_ies(scene_core: Scene, nodes: list[NodeSpec]) -> list[NodeSpec]:
    """Swap each IES light node's ``ies`` profile for the slot of ``Scene.add_ies`` (V1X-NODES"
    "batch"
    "29).

    Each node's bytes go to the core, which keys the slot by the bytes: two nodes with equal text
    share one
    slot, and an empty or unparsable text takes the invalid slot (binding revision 3, correction 2).
    The
    node's ``ies`` parameter is replaced by ``ies_slot``.

    Args:
        scene_core: the ``_painterly.Scene`` the profiles are added to.
        nodes: the nodes of :func:`export_graph`; an ``ies_light``'s ``ies`` is its bytes.

    Returns:
        The nodes, with each ``ies`` parameter an ``ies_slot`` int.
    """
    exported: list[NodeSpec] = []
    for cycles_type, parameters, defaults in nodes:
        if "ies" in parameters:
            slot = scene_core.add_ies(parameters["ies"])
            parameters = {name: value for name, value in parameters.items() if name != "ies"}
            parameters["ies_slot"] = slot
        exported.append((cycles_type, parameters, defaults))
    return exported


def eevee_only_messages(tree: FlattenedTree) -> list[str]:
    """The warnings for the dropped nodes of ``tree``, one per node (V1X-HOLDOUT, D7; batch 22).

    The dropped nodes are :data:`~sync.shader.node_table.DROPPED_NODES`: the EEVEE-only nodes and
    the nodes Cycles 5.2.2 does not sync. Each such node is absent from the export and its links are
    dropped (:func:`export_graph`), as Cycles drops them
    (intern/cycles/blender/shader.cpp:1449-1452).
    The caller records the messages once per material, as for :func:`unprovided_output_messages`.

    Args:
        tree: the flattened tree of a material.

    Returns:
        One message per dropped node, in node order, naming the node and its idname.
    """
    return [
        f"Painterly: the node {flat_node.name!r} ({flat_node.idname}) is "
        f"{DROPPED_NODES[flat_node.idname]}"
        for flat_node in tree.nodes
        if flat_node.idname in DROPPED_NODES
    ]


def unprovided_output_messages(tree: FlattenedTree) -> list[str]:
    """The warnings for the outputs of ``tree`` that Painterly does not provide, once per output.

    One message per unprovided output kind (idname and output name) that a link leaves, in link
    order, naming the first node of that kind, its output and the reason of
    :data:`~sync.shader.node_table.UNPROVIDED_OUTPUTS`. A second link from the same output, or a
    second node of the same kind, adds no message. The caller records them once per material
    (:class:`~sync.material.MaterialTable`); each such link is dropped by :func:`export_graph`.

    Args:
        tree: the flattened tree of a material.

    Returns:
        The messages, each beginning ``Painterly: the output``.
    """
    messages: list[str] = []
    named: set[tuple[str, str]] = set()
    reached = reached_nodes(tree)
    for link in tree.links:
        if link.from_node not in reached:
            continue
        flat_node = tree.nodes[link.from_node]
        kind = (flat_node.idname, link.from_socket)
        reason = UNPROVIDED_OUTPUTS.get(kind)
        if reason is not None and kind not in named:
            named.add(kind)
            messages.append(
                f"Painterly: the output {link.from_socket!r} of the node {flat_node.name!r} "
                f"({flat_node.idname}) is not provided, so its link is dropped: {reason}"
            )
    return messages


# The key of an image in a sync's images dict: (image, interpolation, extension, frame file). The
# frame file is the sequence frame a node reads (N10b), or None for a still image or a movie.
ImageKey = tuple[object, str, str, "str | None"]

# The messages of an animated image that the core takes at the frame Blender holds now (N10b): a
# movie has no per-frame file, and a sequence's frame file may be missing. The core holds one frame
# per image, so the export is then the current frame, and the message says so.
ANIMATED_MOVIE_MESSAGE = (
    "Painterly: the image {name!r} is an animated movie: its pixels are the frame Blender holds"
    " now, not the frame of the scene (the core holds one frame of an image)"
)
ANIMATED_MISSING_FRAME_MESSAGE = (
    "Painterly: the image {name!r} has no file for its frame {path!r}: its pixels are the frame"
    " Blender holds now, not the frame of the scene"
)


def animated_image_messages(tree: FlattenedTree) -> list[str]:
    """The warnings for the animated images of ``tree`` that the export takes at the current frame.

    One message per image, in node order, when the image is an animated movie (no per-frame file),
    or a sequence whose frame file does not exist. A material or a world warns once per image, so
    once per material: the caller records them once per material. The messages are the
    ``animated`` and ``image_frame_file`` of :func:`~sync.shader.node_table` rows.

    Args:
        tree: the flattened tree of a material or a world.

    Returns:
        The messages, each beginning ``Painterly: the image``.
    """
    messages: list[str] = []
    nodes, _ = export_graph(tree)
    for _, parameters, _ in nodes:
        image = parameters.get("image")
        if image is None:
            continue
        frame = parameters.get("image_frame_file")
        if frame is not None and not os.path.isfile(frame):
            message = ANIMATED_MISSING_FRAME_MESSAGE.format(name=image.name, path=frame)
        elif frame is None and parameters.get("animated"):
            message = ANIMATED_MOVIE_MESSAGE.format(name=image.name)
        else:
            continue
        if message not in messages:
            messages.append(message)
    return messages


# The message of a tiled image: only its first tile is exported (ADDON-4).
TILED_MESSAGE = "Painterly: the image {name!r} is tiled (UDIM); only its first tile is exported"


# The message of an image whose colour space Blender's configuration lacks (V1X-OCIO-FALLBACK). The
# image is read as scene linear, which Blender and Cycles also do in fallback mode (image.py's
# note).
COLOURSPACE_FALLBACK_MESSAGE = (
    "Painterly: the image {name!r} has the colour space {colourspace!r}, which Blender's colour "
    "configuration does not have: colour management is in fallback mode, so the image is read as "
    "scene linear, as Blender reads it"
)
COLOURSPACE_MISSING_MESSAGE = (
    "Painterly: the image {name!r} has the colour space {colourspace!r}, which Blender's colour "
    "configuration does not have, so the image is read as scene linear, as Cycles reads it"
)


def colourspace_messages(
    tree: FlattenedTree,
    images: dict[ImageKey, int] | None = None,
) -> list[str]:
    """The warnings for the images of ``tree`` whose colour space the configuration lacks.

    Like :func:`tiled_image_messages`, one message per image, in node order, for each image that
    ``images`` does not hold yet, and recorded by the caller once the export has succeeded. A data
    image (``is_data``) never gets one: it does not consult the configuration (:func:`image_class`).

    Args:
        tree: the flattened tree of a material or a world.
        images: the images added so far in this sync, as ``export_material`` takes them; ``None``
            when no image is added yet.

    Returns:
        The messages, each naming the image and its colour space, and saying whether colour
        management is in fallback mode.
    """
    known = {} if images is None else images
    messages: list[str] = []
    seen: set[bpy.types.Image] = set()
    nodes, _ = export_graph(tree)
    for _, parameters, _ in nodes:
        image = parameters.get("image")
        if image is None or image in seen:
            continue
        seen.add(image)
        if any(added[0] == image for added in known):
            continue
        found = unconfigured_colourspace(image)
        if found is None:
            continue
        colourspace, fallback = found
        template = COLOURSPACE_FALLBACK_MESSAGE if fallback else COLOURSPACE_MISSING_MESSAGE
        messages.append(template.format(name=image.name, colourspace=colourspace))
    return messages


def tiled_image_messages(
    tree: FlattenedTree,
    images: dict[ImageKey, int] | None = None,
) -> list[str]:
    """The warnings for the tiled images of ``tree`` that ``images`` does not hold yet (ADDON-4).

    Call it before the export that adds the images, and record the messages once that export has
    succeeded. One message per image, in node order: the entries of one image share its tiles, so
    a tiled image warns the first time any of its sampling entries is added, and only then.

    Args:
        tree: the flattened tree of a material or a world.
        images: the images added so far in this sync, as ``export_material`` takes them; ``None``
            when no image is added yet.

    Returns:
        The messages, one per tiled image that the export will add, each naming the image.
    """
    known = {} if images is None else images
    messages: list[str] = []
    seen: set[bpy.types.Image] = set()
    nodes, _ = export_graph(tree)
    for _, parameters, _ in nodes:
        image = parameters.get("image")
        if image is None or image.source != TILED_SOURCE or image in seen:
            continue
        seen.add(image)
        if not any(added[0] == image for added in known):
            messages.append(TILED_MESSAGE.format(name=image.name))
    return messages


# The Blender idnames of the nodes whose lookups :func:`unsynced_attribute_messages` checks.
ATTRIBUTE_IDNAME: Final = "ShaderNodeAttribute"
UV_MAP_IDNAME: Final = "ShaderNodeUVMap"

# The name prefixes of the object, instancer and view-layer lookups (blender/shader.cpp:127-143).
# The geometry sync passes GEOMETRY attributes and every UV map by name (MESHATTR, A20-1), so only
# these lookups are unprovided: Cycles' object, instancer and view-layer attributes are not synced.
UNPROVIDED_ATTRIBUTE_PREFIXES: Final = ("\x01object:", "\x01instancer:", "\x01layer:")

# The warnings of a lookup the core does not provide; the node then reads Cycles' "not found",
# zero (kernel/svm/attribute.h:30-35). One per node (V1X-N20 card, "Which lookups Painterly
# provides"; V1X-ATTRS narrows them to the lookups MESHATTR leaves unprovided).
UNSYNCED_ATTRIBUTE_MESSAGE = (
    "Painterly: the node {node!r} reads the attribute {name!r}, which the geometry sync does not "
    "pass (only GEOMETRY attributes and UV maps are synced); it reads zero"
)
UNSYNCED_INSTANCER_UV_MESSAGE = (
    "Painterly: the node {node!r} reads the instancer's UV, which the sync does not pass "
    "(KernelObject.dupli_uv is 0); it reads zero for an instance"
)


def unsynced_attribute_messages(tree: FlattenedTree) -> list[str]:
    """The warnings for the attribute lookups of ``tree`` that the core cannot answer (V1X-N20).

    A node is checked only when the output reaches it, because Cycles compiles an Attribute or UV
    Map node's lookup only then (AttributeNode::compile, UVMapNode::compile; the others are removed
    by ``ShaderGraph::clean``). The node is still exported as Cycles compiles it; this only says
    that it reads zero where Cycles may not. A GEOMETRY Attribute or a named UV map is provided
    (V1X-MESHATTR), so it does not warn; a name the mesh lacks reads zero in Cycles too.

    Args:
        tree: the flattened tree of a material.

    Returns:
        One message per such node, in node order, each naming the node and the attribute.
    """
    reached = reached_nodes(tree)
    messages: list[str] = []
    for index, flat_node in enumerate(tree.nodes):
        if index not in reached or flat_node.idname not in (ATTRIBUTE_IDNAME, UV_MAP_IDNAME):
            continue
        row = NODE_TABLE[flat_node.idname]
        name = str(row.parameters(flat_node.node)["attribute"])  # type: ignore[misc]
        if flat_node.idname == ATTRIBUTE_IDNAME:
            if name.startswith(UNPROVIDED_ATTRIBUTE_PREFIXES):
                messages.append(UNSYNCED_ATTRIBUTE_MESSAGE.format(node=flat_node.name, name=name))
        elif row.hidden_inputs(flat_node.node)["from dupli"]:  # type: ignore[misc]
            messages.append(UNSYNCED_INSTANCER_UV_MESSAGE.format(node=flat_node.name))
    return messages


# The Raycast node's sample attribute items (V1X-NODES batch 31, NODES-batch-31-raycast.md step 1).
# Cycles adds one output per item (blender/shader.cpp:320-354) and reads the attribute at the hit
# (kernel/svm/raycast.h:92-103). Painterly exports the five fixed outputs only: an item's output has
# no name in the row, so its links are dropped and their consumers keep their Cycles defaults.
RAYCAST_IDNAME: Final = "ShaderNodeRaycast"
RAYCAST_ATTRIBUTE_MESSAGE = (
    "Painterly: the node {node!r}: Raycast attribute outputs are not synced; their links are"
    " dropped"
)


def raycast_attribute_messages(tree: FlattenedTree) -> list[str]:
    """The warnings for the Raycast nodes of ``tree`` that sample attributes, one per node.

    A node is checked only when the output reaches it, as :func:`unsynced_attribute_messages` does.

    Args:
        tree: the flattened tree of a material.

    Returns:
        One message per reached Raycast node with at least one sample attribute item, in node
        order.
    """
    reached = reached_nodes(tree)
    return [
        RAYCAST_ATTRIBUTE_MESSAGE.format(node=flat_node.name)
        for index, flat_node in enumerate(tree.nodes)
        if index in reached
        and flat_node.idname == RAYCAST_IDNAME
        and len(flat_node.node.sample_attribute_items) > 0
    ]


def export_material(
    scene_core: Scene,
    tree: FlattenedTree,
    images: dict[tuple[bpy.types.Image, str, str], int] | None = None,
    pass_index: int = 0,
) -> int:
    """Add a material node graph to the core and return its material index.

    Args:
        scene_core: the ``_painterly.Scene`` the shader, its images and the material are added to.
        tree: the flat graph of the material's node tree.
        images: the images added so far in this sync, as
            ``{(image, interpolation, extension, frame file): index}``, updated in place. A new
            dict when ``None``: the image is then added, and only this material shares it.
        pass_index: the material's ``pass_index``, which Object Info's Material Index reads
            (R10; Cycles' Shader::pass_id, blender/shader.cpp:1690-1695).

    Returns:
        The index ``Scene.add_node_material`` returns.
    """
    nodes, links = export_graph(tree)
    nodes = _export_images(scene_core, nodes, {} if images is None else images)
    nodes = _export_ies(scene_core, nodes)
    return scene_core.add_node_material(scene_core.add_shader(nodes, links, pass_index=pass_index))


def export_world(
    scene_core: Scene,
    tree: FlattenedTree,
    images: dict[tuple[bpy.types.Image, str, str], int] | None = None,
) -> None:
    """Set the core's background to the shader of a world's node tree.

    Args:
        scene_core: the ``_painterly.Scene`` the images and the background are set on.
        tree: the flat graph of the world's node tree.
        images: the images added so far in this sync, as
            ``{(image, interpolation, extension, frame file): index}``, updated in place. A new dict
            when ``None``.
    """
    nodes, links = export_graph(tree)
    nodes = _export_images(scene_core, nodes, {} if images is None else images)
    nodes = _export_ies(scene_core, nodes)
    scene_core.set_background_shader(scene_core.add_shader(nodes, links))


# The fallbacks of node batch 19 (docs/tasks/V1X/NODES-batch-19.md, "Feasibility, node by node").
# Each names the material and, where one node is at fault, the node; each is a fact about what the
# render shows, not a tunable.
DISPLACEMENT_MESSAGE = (
    "Painterly: {material}: the Displacement output is evaluated as a bump, which painterly drops:"
    " a painterly lobe has no normal of its own (SPEC §6)"
)
# The displacement warnings (V1X-DISPBUMP, SPEC §6). A linked Displacement with a linked Surface is
# Cycles' bump_from_displacement (scene/shader.cpp:546-554): under BUMP it is the whole of Cycles'
# method and warns nothing. DISPLACEMENT and BOTH move the mesh in Cycles; painterly renders the
# bump instead until true displacement (v2), so each warns once, naming the deferral.
DISPLACEMENT_METHOD_MESSAGE = (
    "Painterly: {material}: the displacement method DISPLACEMENT moves the mesh, which painterly"
    " does not do until v2: the displacement is rendered as a bump (Cycles shows the displaced"
    " shape)"
)
BOTH_METHOD_MESSAGE = (
    "Painterly: {material}: the displacement method BOTH moves the mesh, which painterly does not"
    " do until v2: only the bump is rendered, in world space (Cycles bumps in object space on the"
    " undisplaced mesh, which differs on a non-uniformly scaled object)"
)
VECTOR_DISPLACEMENT_TANGENT_MESSAGE = (
    "Painterly: {material}: the Vector Displacement {node!r} in tangent space uses the surface"
    " tangent dPdu: the mesh sync carries no UV tangents"
)
# The Material Output sockets a displacement graph links to (Cycles' shader.cpp:546-554).
DISPLACEMENT_SOCKET: Final = "Displacement"
SURFACE_SOCKET: Final = "Surface"
BUMP_ONLY_METHOD: Final = "BUMP"
DISPLACE_TRUE_METHOD: Final = "DISPLACEMENT"
DISPLACE_BOTH_METHOD: Final = "BOTH"


def batch_19_messages(
    tree: FlattenedTree, material_name: str, displacement_method: str = BUMP_ONLY_METHOD
) -> list[str]:
    """The warnings of a material whose graph uses a batch-19 or displacement fallback, in order.

    A Bump node warns nothing: its height is evaluated through the compact ray differentials
    (V1X-BUMP, SPEC §6). When the Material Output's Displacement and Surface are both linked, one
    message when ``displacement_method`` is DISPLACEMENT or BOTH (V1X-DISPBUMP); BUMP warns nothing.
    Normal Map in tangent space and Tangent in UV Map mode warn no more: they read the mesh's UV
    tangents (V1X-NORMALMAP). One message per Vector Displacement in tangent space (V1X-DISPBUMP).

    Args:
        tree: the flattened tree of a material.
        material_name: the material's name, as the messages give it.
        displacement_method: the material's ``displacement_method`` RNA identifier.

    Returns:
        The messages; empty when the graph uses none of these fallbacks.
    """
    messages: list[str] = []
    reached = reached_nodes(tree)
    for index, flat_node in enumerate(tree.nodes):
        if index not in reached:
            continue
        if flat_node.idname == "ShaderNodeVectorDisplacement" and flat_node.node.space == "TANGENT":
            messages.append(
                VECTOR_DISPLACEMENT_TANGENT_MESSAGE.format(
                    material=material_name, node=flat_node.name
                )
            )
    displaced = any(
        link.to_node == OUTPUT_NODE and link.to_socket == DISPLACEMENT_SOCKET for link in tree.links
    )
    surfaced = any(
        link.to_node == OUTPUT_NODE and link.to_socket == SURFACE_SOCKET for link in tree.links
    )
    if displaced and surfaced:
        if displacement_method == DISPLACE_TRUE_METHOD:
            messages.append(DISPLACEMENT_METHOD_MESSAGE.format(material=material_name))
        elif displacement_method == DISPLACE_BOTH_METHOD:
            messages.append(BOTH_METHOD_MESSAGE.format(material=material_name))
    return messages


# The v2 closures of SPEC §6 "Blender extras" (M2, ruling D10): hair, subsurface and true volumes
# are not rendered in v1.x. A material that uses one warns once per rule, naming the first node of
# its kind in node order, among the nodes that the Material Output reaches through any of its
# inputs (behind Add Shader, Mix Shader, inside node groups after flattening). The fallbacks are
# the ones of SPEC §6 and collect.h: a hair closure maps as painterly_svm_lobe_kind maps it, a
# BSSRDF becomes its diffuse limit, and a volume closure on a surface is ignored
# (kernel/svm/closure.h:1311-1312). The idnames are Blender's bl_idname values (shader.cpp:807).
#
# Hair, Subsurface Scattering and the four volume nodes have no node-table row, so export_graph
# raises PainterlyUnknownNode and the whole material takes the constant fallback. Only a Principled
# BSDF with Subsurface Weight keeps the node path, where it renders as its diffuse limit.
HAIR_IDNAMES: Final = frozenset({"ShaderNodeBsdfHair", "ShaderNodeBsdfHairPrincipled"})
SUBSURFACE_IDNAME: Final = "ShaderNodeSubsurfaceScattering"
PRINCIPLED_IDNAME: Final = "ShaderNodeBsdfPrincipled"
SUBSURFACE_WEIGHT_INPUT: Final = "Subsurface Weight"
VOLUME_IDNAMES: Final = frozenset(
    {
        "ShaderNodeVolumeScatter",
        "ShaderNodeVolumeAbsorption",
        "ShaderNodeVolumeCoefficients",
        "ShaderNodeVolumePrincipled",
    }
)
# The Material Output's Surface input, by its identifier (the name of the socket).
SURFACE_SOCKET: Final = "Surface"

HAIR_DEFERRED_MESSAGE = (
    "Painterly: {material}: hair is not rendered in v1.x; the hair node {node!r} is a hair "
    "closure, so the material uses constant values instead of its node graph (v2, SPEC §6)"
)
SUBSURFACE_DEFERRED_MESSAGE = (
    "Painterly: {material}: subsurface is not rendered in v1.x; the node {node!r} is a subsurface "
    "closure, so the material uses constant values instead of its node graph (v2, SPEC §6)"
)
SUBSURFACE_WEIGHT_DEFERRED_MESSAGE = (
    "Painterly: {material}: subsurface is not rendered in v1.x; the Principled BSDF {node!r} "
    "renders its Subsurface Weight as its diffuse limit (v2, SPEC §6)"
)
VOLUME_DEFERRED_MESSAGE = (
    "Painterly: {material}: the volume is not rendered in v1.x; the node {node!r} is a volume "
    "closure, so the material uses constant values instead of its node graph (v2, SPEC §6)"
)


def deferred_closure_messages(tree: FlattenedTree, material_name: str) -> list[str]:
    """The warnings for the v2 closures of ``tree`` (hair, subsurface, volume), once per rule.

    The rules, in this order: a hair BSDF anywhere the Material Output reaches
    (:data:`HAIR_IDNAMES`);
    a Subsurface Scattering node there, or a Principled BSDF there whose Subsurface Weight is linked
    or non-zero; and a Volume Scatter, Volume Absorption, Volume Coefficients or Principled Volume
    node there while the Material Output's Surface input is linked (a volume-only material is
    V1X-VOLUMEPASS's, D6). Each rule adds at most one message, which names the first node of its
    kind. A Principled's message says it renders as its diffuse limit only when the whole material
    exports to the node path; otherwise the material takes the constant fallback, and the message
    says so (the fallback itself is recorded by the caller).

    Args:
        tree: the flattened tree of a material.
        material_name: the material's name, as the messages give it.

    Returns:
        The messages, empty when the graph uses none of these closures.
    """
    messages: list[str] = []
    reach = sorted(reached_nodes(tree))
    exports = all(
        flat_node.idname in NODE_TABLE or flat_node.idname in DROPPED_NODES
        for flat_node in tree.nodes
    )

    hair = next((index for index in reach if tree.nodes[index].idname in HAIR_IDNAMES), None)
    if hair is not None:
        messages.append(
            HAIR_DEFERRED_MESSAGE.format(material=material_name, node=tree.nodes[hair].name)
        )

    subsurface = next((index for index in reach if _is_subsurface(tree.nodes[index])), None)
    if subsurface is not None:
        node = tree.nodes[subsurface]
        template = (
            SUBSURFACE_WEIGHT_DEFERRED_MESSAGE
            if exports and node.idname == PRINCIPLED_IDNAME
            else SUBSURFACE_DEFERRED_MESSAGE
        )
        messages.append(template.format(material=material_name, node=node.name))

    surface_linked = any(
        link.to_node == OUTPUT_NODE and link.to_socket == SURFACE_SOCKET for link in tree.links
    )
    volume = next((index for index in reach if tree.nodes[index].idname in VOLUME_IDNAMES), None)
    if surface_linked and volume is not None:
        messages.append(
            VOLUME_DEFERRED_MESSAGE.format(material=material_name, node=tree.nodes[volume].name)
        )
    return messages


def _is_subsurface(flat_node) -> bool:
    """Whether a flat node is a subsurface closure: the node itself, or a Principled with weight."""
    if flat_node.idname == SUBSURFACE_IDNAME:
        return True
    if flat_node.idname != PRINCIPLED_IDNAME:
        return False
    socket = flat_node.node.inputs[SUBSURFACE_WEIGHT_INPUT]
    return socket.is_linked or float(socket.default_value) != 0.0
