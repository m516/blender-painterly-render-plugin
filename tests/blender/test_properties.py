"""The generated properties, panels, presets, operator and version handler of the add-on.

The properties of ``scene.painterly`` are generated from ``_painterly.integrator_sockets()``
(T4.2), so the checks here compare them with that reflection rather than with a second list of
expected values: a knob's default, type, limits and enum items live in the core, and the add-on
may not restate them.
"""

from __future__ import annotations

from pathlib import Path
from types import ModuleType

import _painterly
import bpy
import numpy as np
import pytest
from painterly.sync import reference

from painterly import operators, presets, properties, ui, version_update


def setting_names() -> list[str]:
    """Every property of ``scene.painterly``: the sockets, then the hand-written settings."""
    return [socket["name"] for socket in _painterly.integrator_sockets()] + list(
        properties.HAND_WRITTEN_ANNOTATIONS
    )


@pytest.fixture()
def settings(addon: ModuleType):
    """``scene.painterly``, reset to the generated defaults before and after each test."""
    group = bpy.context.scene.painterly
    for name in setting_names():
        group.property_unset(name)
    yield group
    for name in setting_names():
        group.property_unset(name)


def test_scene_painterly_is_the_registered_group(addon: ModuleType) -> None:
    assert isinstance(bpy.context.scene.painterly, properties.PainterlyRenderSettings)
    assert bpy.context.scene.painterly.bl_rna.identifier == "PainterlyRenderSettings"


def test_every_socket_is_a_property_with_the_reflected_default(settings) -> None:
    """Each socket's name, default and value type come from the reflection, unchanged."""
    for socket in _painterly.integrator_sockets():
        name = socket["name"]
        assert hasattr(settings, name), name
        value = getattr(settings, name)
        if socket["type"] == "vector":
            value = tuple(value)
        elif socket["type"] == "float":
            value = float(value)
        elif socket["type"] == "boolean":
            value = bool(value)
        elif socket["type"] in ("int", "uint"):
            value = int(value)
        assert value == socket["default"], name
        assert isinstance(value, type(socket["default"])) or socket["type"] in ("int", "uint"), name


def test_property_types_follow_the_socket_types(settings) -> None:
    """The RNA type of every generated property is the one its socket type names.

    Blender reports a ``FloatVectorProperty`` as ``FLOAT`` with ``array_length`` 3, so a vector
    socket is checked by both.
    """
    expected_rna_type = {
        "boolean": "BOOLEAN",
        "int": "INT",
        "uint": "INT",
        "float": "FLOAT",
        "enum": "ENUM",
        "vector": "FLOAT",
    }
    for socket in _painterly.integrator_sockets():
        rna = settings.bl_rna.properties[socket["name"]]
        assert rna.type == expected_rna_type[socket["type"]], socket["name"]
        if socket["type"] == "vector":
            assert rna.array_length == 3, socket["name"]


def test_ui_name_and_description_come_from_the_reflection(settings) -> None:
    for socket in _painterly.integrator_sockets():
        rna = settings.bl_rna.properties[socket["name"]]
        assert rna.name == socket["ui_name"], socket["name"]
        assert rna.description == socket["description"], socket["name"]


def test_enum_identifiers_are_the_socket_items_in_order(settings) -> None:
    """The enum items are the socket's identifiers, in the order the reflection reports them."""
    for socket in _painterly.integrator_sockets():
        if socket["type"] != "enum":
            continue
        rna = settings.bl_rna.properties[socket["name"]]
        identifiers = [item.identifier for item in rna.enum_items]
        assert identifiers == socket["enum_items"], socket["name"]
        assert rna.default == socket["default"], socket["name"]


def test_enum_labels_are_the_identifier_in_title_case(settings) -> None:
    """An enum label is the identifier with underscores as spaces, in title case (card T4.2)."""
    for socket in _painterly.integrator_sockets():
        if socket["type"] != "enum":
            continue
        rna = settings.bl_rna.properties[socket["name"]]
        for item in rna.enum_items:
            assert item.name == item.identifier.replace("_", " ").title(), item.identifier


def test_enum_values_round_trip(settings) -> None:
    """Every identifier of every enum socket can be set and read back."""
    for socket in _painterly.integrator_sockets():
        if socket["type"] != "enum":
            continue
        for identifier in socket["enum_items"]:
            setattr(settings, socket["name"], identifier)
            assert getattr(settings, socket["name"]) == identifier
        setattr(settings, socket["name"], socket["default"])


