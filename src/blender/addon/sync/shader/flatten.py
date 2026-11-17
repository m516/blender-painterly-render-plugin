# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender's shader node tree → one flat graph of real nodes and links (B7, BRIEF.md:212-216).

:func:`flatten_tree` returns the graph that ``sync/shader/export.py`` (B8) sends to
``Scene.add_shader``. It follows Cycles' ``add_nodes_inlined``
(``intern/cycles/blender/shader.cpp:1334-1523``) without the proxy nodes, and applies five rules:

1. Node groups are inlined, nested ones too. A group instance is replaced by the nodes of its
   tree. A link into or out of the instance becomes a link to or from the node behind the group's
   ``NodeGroupInput`` / ``NodeGroupOutput`` socket, matched by ``identifier``
   (``shader.cpp:1370-1446``).
2. Reroutes are removed: a link through a ``NodeReroute`` becomes one link that skips it.
3. A muted node, or a muted group instance, is replaced by its own ``internal_links``, as Cycles
   does with one proxy per internal link (``shader.cpp:1353-1369``).
4. Frames are ignored: a ``NodeFrame`` is not a node, and its children are ordinary nodes.
5. Closure, bundle and repeat zones raise :class:`PainterlyUnsupportedNode` with the zone's name,
   but only when the output reaches them. Blender inlines those only in C++
   (``shader.cpp:1525-1545``, report R8), so a Python flattener must reject them. An unreached zone
   is dropped with the other unreached nodes, as Cycles' ``ShaderGraph::clean`` drops it.

The graph is in walk order: the top tree's nodes first, and a group's nodes where the walk reaches
its instance. The output node of the tree is not a graph node; a link into it has ``to_node``
:data:`OUTPUT_NODE`. Sockets are named by Blender's ``identifier``, not its UI name (B8 maps names).
A zone or a refused group is a graph node too, so that the reachability check sees it; a refusal
is raised only when :func:`reached_nodes` finds it reached. An unreached one stays in ``nodes``
with its links, and consumers take their nodes from :func:`reached_nodes` as they do for any other
unreached node.
Nothing is exported here. This module is pure ``bpy`` and imports nothing from ``_painterly``.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Final

import bpy

# The to-node of a link into the tree's Cycles output node, which is not a graph node. It is B6's
# own sentinel for the graph's output (BRIEF.md:201-202), so B8 passes FlatLink.to_node through.
OUTPUT_NODE: Final = -1

# The Cycles target of ``node_tree.get_output_node`` (shader.cpp:1349 reads the same output).
CYCLES_TARGET: Final = "CYCLES"

# The node types that are never graph nodes. NodeFrame is rule 4 (no sockets, no node).
# NodeGroupInput and NodeGroupOutput are the boundary of a group tree (rule 1): a link that
# touches one is resolved from the instance's side instead.
SKIPPED_NODE_TYPES: Final = frozenset({"NodeFrame", "NodeGroupInput", "NodeGroupOutput"})

# The socket types of a bundle or closure zone (rule 5). A zone node has one of these sockets, or
# a ``paired_output`` property (the closure's input and output pair).
ZONE_SOCKET_TYPES: Final = frozenset({"BUNDLE", "CLOSURE"})


class PainterlyUnsupportedNode(Exception):
    """A node tree the painterly export cannot represent (BRIEF.md:216, report R8)."""

    def __init__(self, node_name: str, zone: str) -> None:
        """Name the rejected node and its zone.

        Args:
            node_name: The Blender node's name, as ``bpy.types.Node.name`` gives it.
            zone: ``"closure"``, ``"bundle"``, ``"repeat"``, or ``"group"`` for a group that
                contains itself.
        """
        super().__init__(f"{node_name}: the {zone} zone is not supported")
        self.node_name = node_name
        self.zone = zone


@dataclass(frozen=True)
class FlatNode:
    """One node of the flat graph (walk order; the index is its position in the nodes)."""

    idname: str  # bpy.types.Node.bl_idname, e.g. "ShaderNodeMath"
    name: str  # the Blender node name, qualified by its group instances, joined by "/"
    node: bpy.types.Node  # the live Blender node, for B8's parameter and default export


@dataclass(frozen=True)
class FlatLink:
    """One link of the flat graph, from a real output socket to a real input socket."""

    from_node: int  # index into FlattenedTree.nodes
    from_socket: str  # bpy.types.NodeSocket.identifier of the output
    to_node: int  # index into FlattenedTree.nodes, or OUTPUT_NODE
    to_socket: str  # bpy.types.NodeSocket.identifier of the input


