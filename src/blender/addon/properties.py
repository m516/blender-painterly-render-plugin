# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""``scene.painterly``: the integrator knobs, generated from the core's socket reflection.

Mirrors Cycles' ``intern/cycles/blender/addon/properties.py``, which writes its
``CyclesRenderSettings`` annotations by hand. Every knob of SPEC §8 is a ``PainterlyIntegrator``
socket, and ``_painterly.integrator_sockets()`` reports each socket's type, default, limits, UI
name, description and group (T3.13). This module builds the Blender properties from that report
when it is imported, so each default is written exactly once, in the core, and a Blender property
can never drift from the renderer's. Only the properties that are not engine knobs (``batch``,
``threads``, ``spiral_object``, ``reference_scene``, ``data_version``) are written by hand, each
with its reason.
"""

from __future__ import annotations

from typing import Any

import _painterly
import bpy
from bpy.props import (
    BoolProperty,
    EnumProperty,
    FloatProperty,
    FloatVectorProperty,
    IntProperty,
    PointerProperty,
)

# Blender stores an int property as a C int, so a uint socket is clamped to this range; 2**31 - 1 is
# Blender's int32 maximum.
BLENDER_INT_MIN = -(2**31)
BLENDER_INT_MAX = 2**31 - 1

# The one per-name subtype override. ``spiral_rotation`` is an XYZ Euler rotation in radians, so
# Blender draws it as an angle triplet; every other vector socket takes the default subtype.
VECTOR_SUBTYPES = {"spiral_rotation": "EULER"}

# The two units of a scene (SPEC §6): Blender's own, which is the default for a Blender scene, and
# smallpaint's scale, which the reference scene and the golden harness use. They are the identifiers
# of the ``units`` property.
UNITS_BLENDER = "blender"
UNITS_SMALLPAINT = "smallpaint"

# The values of ``object.painterly.shape`` (SPEC §5).
SHAPE_MESH = "MESH"
SHAPE_SPHERE = "SPHERE"
SHAPE_PLANE = "PLANE"


def effective_units(settings) -> str:
    """The units the core renders in: smallpaint while ``reference_scene`` is on, else ``units``.

    The reference scene is smallpaint's own (SPEC §9), so reference mode forces smallpaint units as
    it forces the reference knobs (``sync/reference.py``, ``session._set_integrator``).

    Args:
        settings: the ``scene.painterly`` property group.

    Returns:
        :data:`UNITS_SMALLPAINT` or :data:`UNITS_BLENDER`.
    """
    return UNITS_SMALLPAINT if settings.reference_scene else settings.units


def _int_property(socket: dict[str, Any]) -> Any:
    """An ``IntProperty`` for an ``int`` or ``uint`` socket, clamped to Blender's int32 range.

    A ``uint`` socket has no negative values, so its minimum is 0; a reflected limit that is
    tighter than Blender's own range wins, and a reflected limit outside it is clamped.
    """
    low = 0 if socket["type"] == "uint" else BLENDER_INT_MIN
    high = BLENDER_INT_MAX
    if socket["min"] is not None:
        low = max(low, int(socket["min"]))
    if socket["max"] is not None:
        high = min(high, int(socket["max"]))

    kwargs: dict[str, Any] = {
        "name": socket["ui_name"],
        "description": socket["description"],
        "default": int(socket["default"]),
        "min": low,
        "max": high,
    }
    for key in ("soft_min", "soft_max"):
        if socket[key] is not None:
            kwargs[key] = int(socket[key])
    return IntProperty(**kwargs)


def _float_property(socket: dict[str, Any]) -> Any:
    """A ``FloatProperty`` for a ``float`` socket, with the reflected limits and soft limits."""
    kwargs: dict[str, Any] = {
        "name": socket["ui_name"],
        "description": socket["description"],
        "default": float(socket["default"]),
    }
    for key in ("min", "max", "soft_min", "soft_max"):
        if socket[key] is not None:
            kwargs[key] = float(socket[key])
    return FloatProperty(**kwargs)


def _bool_property(socket: dict[str, Any]) -> Any:
    """A ``BoolProperty`` for a ``boolean`` socket."""
    return BoolProperty(
        name=socket["ui_name"],
        description=socket["description"],
        default=bool(socket["default"]),
    )


def _enum_property(socket: dict[str, Any]) -> Any:
    """An ``EnumProperty`` for an ``enum`` socket.

    The items are the socket's identifiers in socket order, and each item's label is the
    identifier with underscores as spaces, in title case (card T4.2).
    """
    items = tuple((item, item.replace("_", " ").title(), "") for item in socket["enum_items"])
    return EnumProperty(
        name=socket["ui_name"],
        description=socket["description"],
        items=items,
        default=socket["default"],
    )


def _vector_property(socket: dict[str, Any]) -> Any:
    """A ``FloatVectorProperty`` of size 3 for a ``vector`` socket."""
    kwargs: dict[str, Any] = {
        "name": socket["ui_name"],
        "description": socket["description"],
        "size": 3,
        "default": tuple(float(value) for value in socket["default"]),
    }
    subtype = VECTOR_SUBTYPES.get(socket["name"])
    if subtype is not None:
        kwargs["subtype"] = subtype
    return FloatVectorProperty(**kwargs)


# One builder per SocketInfo["type"] (the pyi's literal list).
PROPERTY_BUILDERS = {
    "boolean": _bool_property,
    "int": _int_property,
    "uint": _int_property,
    "float": _float_property,
    "enum": _enum_property,
    "vector": _vector_property,
}


def socket_annotations(sockets: list[dict[str, Any]]) -> dict[str, Any]:
    """One Blender property per socket, in socket order, as a class annotation dict."""
    return {socket["name"]: PROPERTY_BUILDERS[socket["type"]](socket) for socket in sockets}


def socket_groups(sockets: list[dict[str, Any]]) -> dict[str, tuple[str, ...]]:
    """The socket names of each UI group (SocketInfo["group"]), in socket order."""
    grouped: dict[str, list[str]] = {}
    for socket in sockets:
        grouped.setdefault(socket["group"], []).append(socket["name"])
    return {group: tuple(names) for group, names in grouped.items()}


SOCKETS = _painterly.integrator_sockets()
SOCKET_NAMES = tuple(socket["name"] for socket in SOCKETS)
SOCKET_GROUPS = socket_groups(SOCKETS)
SOCKET_ANNOTATIONS = socket_annotations(SOCKETS)

# The properties that are not engine knobs. Each one is written here because the core has no socket
# for it:
HAND_WRITTEN_ANNOTATIONS = {
    # Passes per progress update; the output is identical for any batch (SPEC §3).
    "batch": IntProperty(
        name="Batch",
        description="Passes per progress update. The output is identical for any batch",
        default=1,
        min=1,
    ),
    # Render threads; 0 lets the core use one per hardware thread (SPEC §3).
    "threads": IntProperty(
        name="Threads",
        description="Render threads. 0 means one per hardware thread",
        default=0,
        min=0,
    ),
    # The object of spiral_frame = object (SPEC §1); a pointer, so no socket can carry it.
    "spiral_object": PointerProperty(
        type=bpy.types.Object,
        name="Spiral Object",
        description="Object whose rotation the spiral follows when Spiral Frame is Object",
    ),
    # Renders smallpaint's built-in GUI scene (SPEC §9) instead of the Blender scene; the scene
    # source is the add-on's choice, so it is not an integrator knob.
    "reference_scene": BoolProperty(
        name="Reference Scene",
        description="Render smallpaint's built-in GUI scene instead of the Blender scene "
        "(reference check)",
        default=False,
    ),
    # The units the scene is read in (SPEC §6, §8). Blender's own units are the default for a
    # Blender scene; smallpaint's keep the reference look (experiment 014, Micah's decision of
    # 2026-11-03). reference_scene forces smallpaint (effective_units).
    "units": EnumProperty(
        name="Units",
        description="The scene's units: Blender's own, or smallpaint's scale, where 255 is white "
        "and watts are emission",
        items=(
            (
                UNITS_BLENDER,
                "Blender",
                "Blender's own units: a light's power and an emitter's strength are radiance as "
                "Cycles reads them",
            ),
            (
                UNITS_SMALLPAINT,
                "Smallpaint",
                "smallpaint's units: emission is read as smallpaint reads it, and the film's 255 "
                "is white",
            ),
        ),
        default=UNITS_BLENDER,
    ),
    # The tessellation of a disk or ellipse area light: its polygon's sides (sync/light.py).
    # The default of 32 is T5.3's card; the minimum is a triangle fan's fewest sides. An add-on
    # knob, not a core socket, because the core takes the triangles it is given.
    "area_light_segments": IntProperty(
        name="Area Light Segments",
        description="Sides of the polygon that a disk or ellipse area light is drawn with",
        default=32,
        min=3,
    ),
    # The saved-settings version that version_update.py upgrades on file load.
    "data_version": IntProperty(
        name="Data Version",
        description="Version of the saved Painterly settings, upgraded when a file is loaded",
        default=0,
        options={"HIDDEN"},
    ),
}

if set(SOCKET_ANNOTATIONS) & set(HAND_WRITTEN_ANNOTATIONS):
    raise RuntimeError(
        "properties: a hand-written property shadows an integrator socket: "
        f"{sorted(set(SOCKET_ANNOTATIONS) & set(HAND_WRITTEN_ANNOTATIONS))}"
    )


class PainterlyRenderSettings(bpy.types.PropertyGroup):
    """The ``scene.painterly`` property group: the generated sockets plus the add-on's own knobs."""

    __slots__ = ()
    __annotations__ = {**SOCKET_ANNOTATIONS, **HAND_WRITTEN_ANNOTATIONS}

    @classmethod
    def register(cls) -> None:
        """Attach the group to the scene as ``scene.painterly``.

        ``bpy.utils.register_class()`` calls this classmethod, as it does for Cycles'
        ``CyclesRenderSettings``.
        """
        bpy.types.Scene.painterly = PointerProperty(
            name="Painterly Render Settings",
            description="Painterly render settings",
            type=cls,
        )

    @classmethod
    def unregister(cls) -> None:
        """Remove ``scene.painterly``."""
        del bpy.types.Scene.painterly