def test_the_spiral_rotation_is_an_euler_vector(settings) -> None:
    """``spiral_rotation`` is the one vector socket with a subtype: an XYZ Euler rotation."""
    rna = settings.bl_rna.properties["spiral_rotation"]
    assert rna.type == "FLOAT"
    assert rna.subtype == "EULER"
    assert rna.array_length == 3

    for socket in _painterly.integrator_sockets():
        if socket["type"] != "vector" or socket["name"] == "spiral_rotation":
            continue
        assert settings.bl_rna.properties[socket["name"]].subtype == "NONE", socket["name"]


def test_int_limits_come_from_the_reflection(settings) -> None:
    """A reflected limit becomes the property's limit, clamped to Blender's int32 range.

    An unreflected limit falls back to Blender's own: 0 for a uint's minimum, and the int32 bound
    on the side the reflection leaves open.
    """
    for socket in _painterly.integrator_sockets():
        if socket["type"] not in ("int", "uint"):
            continue
        rna = settings.bl_rna.properties[socket["name"]]
        low = properties.BLENDER_INT_MIN if socket["type"] == "int" else 0
        expected_min = low if socket["min"] is None else max(low, int(socket["min"]))
        expected_max = (
            properties.BLENDER_INT_MAX
            if socket["max"] is None
            else min(properties.BLENDER_INT_MAX, int(socket["max"]))
        )
        assert rna.hard_min == expected_min, socket["name"]
        assert rna.hard_max == expected_max, socket["name"]


def test_uint_sockets_stay_inside_blender_int32(settings) -> None:
    """A uint socket is a Blender int, so its property is clamped to the int32 range."""
    for socket in _painterly.integrator_sockets():
        if socket["type"] != "uint":
            continue
        rna = settings.bl_rna.properties[socket["name"]]
        assert rna.hard_min == 0, socket["name"]
        assert rna.hard_max == properties.BLENDER_INT_MAX, socket["name"]


def test_int_builder_clamps_an_unreflected_uint_and_a_wide_int() -> None:
    """The int builder itself clamps, not only the limits that the reflection happens to report."""
    unreflected_uint = properties._int_property(
        {
            "name": "u",
            "type": "uint",
            "default": 0,
            "min": None,
            "max": None,
            "soft_min": None,
            "soft_max": None,
            "ui_name": "U",
            "description": "",
        }
    )
    assert unreflected_uint.keywords["min"] == 0
    assert unreflected_uint.keywords["max"] == properties.BLENDER_INT_MAX

    signed = properties._int_property(
        {
            "name": "i",
            "type": "int",
            "default": 0,
            "min": -(2**40),
            "max": 2**40,
            "soft_min": None,
            "soft_max": None,
            "ui_name": "I",
            "description": "",
        }
    )
    assert signed.keywords["min"] == properties.BLENDER_INT_MIN
    assert signed.keywords["max"] == properties.BLENDER_INT_MAX

    limited = properties._int_property(
        {
            "name": "l",
            "type": "uint",
            "default": 1,
            "min": -5.0,
            "max": 22.0,
            "soft_min": None,
            "soft_max": None,
            "ui_name": "L",
            "description": "",
        }
    )
    assert limited.keywords["min"] == 0
    assert limited.keywords["max"] == 22


def test_no_hand_written_property_is_a_socket(settings) -> None:
    """No default is written twice: the hand-written names are exactly the non-knob settings."""
    socket_names = {socket["name"] for socket in _painterly.integrator_sockets()}
    assert not socket_names & set(properties.HAND_WRITTEN_ANNOTATIONS)

    hand_written = set(properties.HAND_WRITTEN_ANNOTATIONS)
    assert set(properties.PainterlyRenderSettings.__annotations__) == socket_names | hand_written


def test_the_hand_written_properties_are_what_the_addon_needs(settings) -> None:
    """The four Blender-only settings and the hidden data version, with their defaults."""
    assert settings.batch == 1
    assert settings.threads == 0
    assert settings.spiral_object is None
    assert settings.reference_scene is False
    # M5-FIX-UNITS: Blender's own units are the default for a Blender scene (SPEC §6).
    assert settings.units == "blender"
    assert settings.data_version == 0
    assert settings.bl_rna.properties["data_version"].is_hidden


def test_batch_and_threads_accept_their_documented_ranges(settings) -> None:
    """``batch`` is at least 1 and ``threads`` at least 0; Blender clamps a value outside them."""
    settings.batch = 4
    settings.threads = 3
    assert (settings.batch, settings.threads) == (4, 3)

    assert settings.bl_rna.properties["batch"].hard_min == 1
    assert settings.bl_rna.properties["threads"].hard_min == 0

    settings.batch = 0
    settings.threads = -1
    assert (settings.batch, settings.threads) == (1, 0)