@dataclass(frozen=True)
class FlattenedTree:
    """The flat graph of one node tree, as :func:`flatten_tree` returns it."""

    nodes: tuple[FlatNode, ...]
    links: tuple[FlatLink, ...]
    output_idname: str  # "ShaderNodeOutputMaterial" or "ShaderNodeOutputWorld"


def reached_nodes(tree: FlattenedTree) -> frozenset[int]:
    """The indices of the graph nodes the output reaches, walking links backwards from it.

    This is the reachability that Cycles' ``ShaderGraph::clean`` applies
    (``scene/shader_graph.cpp:801-860``): a node that no chain of links leads from to the output is
    removed, unchecked, before the graph is compiled. Every consumer of a flat graph (the export and
    its warnings) takes its nodes from this set.

    Args:
        tree: a flat graph, from :func:`flatten_tree`.

    Returns:
        The indices into ``tree.nodes`` of the nodes with a link path to :data:`OUTPUT_NODE`.
    """
    sources: dict[int, list[int]] = {}
    for link in tree.links:
        sources.setdefault(link.to_node, []).append(link.from_node)
    reached: set[int] = set()
    pending = list(sources.get(OUTPUT_NODE, []))
    while pending:
        index = pending.pop()
        if index not in reached:
            reached.add(index)
            pending.extend(sources.get(index, []))
    return frozenset(reached)


def zone_of(node: bpy.types.Node) -> str | None:
    """Return the zone a node belongs to, or ``None`` for an ordinary node (rule 5, report R8).

    The predicate is the one step 1 of the B7 card measured on bpy 5.2.2: a repeat zone has a
    ``REPEAT_*`` type; a bundle zone has a ``BUNDLE`` socket; a closure zone has a ``CLOSURE``
    socket or a ``paired_output`` property. It classifies exactly the 8 zone node types of bpy
    5.2.2.

    Args:
        node: A node of a shader tree.

    Returns:
        ``"repeat"``, ``"bundle"``, ``"closure"``, or ``None``.
    """
    if node.type.startswith("REPEAT"):
        return "repeat"
    zone_sockets = {socket.type for socket in (*node.inputs, *node.outputs)} & ZONE_SOCKET_TYPES
    if "BUNDLE" in zone_sockets:
        return "bundle"
    if zone_sockets or hasattr(node, "paired_output"):
        return "closure"
    return None


class _Frame:
    """One tree that the walk has entered: the top tree, or a group instance's tree (private)."""

    tree: bpy.types.NodeTree
    parent: _Frame | None  # the frame that holds the instance; None for the top tree
    instance: bpy.types.Node | None  # the ShaderNodeGroup in the parent tree; None for the top tree
    children: dict[bpy.types.Node, _Frame | None]  # group instance -> its frame; None if no tree
    input_node: bpy.types.Node | None  # the NodeGroupInput of this tree
    output_node: bpy.types.Node | None  # the top output, or this tree's active NodeGroupOutput
    index: dict[bpy.types.Node, int]  # a graph node of this tree -> its index in the flat graph

    def __init__(
        self, tree: bpy.types.NodeTree, parent: _Frame | None, instance: bpy.types.Node | None
    ) -> None:
        self.tree = tree
        self.parent = parent
        self.instance = instance
        self.children = {}
        self.input_node = None
        self.output_node = None
        self.index = {}


def flatten_tree(tree: bpy.types.NodeTree) -> FlattenedTree:
    """Flatten a material's or the world's node tree into one graph (rules 1-5).

    Args:
        tree: The node tree of a material or of a world.

    Returns:
        The flat graph, in walk order, with duplicate links removed (the first one kept).

    Raises:
        ValueError: The tree has no Cycles output node (``get_output_node("CYCLES")`` is ``None``).
        PainterlyUnsupportedNode: A zone, or a group that contains itself (rule 5), that the output
            reaches. An unreached one is not raised (Cycles drops it unchecked).
    """
    output = tree.get_output_node(CYCLES_TARGET)
    if output is None:
        raise ValueError(f"{tree.name!r} has no Cycles output node")
    top = _Frame(tree, None, None)
    top.output_node = output
    frames = [top]
    nodes: list[FlatNode] = []
    refusals: list[tuple[int, str, str]] = []  # (graph index, node name, zone) in walk order
    _walk(top, frames, nodes, refusals)

    links: list[FlatLink] = []
    for frame in frames:
        for link in frame.tree.links:
            if not _is_usable(link) or _touches_boundary(link):
                continue
            for src_frame, src in _real_sources(frame, link.from_socket):
                for dst_frame, dst in _real_targets(frame, link.to_socket):
                    links.append(
                        FlatLink(
                            src_frame.index[src.node],
                            src.identifier,
                            _flat_index(dst_frame, dst),
                            dst.identifier,
                        )
                    )
    flat = FlattenedTree(tuple(nodes), tuple(dict.fromkeys(links)), output.bl_idname)
    reached = reached_nodes(flat)
    for index, name, zone in refusals:
        if index in reached:
            raise PainterlyUnsupportedNode(name, zone)
    return flat