class PainterlyLightSettings(bpy.types.PropertyGroup):
    """``light.painterly``: the add-on's settings of one light (T5.3, SPEC §5).

    ``ghost`` makes a point or spot light a ghost sphere. The scene's ``ghost_lights`` socket is
    the switch for all of them, and both must be on for a light to be a ghost.
    """

    __slots__ = ()

    ghost: BoolProperty(
        name="Ghost",
        description="Render this light as a ghost sphere (SPEC §5); Ghost Lights must also be on",
        default=True,
    )

    @classmethod
    def register(cls) -> None:
        """Attach the group to every light datablock as ``light.painterly``."""
        bpy.types.Light.painterly = PointerProperty(
            name="Painterly Light Settings",
            description="Painterly settings of this light",
            type=cls,
        )

    @classmethod
    def unregister(cls) -> None:
        """Remove ``light.painterly``."""
        del bpy.types.Light.painterly


class PainterlyCameraSettings(bpy.types.PropertyGroup):
    """``camera.painterly``: the add-on's settings of one camera (V1X-EXACT-05, SPEC §7).

    ``smallpaint_camera`` makes the render use smallpaint's camera, whose rays follow the camera
    object. It ignores the lens, sensor, shift and clip, and needs a square image.
    """

    __slots__ = ()

    smallpaint_camera: BoolProperty(
        name="Smallpaint Camera",
        description=(
            "Render with smallpaint's camera, whose rays follow this camera object (SPEC §7). "
            "It ignores the lens, sensor, shift and clip, and needs a square image"
        ),
        default=False,
    )

    @classmethod
    def register(cls) -> None:
        """Attach the group to every camera datablock as ``camera.painterly``."""
        bpy.types.Camera.painterly = PointerProperty(
            name="Painterly Camera Settings",
            description="Painterly settings of this camera",
            type=cls,
        )

    @classmethod
    def unregister(cls) -> None:
        """Remove ``camera.painterly``."""
        del bpy.types.Camera.painterly