def test_socket_groups_cover_every_socket_once() -> None:
    """The UI groups partition the sockets, in socket order, as the reflection reports them."""
    reflected = [(socket["group"], socket["name"]) for socket in _painterly.integrator_sockets()]
    grouped = [(group, name) for group, names in properties.SOCKET_GROUPS.items() for name in names]
    assert grouped == reflected


def test_the_five_panels_are_registered(addon: ModuleType) -> None:
    for cls in ui.classes:
        assert getattr(bpy.types, cls.__name__) is cls, cls.__name__
        assert cls.bl_context == "render"
        assert cls.bl_space_type == "PROPERTIES"
        assert cls.bl_region_type == "WINDOW"


def test_one_panel_per_socket_group(addon: ModuleType) -> None:
    """The five panels are the reflection's five groups, in order."""
    labels = [cls.bl_label for cls in ui.classes]
    assert labels == list(properties.SOCKET_GROUPS)


def test_the_panels_poll_for_our_engine(addon: ModuleType) -> None:
    scene = bpy.context.scene
    previous = scene.render.engine
    try:
        scene.render.engine = "PAINTERLY"
        assert bpy.context.engine == "PAINTERLY"
        for cls in ui.classes:
            assert cls.poll(bpy.context), cls.__name__

        scene.render.engine = "BLENDER_EEVEE"
        for cls in ui.classes:
            assert not cls.poll(bpy.context), cls.__name__
    finally:
        scene.render.engine = previous


class RecordingLayout:
    """A stand-in for a panel layout that records the properties it is asked to draw.

    A sub-layout (``row()``, ``column()``) records into the same list as its parent, so a property
    drawn through one is recorded in drawing order as if it had been drawn directly. The flags a
    ``draw`` sets on a layout (``active``, ``alert``, ``use_property_split``,
    ``use_property_decorate``) are plain attributes; the other calls record nothing.
    """

    def __init__(self, properties: list[str] | None = None) -> None:
        self.properties: list[str] = [] if properties is None else properties
        self.use_property_split = False
        self.use_property_decorate = True
        self.active = True
        self.alert = False
        self.emboss = None
        self.operator_context = None

    def prop(self, data, name: str, **kwargs) -> None:  # noqa: ARG002 - Blender's signature
        self.properties.append(name)

    def row(self, **kwargs) -> RecordingLayout:  # noqa: ARG002 - Blender's signature
        return RecordingLayout(self.properties)

    def column(self, **kwargs) -> RecordingLayout:  # noqa: ARG002 - Blender's signature
        return RecordingLayout(self.properties)

    def label(self, text: str = "", **kwargs) -> None:  # noqa: ARG002 - Blender's signature
        pass

    def operator(self, idname: str, **kwargs) -> None:  # noqa: ARG002 - Blender's signature
        pass

    def popover(self, panel: str, **kwargs) -> None:  # noqa: ARG002 - Blender's signature
        pass

    def separator(self) -> None:
        pass


class FakePanel:
    """A stand-in for a panel instance: its ``draw`` only reads ``self.layout``."""

    def __init__(self) -> None:
        self.layout = RecordingLayout()


def test_drawing_a_panel_shows_its_group_in_socket_order(addon: ModuleType) -> None:
    """Each panel draws its socket group in socket order, with split properties."""
    # V1X-LIGHTPATHS: the Path panel does not draw the three core copies of Cycles' Light Paths
    # (they are written from scene.cycles), and it draws those Cycles properties after its group.
    hidden = ("filter_glossy", "caustics_reflective", "caustics_refractive")
    panel_extras = {
        "RENDER_PT_painterly_sampling": ["batch", "threads"],
        "RENDER_PT_painterly_brush": ["spiral_object"],
        "RENDER_PT_painterly_path": ["blur_glossy", "caustics_reflective", "caustics_refractive"],
        "RENDER_PT_painterly_lights": [],
        "RENDER_PT_painterly_film": ["reference_scene"],
    }
    # M5-FIX-UNITS: the Film panel opens with the Units switch, before the film's own knobs.
    panel_prefix = {"RENDER_PT_painterly_film": ["units"]}
    for cls in ui.classes:
        panel = FakePanel()
        cls.draw(panel, bpy.context)
        assert panel.layout.use_property_split
        group = [
            name
            for name in properties.SOCKET_GROUPS[cls.bl_label]
            if not (cls.bl_label == "Path" and name in hidden)
        ]
        assert panel.layout.properties == (
            panel_prefix.get(cls.__name__, []) + group + panel_extras[cls.__name__]
        ), cls.__name__


