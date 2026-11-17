# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The Painterly panels of the render properties.

Mirrors Cycles' ``intern/cycles/blender/addon/ui.py``: one ``ButtonsPanel`` mixin that polls for
the engine, one panel per integrator socket group (the groups that
``_painterly.integrator_sockets()`` reports), each drawing the generated properties of its group in
socket order, and ``get_panels()``, which lends ``PAINTERLY`` Blender's own render panels.
"""

from __future__ import annotations

import bpy

from . import operators, passes, presets, properties

# Blender's View Layer > Passes panel (``scripts/startup/bl_ui/properties_view_layer.py:100-108``),
# an empty parent that lists its engines in COMPAT_ENGINES. Painterly adds itself there, as that
# file's comment invites external engines to, and hangs its Data panel below it.
PASSES_PARENT_PANEL = "VIEWLAYER_PT_layer_passes"


class PainterlyButtonsPanel:
    """The base of every Painterly panel: the render properties, shown only for our engine."""

    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "render"
    COMPAT_ENGINES = {"PAINTERLY"}

    @classmethod
    def poll(cls, context):
        return context.engine in cls.COMPAT_ENGINES


def effective_spiral_frame(settings) -> str:
    """The spiral frame the core will use, which reference mode pins to ``smallpaint``.

    Args:
        settings: the ``scene.painterly`` property group.

    Returns:
        The value of ``spiral_frame``, or ``"smallpaint"`` while ``reference_scene`` is on: the
        reference scene is authored in smallpaint coordinates, so ``apply_reference_knobs()``
        overwrites the knob (``sync/reference.py:72-83``, SPEC §1).
    """
    return "smallpaint" if settings.reference_scene else settings.spiral_frame


def _reference_scene_off(settings) -> bool:
    """Whether the knob is one that reference mode overwrites (``session.py:78-89``)."""
    return not settings.reference_scene


def _smallpaint_units(settings) -> bool:
    """Whether the core reads the scene in smallpaint units, where ``output_mode`` and
    ``emission_gain`` act (SPEC §6, §8).

    Args:
        settings: the ``scene.painterly`` property group.
    """
    return properties.effective_units(settings) == properties.UNITS_SMALLPAINT


# One activity table, by property name: a property whose entry returns False is drawn inactive,
# because its value has no effect in the current mode. A property that is not in the table is
# always active.
ACTIVITY = {
    # Reference mode forces smallpaint units (`properties.effective_units`), so the Units switch has
    # no effect while it is on.
    "units": _reference_scene_off,
    # In blender units the film divides by emission_gain (SPEC §8), which cancels it for every path,
    # so the gain acts only in smallpaint units. Reference mode overwrites it as well.
    "emission_gain": lambda settings: (
        _reference_scene_off(settings) and _smallpaint_units(settings)
    ),
    # The output mode is ignored in blender units (SPEC §8).
    "output_mode": _smallpaint_units,
    # Reference mode overwrites these four from `apply_reference_knobs()`
    # (`session.py:78-89`, `sync/reference.py:72-83`), so the user's value is not what is rendered.
    "diffuse_gain": _reference_scene_off,
    "ray_epsilon": _reference_scene_off,
    "max_depth": _reference_scene_off,
    "spiral_frame": _reference_scene_off,
    # Lane Length is read only by the lane chain (`src/painterly/scene/integrator.cpp:135`,
    # SPEC §8:287).
    "lane_length": lambda settings: settings.chain == "lane",
    # The GUI threads and the timing noise are read only by the smallpaint_gui chain (SPEC §3).
    "gui_threads": lambda settings: settings.chain == "smallpaint_gui",
    "gui_timing_noise": lambda settings: settings.chain == "smallpaint_gui",
    # The window's memory budget bounds the passes that run at once, which only the chain reads
    # (SPEC §3; V1X-GUISPEED-2).
    "gui_window_memory_mb": lambda settings: settings.chain == "smallpaint_gui",
    # The phase lock applies to the row and lane chains only (SPEC §3,
    # `src/painterly/scene/integrator.cpp:206`).
    "k0_phase_lock_bits": lambda settings: settings.chain in ("row", "lane"),
    # Exposure scales scene-linear output and blender units
    # (`src/painterly/scene/integrator.cpp:313`,
    # SPEC §8); smallpaint's display_referred output ignores it.
    "exposure": lambda settings: (
        settings.output_mode == "scene_linear" or not _smallpaint_units(settings)
    ),
    # The smallpaint spiral frame ignores the extra rotation (`src/painterly/scene/integrator.cpp`,
    # the `spiral_rotation` tooltip; SPEC §1).
    "spiral_rotation": lambda settings: effective_spiral_frame(settings) != "smallpaint",
    # Spiral Object is the object of spiral_frame = object (SPEC §1, `properties.py:167`).
    "spiral_object": lambda settings: effective_spiral_frame(settings) == "object",
}


def property_active(settings, name: str) -> bool:
    """Whether the knob ``name`` affects the current render.

    Args:
        settings: the ``scene.painterly`` property group.
        name: the property name.

    Returns:
        The entry of :data:`ACTIVITY` for ``name``, or True for a name that is not in the table.
    """
    rule = ACTIVITY.get(name)
    return True if rule is None else rule(settings)


def draw_property(layout, settings, name: str, text: str = "") -> None:
    """Draw one property of ``settings`` in a sub-layout that is inactive when it has no effect.

    Args:
        layout: the panel's layout.
        settings: the ``scene.painterly`` property group.
        name: the property name.
        text: the label to show instead of the property's own name, when not empty.
    """
    sub = layout.column()
    sub.active = property_active(settings, name)
    sub.prop(settings, name, text=text)


def draw_socket_group(layout, settings, group: str) -> None:
    """Draw the generated properties of one socket group, in socket order.

    Args:
        layout: the panel's layout.
        settings: the ``scene.painterly`` property group.
        group: the group name, one of ``properties.SOCKET_GROUPS``.
    """
    for name in properties.SOCKET_GROUPS[group]:
        draw_property(layout, settings, name)


class RENDER_PT_painterly_sampling(PainterlyButtonsPanel, bpy.types.Panel):
    """The sampling knobs: chain, lane length, seed and the pass count."""

    bl_label = "Sampling"

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        settings = context.scene.painterly

        draw_socket_group(layout, settings, "Sampling")
        draw_property(layout, settings, "batch")
        draw_property(layout, settings, "threads")


class RENDER_PT_painterly_brush(PainterlyButtonsPanel, bpy.types.Panel):
    """The brush knobs: the spiral frame and the second-dimension mode."""

    bl_label = "Brush"

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        settings = context.scene.painterly

        draw_socket_group(layout, settings, "Brush")
        draw_property(layout, settings, "spiral_object")


# V1X-LIGHTPATHS: the add-on writes these three core knobs from Cycles' Light Paths settings in
# bounce = cycles (session.light_path_knobs), so the Path panel does not draw the copies. It draws
# the Cycles properties they come from, below.
HIDDEN_LIGHT_PATH_SOCKETS = ("filter_glossy", "caustics_reflective", "caustics_refractive")
# The Cycles property of each hidden socket, with the label Cycles' Light Paths panel uses.
CYCLES_LIGHT_PATH_PROPERTIES = (
    ("blur_glossy", "Filter Glossy"),
    ("caustics_reflective", "Reflective Caustics"),
    ("caustics_refractive", "Refractive Caustics"),
)


class RENDER_PT_painterly_path(PainterlyButtonsPanel, bpy.types.Panel):
    """The path knobs: bounces, gains, epsilon and sidedness."""

    bl_label = "Path"

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False

        settings = context.scene.painterly
        for name in properties.SOCKET_GROUPS["Path"]:
            if name not in HIDDEN_LIGHT_PATH_SOCKETS:
                draw_property(layout, settings, name)
        # Cycles' Light Paths values (scene.cycles): the settings Cycles shows in its own panel,
        # which Painterly's engine hides. They act only in bounce = cycles, so they are greyed out
        # otherwise, and in reference mode, which pins the defaults.
        cycles = getattr(context.scene, "cycles", None)
        if cycles is not None:
            column = layout.column()
            column.active = settings.bounce == "cycles" and not settings.reference_scene
            for name, text in CYCLES_LIGHT_PATH_PROPERTIES:
                if hasattr(cycles, name):
                    column.prop(cycles, name, text=text)


class RENDER_PT_painterly_lights(PainterlyButtonsPanel, bpy.types.Panel):
    """The light knobs: emission scale and ghost lights."""

    bl_label = "Lights"

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False

        draw_socket_group(layout, context.scene.painterly, "Lights")


class RENDER_PT_painterly_film(PainterlyButtonsPanel, bpy.types.Panel):
    """The film knobs: units, output mode, exposure and jitter, plus the reference-scene switch."""

    bl_label = "Film"

    def draw_header_preset(self, context):
        presets.PAINTERLY_PT_render_presets.draw_panel_header(self.layout)

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        scene = context.scene
        settings = scene.painterly

        draw_property(layout, settings, "units")
        draw_socket_group(layout, settings, "Film")
        # DOCS-2: the label says the switch replaces the Blender scene with smallpaint's own.
        draw_property(layout, settings, "reference_scene", text="Smallpaint Reference Scene")

        # The display-referred mode reproduces smallpaint only under the display settings of
        # SPEC §8, and only in smallpaint units, and the engine never sets them itself, so the panel
        # offers the operator and warns while the settings differ. The warning and the operator call
        # the same comparison, so the row cannot disagree with the button.
        if (
            _smallpaint_units(settings)
            and settings.output_mode == "display_referred"
            and operators.differing_display_settings(scene)
        ):
            row = layout.row()
            row.alert = True
            row.label(
                text="Display settings differ from smallpaint's: the image will not match its bytes"
            )
        layout.separator()
        layout.operator(operators.PAINTERLY_OT_apply_display_settings.bl_idname)


class VIEWLAYER_PT_painterly_layer_passes_data(bpy.types.Panel):
    """View Layer > Passes > Data: the Cycles data passes Painterly writes (V1X-PASSES).

    The toggles are the view layer's own properties, which Cycles' panels draw too, so a scene
    keeps its passes when it switches between the engines. A pass the native module cannot write
    yet is not drawn (:func:`passes.supported`).
    """

    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "view_layer"
    bl_label = "Data"
    bl_parent_id = PASSES_PARENT_PANEL
    COMPAT_ENGINES = {"PAINTERLY"}

    @classmethod
    def poll(cls, context):
        return context.engine in cls.COMPAT_ENGINES

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        view_layer = context.view_layer
        col = layout.column(heading="Include", align=True)
        col.prop(view_layer, "use_pass_combined")
        for data_pass in passes.DATA_PASSES:
            if passes.supported(data_pass):
                col.prop(view_layer, data_pass.view_layer_property, text=data_pass.name)


class OBJECT_PT_painterly(bpy.types.Panel):
    """Object > Painterly: the analytic sphere and plane settings of a mesh (EXACT-02/03, SPEC §5).

    The sphere's centre is the object's location and its radius is the value typed here. The mesh is
    only the viewport shape, and the object's scale is ignored. The plane is its normal and offset,
    and the object's location and rotation are ignored.
    """

    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "object"
    bl_label = "Painterly"
    COMPAT_ENGINES = {"PAINTERLY"}

    @classmethod
    def poll(cls, context):
        obj = context.object
        return context.engine in cls.COMPAT_ENGINES and obj is not None and obj.type == "MESH"

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        settings = context.object.painterly
        layout.prop(settings, "shape")
        if settings.shape == properties.SHAPE_SPHERE:
            layout.prop(settings, "sphere_radius")
            layout.prop(settings, "ghost")
            layout.label(text="Centre is the object's location; the mesh is only for the viewport.")
        elif settings.shape == properties.SHAPE_PLANE:
            layout.prop(settings, "plane_normal")
            layout.prop(settings, "plane_offset")
            layout.label(text="Location and rotation are ignored; the normal and offset give it.")


# Blender's point and spot light types (Light.type), the lights a ghost sphere is made of (SPEC §5).
GHOST_LIGHT_TYPES = ("POINT", "SPOT")


class DATA_PT_painterly_light(bpy.types.Panel):
    """The Light-data panel of a point or spot light: its ghost flag (V1X-EXACT-04, SPEC §5).

    The flag is ``light.painterly.ghost``. The scene's Ghost Lights switch must also be on for the
    light to be a ghost sphere; the property's description says so as its tooltip.
    """

    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "data"
    bl_label = "Painterly"
    COMPAT_ENGINES = {"PAINTERLY"}

    @classmethod
    def poll(cls, context):
        light = getattr(context, "light", None)
        return (
            context.engine in cls.COMPAT_ENGINES
            and light is not None
            and light.type in GHOST_LIGHT_TYPES
        )

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        layout.prop(context.light.painterly, "ghost")


classes = (
    RENDER_PT_painterly_sampling,
    RENDER_PT_painterly_brush,
    RENDER_PT_painterly_path,
    RENDER_PT_painterly_lights,
    RENDER_PT_painterly_film,
)


class DATA_PT_painterly_camera(bpy.types.Panel):
    """Camera > Painterly: the smallpaint camera switch (V1X-EXACT-05, SPEC §7).

    The switch is the camera's own ``camera.painterly`` property. The panel is drawn only for
    cameras, in the Camera data tab, and only while Painterly is the render engine.
    """

    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "data"
    bl_label = "Painterly"
    COMPAT_ENGINES = {"PAINTERLY"}

    @classmethod
    def poll(cls, context):
        return context.engine in cls.COMPAT_ENGINES and context.camera is not None

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        layout.prop(context.camera.painterly, "smallpaint_camera")
        layout.label(text="Ignores lens, sensor, shift and clip; needs a square image")


# The panels of the View Layer properties (V1X-PASSES), registered after the render panels.
view_layer_classes = (VIEWLAYER_PT_painterly_layer_passes_data,)

# The panels of the Camera data properties (V1X-EXACT-05), registered with the render panels.
camera_classes = (DATA_PT_painterly_camera,)

# The Object-properties panel of V1X-EXACT-02, registered with the others.
object_classes = (OBJECT_PT_painterly,)

# The panels of the Light properties (V1X-EXACT-04), registered after the render panels.
light_data_classes = (DATA_PT_painterly_light,)

# Blender's render panels that Painterly does not use, so it does not lend them to our engine.
EXCLUDE_PANELS = {
    # Decision: Painterly has no simplification stage, so Blender's generic Simplify panel (Max
    # Subdivision, Max Child Particles, Volume Resolution, Normals; Blender 5.2.2
    # `scripts/startup/bl_ui/properties_render.py:1079-1140`) is not lent to our engine.
    "RENDER_PT_simplify",
    # Decision: the engine declares no previews (`__init__.py`: `bl_use_preview = False`), so
    # Blender's Preview panel of the Light tab (Blender 5.2.2
    # `scripts/startup/bl_ui/properties_data_light.py:45-54`) could not fill it; Cycles excludes it
    # too (Cycles' `intern/cycles/blender/addon/ui.py:2557`). Remove this entry when material
    # previews exist.
    "DATA_PT_preview",
}


# SPDX-FileCopyrightText: 2011-2022 Blender Foundation
# SPDX-License-Identifier: Apache-2.0
#
# Copied from Blender v5.2.2 `intern/cycles/blender/addon/ui.py` (Apache-2.0, Blender Foundation),
# with Cycles' exclude set replaced by ours above; see THIRD_PARTY_NOTICES.md.
def get_panels():
    """The Blender panels that are shown for the Painterly engine as well.

    Cycles lends its engine every built-in panel that lists ``BLENDER_RENDER``, except the ones it
    replaces with its own. Painterly has no replacements yet, so it excludes only the panels it
    cannot honour (:data:`EXCLUDE_PANELS`).
    """
    panels = []
    for panel in bpy.types.Panel.__subclasses__():
        # Upstream's two nested `if`s, merged into one for ruff (SIM102); the conditions are
        # unchanged.
        if (
            hasattr(panel, "COMPAT_ENGINES")
            and "BLENDER_RENDER" in panel.COMPAT_ENGINES
            and panel.__name__ not in EXCLUDE_PANELS
        ):
            panels.append(panel)

    return panels


def register() -> None:
    """Register the panels, then lend Painterly the built-in render panels."""
    from bpy.utils import register_class

    for panel in get_panels():
        panel.COMPAT_ENGINES.add("PAINTERLY")
    getattr(bpy.types, PASSES_PARENT_PANEL).COMPAT_ENGINES.add("PAINTERLY")

    for cls in classes + view_layer_classes + camera_classes + object_classes + light_data_classes:
        register_class(cls)


def unregister() -> None:
    """Undo :func:`register`."""
    from bpy.utils import unregister_class

    for cls in classes + view_layer_classes + camera_classes + object_classes + light_data_classes:
        unregister_class(cls)

    for panel in get_panels():
        if "PAINTERLY" in panel.COMPAT_ENGINES:
            panel.COMPAT_ENGINES.remove("PAINTERLY")
    getattr(bpy.types, PASSES_PARENT_PANEL).COMPAT_ENGINES.discard("PAINTERLY")