def _refuse(
    frame: _Frame,
    node: bpy.types.Node,
    zone: str,
    nodes: list[FlatNode],
    refusals: list[tuple[int, str, str]],
) -> None:
    """Add a refused zone or group as a placeholder graph node, to be raised only if reached."""
    frame.index[node] = len(nodes)
    refusals.append((len(nodes), node.name, zone))
    nodes.append(FlatNode(node.bl_idname, _qualified_name(frame, node), node))


def _walk(
    frame: _Frame,
    frames: list[_Frame],
    nodes: list[FlatNode],
    refusals: list[tuple[int, str, str]],
) -> None:
    """Add the graph nodes of one frame, entering each group instance as the walk reaches it."""
    for node in frame.tree.nodes:
        if node == frame.output_node:
            continue
        zone = zone_of(node)
        if zone is not None:
            _refuse(frame, node, zone, nodes, refusals)
        elif node.bl_idname in SKIPPED_NODE_TYPES:
            _take_boundary(frame, node)
        elif node.mute or node.type == "REROUTE":
            continue  # resolved through internal_links when a link reaches it (rules 2 and 3)
        elif node.type == "GROUP":
            _enter_group(frame, node, frames, nodes, refusals)
        else:
            frame.index[node] = len(nodes)
            nodes.append(FlatNode(node.bl_idname, _qualified_name(frame, node), node))


def _take_boundary(frame: _Frame, node: bpy.types.Node) -> None:
    """Record a group boundary node of its frame (rule 1); a NodeFrame records nothing (rule 4)."""
    if node.bl_idname == "NodeGroupInput" and frame.input_node is None:
        frame.input_node = node
    elif node.bl_idname == "NodeGroupOutput" and frame.parent is not None and node.is_active_output:
        frame.output_node = node


def _enter_group(
    frame: _Frame,
    node: bpy.types.Node,
    frames: list[_Frame],
    nodes: list[FlatNode],
    refusals: list[tuple[int, str, str]],
) -> None:
    """Create the frame of a group instance and walk its tree now (rule 1, nested groups too)."""
    tree = node.node_tree
    if tree is None:
        frame.children[node] = None
        return
    ancestor: _Frame | None = frame
    while ancestor is not None:
        if ancestor.tree == tree:
            # A group that contains itself would never end the walk. bpy 5.2.2 cannot build one
            # (node_tree reads back None), so this guards a later Blender only. The instance is a
            # placeholder node, refused only if reached.
            _refuse(frame, node, "group", nodes, refusals)
            return
        ancestor = ancestor.parent
    child = _Frame(tree, frame, node)
    frame.children[node] = child
    frames.append(child)
    _walk(child, frames, nodes, refusals)


def _qualified_name(frame: _Frame, node: bpy.types.Node) -> str:
    """Return a node's name qualified by its group instances, top down (Open for Opus 1)."""
    names = [node.name]
    ancestor = frame
    while ancestor.parent is not None:
        names.append(_instance_name(ancestor))
        ancestor = ancestor.parent
    return "/".join(reversed(names))


def _instance_name(frame: _Frame) -> str:
    """Return the name of the group instance a child frame was entered through."""
    if frame.instance is None:
        raise ValueError("a child frame has a group instance")
    return frame.instance.name


def _flat_index(frame: _Frame, socket: bpy.types.NodeSocket) -> int:
    """Return the flat index of the node owning an input socket, or OUTPUT_NODE for the output."""
    if frame.parent is None and socket.node == frame.output_node:
        return OUTPUT_NODE
    return frame.index[socket.node]


def _is_usable(link: bpy.types.NodeLink) -> bool:
    """Whether a link takes part in the flat graph (shader.cpp:1494-1497, report :643-644)."""
    return (
        link.is_valid
        and not link.is_muted
        and not link.from_socket.is_unavailable
        and not link.to_socket.is_unavailable
    )