def test_get_panels_lends_the_render_panels_and_excludes_simplify(addon: ModuleType) -> None:
    """``get_panels()`` is Blender's ``BLENDER_RENDER`` set without our exclude set."""
    panels = ui.get_panels()
    names = {panel.__name__ for panel in panels}

    assert names
    assert "RENDER_PT_simplify" not in names
    assert "RENDER_PT_simplify" in ui.EXCLUDE_PANELS
    assert all("BLENDER_RENDER" in panel.COMPAT_ENGINES for panel in panels)
    assert all("PAINTERLY" in panel.COMPAT_ENGINES for panel in panels)


def test_the_excluded_panel_is_not_lent_to_our_engine(addon: ModuleType) -> None:
    for name in ui.EXCLUDE_PANELS:
        panel = getattr(bpy.types, name)
        assert "PAINTERLY" not in panel.COMPAT_ENGINES, name


def test_unregistering_drops_our_engine_from_the_borrowed_panels(addon: ModuleType) -> None:
    """``ui.unregister()`` removes ``PAINTERLY`` again; ``ui.register()`` puts it back."""
    borrowed = [panel for panel in ui.get_panels() if "PAINTERLY" in panel.COMPAT_ENGINES]
    assert borrowed

    ui.unregister()
    try:
        assert all("PAINTERLY" not in panel.COMPAT_ENGINES for panel in ui.get_panels())
        assert not hasattr(bpy.types, ui.classes[0].__name__)
    finally:
        ui.register()

    assert all("PAINTERLY" in panel.COMPAT_ENGINES for panel in ui.get_panels())


def test_the_preset_menu_has_an_operator_to_draw_its_entries() -> None:
    """``PresetPanel.draw()`` reads ``preset_operator``; without it the popover raises."""
    panel = presets.PAINTERLY_PT_render_presets
    assert panel.preset_operator == "script.execute_preset"
    assert panel.preset_add_operator == presets.PAINTERLY_OT_render_preset_add.bl_idname
    assert panel.preset_subdir == presets.PRESET_SUBDIR


def test_the_preset_menu_lists_the_shipped_preset(addon: ModuleType) -> None:
    """Drawing the menu offers the shipped preset, through the operator it names."""

    class RecordingOperator:
        def __setattr__(self, name, value):
            object.__setattr__(self, name, value)

    class RecordingMenuLayout(RecordingLayout):
        def __init__(self) -> None:
            super().__init__()
            self.operators: list[tuple[str, dict]] = []
            self.emboss = None
            self.operator_context = None

        def column(self, align=False):  # noqa: ARG002 - Blender's signature
            return self

        def row(self, align=False):  # noqa: ARG002 - Blender's signature
            return self

        def operator(self, idname: str, **kwargs):
            self.operators.append((idname, kwargs))
            return RecordingOperator()

        def label(self, text: str = "", **kwargs) -> None:  # noqa: ARG002 - Blender's signature
            pass

        def separator(self) -> None:
            pass

    class MenuStandIn:
        """The menu panel's own attributes, with Blender's ``path_menu`` behind them."""

        layout = RecordingMenuLayout()
        bl_idname = "PAINTERLY_PT_render_presets"
        preset_subdir = presets.PAINTERLY_PT_render_presets.preset_subdir
        preset_operator = presets.PAINTERLY_PT_render_presets.preset_operator
        preset_add_operator = presets.PAINTERLY_PT_render_presets.preset_add_operator
        path_menu = bpy.types.Menu.path_menu

    presets.PAINTERLY_PT_render_presets.draw(MenuStandIn(), bpy.context)

    drawn = [idname for idname, _ in MenuStandIn.layout.operators]
    assert presets.PAINTERLY_PT_render_presets.preset_operator in drawn
    assert presets.PAINTERLY_OT_render_preset_add.bl_idname in drawn


def test_the_preset_path_is_registered(addon: ModuleType) -> None:
    """The add-on's directory is a preset root, and unregistering takes it away again."""

    def preset_directories() -> list[Path]:
        return [Path(path) for path in bpy.utils.preset_paths(presets.PRESET_SUBDIR)]

    assert preset_file().parent in preset_directories()
    assert preset_file().is_file()

    presets.unregister()
    try:
        assert preset_file().parent not in preset_directories()
    finally:
        presets.register()

    assert preset_file().parent in preset_directories()