class PainterlyObjectSettings(bpy.types.PropertyGroup):
    """``object.painterly``: the add-on's settings of one mesh object (V1X-EXACT-02/03, SPEC §5).

    ``shape`` ``SPHERE`` makes the object an analytic sphere: its centre is its world location, its
    radius is ``sphere_radius``, and it adds no triangles. ``ghost`` picks the ghost test for it.
    ``shape`` ``PLANE`` makes it the analytic plane ``n.p + d = 0`` with ``n`` the ``plane_normal``
    and ``d`` the ``plane_offset``; its location and rotation are ignored.
    """

    __slots__ = ()

    shape: EnumProperty(
        name="Shape",
        description="How this object is rendered: as its triangles, or as an analytic sphere",
        items=(
            (SHAPE_MESH, "Mesh", "The object's triangles, as every mesh object is rendered"),
            (
                SHAPE_SPHERE,
                "Sphere",
                "An analytic sphere at the object's location. The object's scale is ignored, and "
                "its mesh is only the viewport shape",
            ),
            (
                SHAPE_PLANE,
                "Plane",
                "An analytic plane n.p + d = 0 given by Normal and Offset. The object's location "
                "and rotation are ignored",
            ),
        ),
        default=SHAPE_MESH,
    )

    sphere_radius: FloatProperty(
        name="Radius",
        description="Radius of the analytic sphere, in the scene's units",
        default=1.0,
        min=0.0,
        soft_min=1e-6,
        subtype="DISTANCE",
    )

    ghost: BoolProperty(
        name="Ghost",
        description="Intersect the sphere with the ghost test (SPEC §5); off uses the exact test",
        default=True,
    )

    plane_normal: FloatVectorProperty(
        name="Normal",
        description="Normal of the analytic plane; normalised unless already unit (SPEC §5)",
        size=3,
        default=(0.0, 0.0, 1.0),
        subtype="XYZ",
    )

    plane_offset: FloatProperty(
        name="Offset",
        description="The d of the analytic plane n.p + d = 0, for the normal as typed (SPEC §5)",
        default=0.0,
    )

    @classmethod
    def register(cls) -> None:
        """Attach the group to every object datablock as ``object.painterly``."""
        bpy.types.Object.painterly = PointerProperty(
            name="Painterly Object Settings",
            description="Painterly settings of this object",
            type=cls,
        )

    @classmethod
    def unregister(cls) -> None:
        """Remove ``object.painterly``."""
        del bpy.types.Object.painterly


classes = (
    PainterlyRenderSettings,
    PainterlyLightSettings,
    PainterlyCameraSettings,
    PainterlyObjectSettings,
)


def register() -> None:
    """Register the property groups; each one's ``register()`` classmethod attaches it."""
    from bpy.utils import register_class

    for cls in classes:
        register_class(cls)


def unregister() -> None:
    """Undo :func:`register`, in reverse order; each class's ``unregister()`` runs first."""
    from bpy.utils import unregister_class

    for cls in reversed(classes):
        unregister_class(cls)