def _touches_boundary(link: bpy.types.NodeLink) -> bool:
    """Whether a link leaves a NodeGroupInput or enters a boundary (the other side covers it)."""
    return (
        link.from_socket.node.bl_idname in SKIPPED_NODE_TYPES
        or link.to_socket.node.bl_idname in SKIPPED_NODE_TYPES
    )


def _socket(
    sockets: Iterable[bpy.types.NodeSocket], identifier: str
) -> bpy.types.NodeSocket | None:
    """Return the socket with an identifier, or None (rules 1 and 3 match sockets by identifier)."""
    return next((socket for socket in sockets if socket.identifier == identifier), None)


def _consumers(frame: _Frame, out: bpy.types.NodeSocket | None) -> list[bpy.types.NodeLink]:
    """Return the usable links that leave an output socket of a frame's tree."""
    if out is None:
        return []
    return [
        link
        for link in frame.tree.links
        if _is_usable(link)
        and link.from_socket.node == out.node
        and link.from_socket.identifier == out.identifier
    ]


def _real_sources(
    frame: _Frame, socket: bpy.types.NodeSocket
) -> Iterator[tuple[_Frame, bpy.types.NodeSocket]]:
    """Yield the real output sockets (of graph nodes) that carry the value of an output socket.

    Follows a reroute or a muted node back through its internal links (rules 2 and 3), and a group
    instance into its child's output node (rule 1). A NodeGroupInput has no real source here: its
    value is the instance's, and the parent's link covers it.
    """
    node = socket.node
    if node.bl_idname == "NodeGroupInput":
        return
    if node in frame.index:  # a graph node; a refused zone or group is one too
        yield frame, socket
        return
    if node.mute or node.type == "REROUTE":
        for link in node.internal_links:
            if link.to_socket.identifier == socket.identifier:
                yield from _real_sources_into(frame, link.from_socket)
        return
    if node.type == "GROUP":
        child = frame.children.get(node)
        if child is None or child.output_node is None:
            return
        yield from _real_sources_into(child, _socket(child.output_node.inputs, socket.identifier))
        return
    yield frame, socket


def _real_sources_into(
    frame: _Frame, in_socket: bpy.types.NodeSocket | None
) -> Iterator[tuple[_Frame, bpy.types.NodeSocket]]:
    """Yield the real sources of the usable links that feed an input socket of a frame's tree."""
    if in_socket is None:
        return
    for link in frame.tree.links:
        if (
            _is_usable(link)
            and link.to_socket.node == in_socket.node
            and link.to_socket.identifier == in_socket.identifier
        ):
            yield from _real_sources(frame, link.from_socket)


def _real_targets(
    frame: _Frame, socket: bpy.types.NodeSocket
) -> Iterator[tuple[_Frame, bpy.types.NodeSocket]]:
    """Yield the real input sockets (of graph nodes, or the top output) that an input socket feeds.

    Follows a reroute or a muted node forward through its internal links (rules 2 and 3), a group
    instance into its child's input node (rule 1), and a child's active output back out to the
    instance.
    """
    node = socket.node
    if node == frame.output_node:
        if frame.parent is None:
            yield frame, socket  # the top output: _flat_index turns it into OUTPUT_NODE
            return
        out = _socket(_instance_outputs(frame), socket.identifier)
        for link in _consumers(frame.parent, out):
            yield from _real_targets(frame.parent, link.to_socket)
        return
    if node in frame.index:  # a graph node; a refused zone or group is one too
        yield frame, socket
        return
    if node.bl_idname == "NodeGroupOutput":
        return  # a NodeGroupOutput that is not the active output feeds nothing
    if node.mute or node.type == "REROUTE":
        for link in node.internal_links:
            if link.from_socket.identifier == socket.identifier:
                for consumer in _consumers(frame, link.to_socket):
                    yield from _real_targets(frame, consumer.to_socket)
        return
    if node.type == "GROUP":
        child = frame.children.get(node)
        if child is None or child.input_node is None:
            return
        for link in _consumers(child, _socket(child.input_node.outputs, socket.identifier)):
            yield from _real_targets(child, link.to_socket)
        return
    yield frame, socket


def _instance_outputs(frame: _Frame) -> list[bpy.types.NodeSocket]:
    """Return the output sockets of a child frame's group instance in its parent."""
    if frame.instance is None:
        raise ValueError("a child frame has a group instance")
    return list(frame.instance.outputs)