def test_the_preset_stores_every_setting_that_can_be_stored() -> None:
    """A saved preset carries every socket and every portable hand-written setting."""
    stored = set(presets.PAINTERLY_OT_render_preset_add.preset_values)
    for name in properties.SOCKET_NAMES:
        assert f"painterly.{name}" in stored, name
    assert "painterly.batch" in stored
    assert "painterly.threads" in stored
    assert "painterly.reference_scene" in stored
    assert "painterly.units" in stored
    assert "painterly.spiral_object" not in stored
    assert "painterly.data_version" not in stored


# SPEC §8: the two Smallpaint Reference presets. The menu shows each file name's stem with `_`
# read as a space and without title case, so the names below give the labels "Smallpaint
# Reference" and "Smallpaint Reference Scene (built-in)".
OBJECT_PRESET_NAME = "Smallpaint_Reference.py"
BUILT_IN_PRESET_NAME = "Smallpaint_Reference_Scene_(built-in).py"
PRESET_NAMES = (OBJECT_PRESET_NAME, BUILT_IN_PRESET_NAME)


def preset_file(name: str = BUILT_IN_PRESET_NAME) -> Path:
    """A shipped Smallpaint Reference preset; the built-in scene preset by default."""
    return Path(presets.PRESET_PATH) / "presets" / presets.PRESET_SUBDIR / name


def test_the_shipped_presets_exist() -> None:
    for name in PRESET_NAMES:
        assert preset_file(name).is_file(), name


def test_the_built_in_preset_sets_the_reference_configuration(settings) -> None:
    """The built-in preset selects smallpaint's image chain and reference scene, the scene-linear
    output mode with the Raw view (R7), the display settings that keep the Raw view's bytes (R7),
    and resets the pass count to its default."""
    settings.chain = "lane"
    settings.reference_scene = False
    settings.output_mode = "display_referred"
    settings.passes = 3
    settings.units = "blender"
    view = bpy.context.scene.view_settings
    view.view_transform = "AgX"
    view.look = "AgX - Punchy"
    view.exposure = 0.5
    view.gamma = 2.0
    view.use_curve_mapping = True
    view.use_white_balance = True
    bpy.context.scene.display_settings.display_device = "Display P3"
    bpy.context.scene.render.dither_intensity = 1.0

    path = preset_file()
    exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), {"bpy": bpy})

    assert settings.chain == "image"
    assert settings.reference_scene is True
    # M5-FIX-UNITS: the reference look is smallpaint's units, which the preset sets (SPEC §6).
    assert settings.units == "smallpaint"
    # R7 (Micah, 2026-11-16): scene-linear output, shown with Blender's Raw view transform.
    assert settings.is_property_set("output_mode")
    assert settings.output_mode == "scene_linear"
    assert view.view_transform == "Raw"
    # R7: the other display settings the Raw view's bytes depend on (see the preset's comments).
    assert view.look == "None"
    assert view.exposure == 0.0
    assert view.gamma == 1.0
    assert view.use_curve_mapping is False
    assert view.use_white_balance is False
    assert bpy.context.scene.display_settings.display_device == "sRGB"
    assert bpy.context.scene.render.dither_intensity == 0.0
    # `property_unset()` restores the generated default, so the preset does not pin a pass count.
    assert not settings.is_property_set("passes")
    reflected = {socket["name"]: socket["default"] for socket in _painterly.integrator_sockets()}
    assert settings.passes == reflected["passes"]


@pytest.mark.parametrize("name", PRESET_NAMES)
def test_the_shipped_preset_display_transform_is_the_identity_on_the_unit_range(
    settings, tmp_path: Path, name: str
) -> None:
    """With the preset applied, an 8-bit write of scene-linear values in [0, 1] is the identity:
    the value k/255 is written as byte k for every k in 0..255 (R7: the screen shows smallpaint's
    bytes).

    Blender's ``Image.save_render`` writes an image through the scene's view settings, as it writes
    a render result, so this tests the display path itself. OCIO is not imported directly, because
    the project's bpy has no PyOpenColorIO (``test_sync_image.py``). The file is read back by
    Blender, whose 8-bit pixels are the stored bytes divided by 255.
    """
    scene = bpy.context.scene
    view = scene.view_settings
    display = scene.display_settings
    image_settings = scene.render.image_settings
    saved = (
        view.view_transform,
        view.look,
        view.exposure,
        view.gamma,
        view.use_curve_mapping,
        view.use_white_balance,
        view.white_balance_temperature,
        display.display_device,
        scene.render.dither_intensity,
        image_settings.file_format,
        image_settings.color_depth,
    )
    # A display state that differs from the preset in every setting it pins, so the test fails
    # if the preset leaves any of them as they were. White Balance is on at a non-neutral
    # temperature, so a lost White Balance pin changes the written bytes. The display device is
    # not sRGB, but Image.save_render writes the Raw view's bytes whatever the device (checked
    # with the bundled Blender: sRGB, Display P3, Rec.1886 and Rec.2020 all write the identity
    # ramp), so the device is checked by its value only; the bytes test cannot see that pin.
    view.view_transform = "AgX"
    view.look = "AgX - Punchy"
    view.exposure = 0.5
    view.gamma = 2.0
    view.use_curve_mapping = True
    view.use_white_balance = True
    view.white_balance_temperature = 3000.0
    display.display_device = "Display P3"
    scene.render.dither_intensity = 1.0
    ramp = bpy.data.images.new("painterly_identity_ramp", width=256, height=1, float_buffer=True)
    loaded = None
    try:
        path = preset_file(name)
        exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), {"bpy": bpy})
        assert view.view_transform == "Raw"
        assert view.look == "None"
        assert view.exposure == 0.0
        assert view.gamma == 1.0
        assert view.use_curve_mapping is False
        assert view.use_white_balance is False
        assert display.display_device == "sRGB"
        assert scene.render.dither_intensity == 0.0

        levels = np.arange(256, dtype=np.float32) / np.float32(255.0)
        pixels = np.stack([levels, levels, levels, np.ones_like(levels)], axis=1)
        ramp.pixels.foreach_set(pixels.ravel())
        image_settings.file_format = "PNG"
        image_settings.color_depth = "8"
        written = tmp_path / "identity_ramp.png"
        ramp.save_render(str(written), scene=scene)

        loaded = bpy.data.images.load(str(written), check_existing=False)
        read = np.array(loaded.pixels[:], dtype=np.float32).reshape(-1, 4)
        bytes_out = np.rint(read[:, :3] * 255.0).astype(np.int64)
        for channel in range(3):
            assert np.array_equal(bytes_out[:, channel], np.arange(256)), (
                channel,
                bytes_out[:, channel].tolist(),
            )
    finally:
        if loaded is not None:
            bpy.data.images.remove(loaded)
        bpy.data.images.remove(ramp)
        (
            view.view_transform,
            view.look,
            view.exposure,
            view.gamma,
            view.use_curve_mapping,
            view.use_white_balance,
            view.white_balance_temperature,
            display.display_device,
            scene.render.dither_intensity,
            image_settings.file_format,
            image_settings.color_depth,
        ) = saved


@pytest.mark.parametrize("name", PRESET_NAMES)
def test_the_shipped_preset_touches_no_lights(name: str) -> None:
    """Both presets leave the light knobs alone: the built-in scene carries smallpaint's own
    emission (SPEC §6), and a Blender-object scene keeps its own lamps (SPEC §8, §9)."""
    lights = {
        socket["name"] for socket in _painterly.integrator_sockets() if socket["group"] == "Lights"
    }
    assert lights
    text = preset_file(name).read_text(encoding="utf-8")
    for light in lights:
        assert f"painterly.{light}" not in text, light


def test_the_object_preset_sets_the_reference_configuration(settings) -> None:
    """Choosing "Smallpaint Reference" gives the GUI configuration of SPEC §8 for a scene built
    from Blender objects: the smallpaint_gui chain with 8 threads and noise 4, 50 passes, seed 0,
    smallpaint units, scene-linear output, smallpaint's diffuse gain and spiral frame, a 400x400
    image at 100 %, the Raw view and its display pins, and the built-in checkbox off. The preset
    does not unset ``passes``."""
    # A state that differs from the preset in every setting it names, so a setting the file leaves
    # alone is caught. The pass count is not the generated default (1024), so an unset passes would
    # show as 1024 here.
    settings.chain = "lane"
    settings.reference_scene = True
    settings.units = "blender"
    settings.passes = 3
    settings.seed = 7
    settings.output_mode = "display_referred"
    settings.spiral_frame = "camera"
    settings.diffuse_gain = 1.0
    render = bpy.context.scene.render
    render.resolution_x = 1920
    render.resolution_y = 1080
    render.resolution_percentage = 50
    view = bpy.context.scene.view_settings
    view.view_transform = "AgX"
    view.look = "AgX - Punchy"
    view.exposure = 0.5
    view.gamma = 2.0
    view.use_curve_mapping = True
    view.use_white_balance = True
    bpy.context.scene.display_settings.display_device = "Display P3"
    bpy.context.scene.render.dither_intensity = 1.0

    path = preset_file(OBJECT_PRESET_NAME)
    exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), {"bpy": bpy})

    assert settings.chain == "smallpaint_gui"
    assert settings.gui_threads == 8
    assert settings.gui_timing_noise == 4.0
    # V1X-GUISPEED-2: a speed knob the preset does not name, at its socket default.
    assert settings.gui_window_memory_mb == 1024
    assert settings.passes == 50
    assert settings.seed == 0
    assert settings.units == "smallpaint"
    assert settings.output_mode == "scene_linear"
    # The stored value is float32 (T3.15), and the reference's knobs pin the same float32 value.
    assert settings.diffuse_gain == reference.apply_reference_knobs()["diffuse_gain"]
    # V1X-EXACT-05 (SPEC §1, §8): the camera frame, which is smallpaint's own frame with the camera
    # object at the origin and unrotated.
    assert settings.spiral_frame == "camera"
    assert settings.reference_scene is False
    assert (render.resolution_x, render.resolution_y) == (400, 400)
    assert render.resolution_percentage == 100
    assert view.view_transform == "Raw"
    assert view.look == "None"
    assert view.exposure == 0.0
    assert view.gamma == 1.0
    assert view.use_curve_mapping is False
    assert view.use_white_balance is False
    assert bpy.context.scene.display_settings.display_device == "sRGB"
    assert bpy.context.scene.render.dither_intensity == 0.0


def test_reset_cb_unsets_every_preset_value_before_either_preset_runs(settings) -> None:
    """The preset panel's ``reset_cb`` clears every ``PRESET_VALUES`` setting, so each preset starts
    from the generated defaults, and both presets then give their own values."""
    settings.passes = 3
    settings.reference_scene = True
    settings.chain = "lane"
    settings.seed = 9
    settings.units = "blender"
    presets.PAINTERLY_PT_render_presets.reset_cb(bpy.context, str(preset_file(OBJECT_PRESET_NAME)))
    for path in presets.PRESET_VALUES:
        assert not settings.is_property_set(path.removeprefix("painterly.")), path

    # The built-in preset runs first, so the object preset's own values are what remains.
    for name in (BUILT_IN_PRESET_NAME, OBJECT_PRESET_NAME):
        path = preset_file(name)
        presets.PAINTERLY_PT_render_presets.reset_cb(bpy.context, str(path))
        exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), {"bpy": bpy})
    assert settings.passes == 50
    assert settings.reference_scene is False


class RecordingOperatorContext:
    """The operator's ``self``: records the reports it makes."""

    def __init__(self) -> None:
        self.reports: list[tuple[set[str], str]] = []

    def report(self, level: set[str], message: str) -> None:
        self.reports.append((level, message))


def test_the_operator_applies_smallpaints_display_settings(settings) -> None:
    """The operator sets the Standard view transform, no look, 0 exposure, gamma 1, dither 0."""
    scene = bpy.context.scene
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.exposure = 0.5
    scene.view_settings.gamma = 2.0
    scene.render.dither_intensity = 1.0

    operator = RecordingOperatorContext()
    assert operators.PAINTERLY_OT_apply_display_settings.execute(operator, bpy.context) == {
        "FINISHED"
    }

    assert scene.view_settings.view_transform == "Standard"
    assert scene.view_settings.look == "None"
    assert scene.view_settings.exposure == 0.0
    assert scene.view_settings.gamma == 1.0
    assert scene.render.dither_intensity == 0.0

    assert len(operator.reports) == 1
    level, message = operator.reports[0]
    assert "INFO" in level
    # The report names what it changed; `look` was already "None", so it is not listed.
    for name in ("view_transform", "exposure", "gamma", "dither_intensity"):
        assert name in message, name


def test_the_operator_reports_when_nothing_changes(settings) -> None:
    scene = bpy.context.scene
    # The operator also sets smallpaint units (M5-FIX-UNITS), so "nothing to change" needs them set.
    settings.units = "smallpaint"
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.view_settings.exposure = 0.0
    scene.view_settings.gamma = 1.0
    scene.render.dither_intensity = 0.0

    operator = RecordingOperatorContext()
    assert operators.PAINTERLY_OT_apply_display_settings.execute(operator, bpy.context) == {
        "FINISHED"
    }
    assert len(operator.reports) == 1
    _, message = operator.reports[0]
    assert "already match" in message


# Blender calls a ``version_update`` handler with an argument that is not a scene: bpy 5.2.2 passes
# ``None`` when a file is loaded. The handler must take its scenes from ``bpy.data.scenes``, so the
# tests below pass the same argument instead of a scene, which would hide that (M4-FIX-T4.2a).
VERSION_HANDLER_ARGUMENT = None


@pytest.fixture()
def second_scene(addon: ModuleType):
    """A second scene, as a file saved with more than one scene has; removed after the test."""
    scene = bpy.data.scenes.new("second scene")
    yield scene
    bpy.data.scenes.remove(scene)


def test_the_version_handler_is_registered_and_persistent() -> None:
    assert version_update.do_versions in bpy.app.handlers.version_update
    assert hasattr(version_update.do_versions, "_bpy_persistent")


def test_the_version_handler_upgrades_an_old_file(settings) -> None:
    settings.data_version = 0
    version_update.do_versions(VERSION_HANDLER_ARGUMENT)
    assert settings.data_version == version_update.CURRENT_DATA_VERSION == 1


def test_the_version_handler_upgrades_every_scene(second_scene, settings) -> None:
    """The handler ignores its argument and upgrades each scene of ``bpy.data.scenes``."""
    settings.data_version = 0
    second_scene.painterly.data_version = 0

    version_update.do_versions(VERSION_HANDLER_ARGUMENT)

    assert settings.data_version == version_update.CURRENT_DATA_VERSION == 1
    assert second_scene.painterly.data_version == version_update.CURRENT_DATA_VERSION


def test_the_version_handler_leaves_a_current_or_newer_file(settings) -> None:
    settings.data_version = version_update.CURRENT_DATA_VERSION
    version_update.do_versions(VERSION_HANDLER_ARGUMENT)
    assert settings.data_version == version_update.CURRENT_DATA_VERSION

    settings.data_version = version_update.CURRENT_DATA_VERSION + 1
    version_update.do_versions(VERSION_HANDLER_ARGUMENT)
    assert settings.data_version == version_update.CURRENT_DATA_VERSION + 1


def test_unregistering_the_version_handler_removes_it(addon: ModuleType) -> None:
    version_update.unregister()
    try:
        assert version_update.do_versions not in bpy.app.handlers.version_update
    finally:
        version_update.register()
    assert version_update.do_versions in bpy.app.handlers.version_update


def test_the_camera_smallpaint_switch_is_off_by_default(addon: ModuleType) -> None:
    """``camera.painterly.smallpaint_camera`` exists on every camera and defaults to off."""
    camera_data = bpy.data.cameras.new("EXACT-05 camera")
    try:
        assert camera_data.painterly.smallpaint_camera is False
        camera_data.painterly.smallpaint_camera = True
        assert camera_data.painterly.smallpaint_camera is True
    finally:
        bpy.data.cameras.remove(camera_data)


# --------------------------------------------------------------------------------------------
# V1X-EXACT-02: object.painterly, the analytic sphere settings (SPEC §5).
# --------------------------------------------------------------------------------------------


def test_object_painterly_is_the_registered_group(addon: ModuleType) -> None:
    """``Object.painterly`` is the group, with the sphere and plane settings and their defaults."""
    obj = bpy.data.objects.new("EXACT-02 registered", None)
    try:
        assert isinstance(obj.painterly, properties.PainterlyObjectSettings)
    finally:
        bpy.data.objects.remove(obj)
    assert properties.PainterlyObjectSettings in properties.classes
    assert properties.PainterlyObjectSettings.__annotations__.keys() == {
        "shape",
        "sphere_radius",
        "ghost",
        "plane_normal",
        "plane_offset",
    }


def test_object_painterly_defaults_are_a_mesh_of_radius_one_and_ghost(addon: ModuleType) -> None:
    """A new object is a mesh (no sphere or plane), with radius 1.0, the ghost test on, and the
    plane's default normal (0, 0, 1) and offset 0."""
    obj = bpy.data.objects.new("EXACT-02 defaults", None)
    try:
        assert obj.painterly.shape == "MESH"
        assert obj.painterly.sphere_radius == 1.0
        assert obj.painterly.ghost is True
        assert tuple(obj.painterly.plane_normal) == (0.0, 0.0, 1.0)
        assert obj.painterly.plane_offset == 0.0
        items = [item.identifier for item in obj.painterly.bl_rna.properties["shape"].enum_items]
        assert items == ["MESH", "SPHERE", "PLANE"]
    finally:
        bpy.data.objects.remove(obj)


def test_object_painterly_radius_clamps_negative_values_to_zero(addon: ModuleType) -> None:
    """The hard minimum is 0; the sync rejects a radius that is not above 0."""
    obj = bpy.data.objects.new("EXACT-02 radius", None)
    try:
        obj.painterly.sphere_radius = -2.0
        assert obj.painterly.sphere_radius == 0.0
    finally:
        bpy.data.objects.remove(obj)
