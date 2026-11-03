"""X-colour (experiment 013): H1-H4 and the measurements of the pre-registered card T6.8.

Run inside Blender by ``run.sh``:
``blender -b --factory-startup --python probe_blender.py -- results.json``.
Every generated file goes under ``out/``. The decision rules are the README's; this file only
measures and evaluates them. Floats are written as their decimal value next to their float32 bits
(T6.8:1882).
"""

from __future__ import annotations

import datetime
import json
import os
import struct
import sys
import zlib

import bpy
import numpy as np
import PyOpenColorIO as ocio

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import classify  # noqa: E402

OUT = os.path.join(HERE, "out")
RESULTS = os.path.abspath(sys.argv[sys.argv.index("--") + 1])
os.makedirs(OUT, exist_ok=True)

F32 = np.float32
F16 = np.float16
# float32(1) / float32(255): the byte scale of kernel/device/cpu/image.h:54-58 (b * (1/255)).
BYTE_SCALE = F32(1) / F32(255)
REGISTRATION = "2026-10-09, card T6.8 (Opus)"
UV_ORIGIN = (0.5, 0.5)

# H3's 3 x 2 RGBA byte PNG (T6.8 Method step 3): top scanline first in the file.
PNG_TOP = [(255, 0, 0, 255), (0, 128, 255, 128), (7, 10, 13, 0)]
PNG_BOTTOM = [(1, 2, 3, 255), (64, 128, 192, 255), (250, 251, 252, 254)]
# H3(c)'s float image in Image.pixels order (bottom row first), every value as float32.
FLOAT_PIXELS = np.array(
    [
        [(0, 0, 0, 0), (0.1, 0.2, 0.3, 1), (4, 8, 16, 0.25)],
        [(0.25, 0.5, 1, 1), (1 / 3, 2 / 3, 1, 0.5), (0.001, 65504, 0, 1)],
    ],
    dtype=F32,
)


def fv(value):
    """A float as its decimal value and its float32 bit pattern in hex (T6.8:1882)."""
    x = F32(value)
    bits = struct.unpack(">I", struct.pack(">f", float(x)))[0]
    return {"value": float(x), "bits": f"0x{bits:08x}"}


def fvs(values):
    return [fv(v) for v in np.asarray(values, F32).ravel()]


def read_pixels(image):
    """The image's ``pixels`` as a float32 (height, width, 4) array, row 0 first.

    Row 0 is Blender's order: the bottom scanline.
    """
    width, height = image.size
    buf = np.empty(len(image.pixels), F32)
    image.pixels.foreach_get(buf)
    return buf.reshape(height, width, 4)


def write_png(path, rows):
    """A 8-bit RGBA PNG, written with the standard library; ``rows`` are top scanline first."""

    def chunk(tag, data):
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    height = len(rows)
    width = len(rows[0])
    scanlines = b"".join(b"\x00" + bytes(c for px in row for c in px) for row in rows)
    data = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(scanlines))
        + chunk(b"IEND", b"")
    )
    with open(path, "wb") as handle:
        handle.write(data)
    return path


def ocio_rgba(processor, rgb, alpha):
    """PyOpenColorIO's default CPU processor applied to one RGBA pixel, in float32."""
    buf = np.array([rgb[0], rgb[1], rgb[2], alpha], F32)
    processor.applyRGBA(buf)
    return buf[:3]


def config_path():
    return os.path.join(
        bpy.utils.resource_path("LOCAL"), "datafiles", "colormanagement", "config.ocio"
    )


# ---------------------------------------------------------------- H1


def h1(config):
    names = classify.enum_identifiers()
    missing = [name for name in names if config.getColorSpace(name) is None]
    a = True  # the import at the top of this file succeeded, or the run would not reach here
    b = config is not None
    return {
        "a_import_PyOpenColorIO": a,
        "b_config_loads": b,
        "c_enum_count": len(names),
        "c_missing_from_config": missing,
        "supported": bool(a and b and not missing),
    }


# ---------------------------------------------------------------- H2


def h2(module, config):
    table = classify.classification_table(module)
    roles = classify.role_table(module, config)
    classes = [row[2] for row in roles]
    return {
        "roles": [{"role": r, "colorspace": s, "class": c} for r, s, c in roles],
        "classification_table": [{"colorspace": n, "class": c} for n, c in table],
        "supported": classes == ["scene_linear", "scene_linear_srgb", "data"],
    }


# ---------------------------------------------------------------- H3


def h3(config):
    # (a) the byte PNG: Image.pixels row y against PNG scanline 1 - y, as bytes.
    png_path = write_png(os.path.join(OUT, "h3_fixture.png"), [PNG_TOP, PNG_BOTTOM])
    image = bpy.data.images.load(png_path, check_existing=False)
    pixels = read_pixels(image)
    expected = np.array([PNG_BOTTOM, PNG_TOP], np.int64)
    rounded = np.rint(pixels.astype(np.float64) * 255.0).astype(np.int64)
    a_mismatch = int((rounded != expected).sum())
    # (b) measured only: p against float32(b) / float32(255).
    b_mismatch = int((pixels != expected.astype(F32) / F32(255)).sum())
    row0_is_bottom = bool(np.array_equal(rounded[0], np.array(PNG_BOTTOM)))
    bpy.data.images.remove(image)

    # (c) the float image saved as a 32-bit float OpenEXR and loaded again, with the frozen
    # Method step 3 settings: file_format OPEN_EXR, use_half_precision False, nothing else.
    float_image = bpy.data.images.new("h3_float", width=3, height=2, alpha=True, float_buffer=True)
    float_image.pixels.foreach_set(FLOAT_PIXELS.ravel())
    exr_path = os.path.join(OUT, "h3_float.exr")
    float_image.filepath_raw = exr_path
    float_image.file_format = "OPEN_EXR"
    float_image.use_half_precision = False
    float_image.save()
    bpy.data.images.remove(float_image)
    reloaded = bpy.data.images.load(exr_path, check_existing=False)
    back = read_pixels(reloaded)
    bpy.data.images.remove(reloaded)
    c_mismatch = int((back.view(np.uint32) != FLOAT_PIXELS.view(np.uint32)).sum())

    return {
        "a_byte_channels_differing_from_file": a_mismatch,
        "b_measured_channels_p_differs_from_b_over_255": b_mismatch,
        "row0_is_the_bottom_scanline": row0_is_bottom,
        "c_float_channels_with_differing_bits": c_mismatch,
        "float_values_saved": fvs(FLOAT_PIXELS),
        "float_values_loaded": fvs(back),
        "supported": a_mismatch == 0 and c_mismatch == 0,
    }


# ---------------------------------------------------------------- H4 scene and renders


def fresh_scene():
    """An empty scene: an orthographic camera, a black world, and the plane that fills the frame."""
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    scene = bpy.context.scene
    scene.world = None
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 1
    scene.cycles.use_denoising = False
    scene.cycles.pixel_filter_type = "BOX"
    scene.cycles.filter_width = 1.0
    scene.render.resolution_x = 4
    scene.render.resolution_y = 4
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = False
    scene.render.dither_intensity = 0.0
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.view_settings.exposure = 0.0
    scene.view_settings.gamma = 1.0
    scene.render.image_settings.file_format = "OPEN_EXR"
    scene.render.image_settings.color_depth = "32"
    scene.render.image_settings.exr_codec = "NONE"

    camera_data = bpy.data.cameras.new("Camera")
    camera_data.type = "ORTHO"
    camera_data.ortho_scale = 4.0
    camera = bpy.data.objects.new("Camera", camera_data)
    camera.location = (0.0, 0.0, 5.0)
    scene.collection.objects.link(camera)
    scene.camera = camera

    mesh = bpy.data.meshes.new("Plane")
    mesh.from_pydata([(-4, -4, 0), (4, -4, 0), (4, 4, 0), (-4, 4, 0)], [], [(0, 1, 2, 3)])
    plane = bpy.data.objects.new("Plane", mesh)
    scene.collection.objects.link(plane)
    return scene, plane


def build_material(
    plane, image=None, interpolation="Closest", uv=UV_ORIGIN, colour=(0.25, 0.5, 0.75)
):
    """Combine XYZ (u, v, 0) -> Image Texture (Vector) -> Emission (Strength 1) -> Output."""
    material = bpy.data.materials.new("Probe")
    material.use_nodes = True
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    emission = tree.nodes.new("ShaderNodeEmission")
    emission.inputs["Strength"].default_value = 1.0
    tree.links.new(emission.outputs["Emission"], output.inputs["Surface"])
    if image is None:
        emission.inputs["Color"].default_value = (*colour, 1.0)
    else:
        combine = tree.nodes.new("ShaderNodeCombineXYZ")
        combine.inputs["X"].default_value = uv[0]
        combine.inputs["Y"].default_value = uv[1]
        combine.inputs["Z"].default_value = 0.0
        texture = tree.nodes.new("ShaderNodeTexImage")
        texture.image = image
        texture.interpolation = interpolation
        texture.extension = "EXTEND"
        tree.links.new(combine.outputs["Vector"], texture.inputs["Vector"])
        tree.links.new(texture.outputs["Color"], emission.inputs["Color"])
    plane.data.materials.clear()
    plane.data.materials.append(material)


def render_pixels(name):
    """Render the scene and read the 4 x 4 float32 RGBA pixels back from the written OpenEXR."""
    scene = bpy.context.scene
    bpy.ops.render.render(write_still=False)
    path = os.path.join(OUT, f"{name}.exr")
    bpy.data.images["Render Result"].save_render(path, scene=scene)
    image = bpy.data.images.load(path, check_existing=False)
    pixels = read_pixels(image)
    bpy.data.images.remove(image)
    return pixels


def render_case(name, file_path, colourspace, alpha_mode, interpolation, uv, pack):
    """One render of an image file (packed or not). Returns the RGB of the 16 pixels."""
    scene, plane = fresh_scene()
    image = bpy.data.images.load(file_path, check_existing=False)
    image.colorspace_settings.name = colourspace
    image.alpha_mode = alpha_mode
    if pack:
        image.pack()
    build_material(plane, image=image, interpolation=interpolation, uv=uv)
    pixels = render_pixels(f"{name}_{'packed' if pack else 'unpacked'}")
    bpy.data.images.remove(image)
    rgb = pixels[..., :3]
    return {
        "rgb_16_pixels_equal": bool(np.all(rgb == rgb[0, 0])),
        "rgb": fvs(rgb[0, 0]),
    }


def render_control():
    scene, plane = fresh_scene()
    build_material(plane, image=None, colour=(0.25, 0.5, 0.75))
    pixels = render_pixels("h4_control")
    rgb = pixels[..., :3]
    expected = np.array([0.25, 0.5, 0.75], F32)
    return {
        "rgb_16_pixels_equal": bool(np.all(rgb == rgb[0, 0])),
        "rgb": fvs(rgb[0, 0]),
        "expected": fvs(expected),
        "exact": bool(np.array_equal(rgb[0, 0], expected)),
    }


def h4(config, module, h3_pngs, exr_path, e_space, e_b):
    control = render_control()

    # (a) the EXR of H3(c), role scene_linear, texel (1, 0) of Image.pixels.
    texel_a = FLOAT_PIXELS[0][1][:3]
    # (b) the PNG of H3, role data, texel (1, 0): float32(b) * (float32(1) / float32(255)).
    texel_b = np.array(PNG_BOTTOM[1][:3], F32)
    pred_b = texel_b * BYTE_SCALE
    # (c) 1 x 1 PNG (20, 10, 0, 128), role default_byte, Straight: b' = (b * 128) // 255.
    byte_c = [20, 10, 0]
    assoc_c = np.array([(b * 128) // 255 for b in byte_c], F32)
    pred_c = (assoc_c * BYTE_SCALE) * (F32(1) / F32(12.92))
    # (d) 2 x 1 PNG, role default_byte, Linear: red predicted srgb_to_linear(0.5) = 0.214041140
    # (float64).
    srgb_half = 0.214041140

    png_c = write_png(os.path.join(OUT, "h4_c.png"), [[(20, 10, 0, 128)]])
    png_d = write_png(os.path.join(OUT, "h4_d.png"), [[(0, 0, 0, 255), (255, 255, 255, 255)]])

    cases = {}
    for pack in (False, True):
        key = "packed" if pack else "unpacked"
        a = render_case(
            "h4_a", exr_path, "Linear Rec.709", "STRAIGHT", "Closest", (0.5, 0.25), pack
        )
        a["predicted"] = fvs(texel_a)
        a["exact"] = bool(
            a["rgb_16_pixels_equal"]
            and np.array_equal(np.array([x["value"] for x in a["rgb"]], F32), texel_a)
        )
        b = render_case("h4_b", h3_pngs, "Non-Color", "STRAIGHT", "Closest", (0.5, 0.25), pack)
        b["predicted"] = fvs(pred_b)
        b["exact"] = bool(
            b["rgb_16_pixels_equal"]
            and np.array_equal(np.array([x["value"] for x in b["rgb"]], F32), pred_b)
        )
        c = render_case("h4_c", png_c, "sRGB", "STRAIGHT", "Closest", UV_ORIGIN, pack)
        c["predicted"] = fvs(pred_c)
        c["exact"] = bool(
            c["rgb_16_pixels_equal"]
            and np.array_equal(np.array([x["value"] for x in c["rgb"]], F32), pred_c)
        )
        d = render_case("h4_d", png_d, "sRGB", "STRAIGHT", "Linear", UV_ORIGIN, pack)
        red = d["rgb"][0]["value"]
        d["predicted_srgb_to_linear_of_half"] = srgb_half
        d["closer_to_srgb_to_linear_of_half"] = bool(abs(red - srgb_half) < abs(red - 0.5))
        cases[key] = {"a": a, "b": b, "c": c, "d": d}

    # (e) the first converted-class colour space, with the smallest b that separates the
    # predictions.
    e_result = None
    if e_space is not None:
        processor = config.getProcessor(e_space, "scene_linear").getDefaultCPUProcessor()
        png_e = write_png(os.path.join(OUT, "h4_e.png"), [[(e_b, e_b, e_b, 255)]])
        # Half storage: float16(OCIO(float16(b / 255))); float storage: float32(OCIO(b / 255)).
        pred_half = np.array(
            [
                F16(x)
                for x in ocio_rgba(processor, np.full(3, F16(F32(e_b) / F32(255)).astype(F32)), 1.0)
            ],
            F32,
        )
        pred_float = ocio_rgba(processor, np.full(3, F32(e_b) / F32(255), F32), 1.0).astype(F32)
        e_result = {
            "colorspace": e_space,
            "b": e_b,
            "pred_half": fvs(pred_half),
            "pred_float": fvs(pred_float),
        }
        for pack in (False, True):
            key = "packed" if pack else "unpacked"
            e = render_case("h4_e", png_e, e_space, "STRAIGHT", "Closest", UV_ORIGIN, pack)
            e["predicted_half"] = fvs(pred_half)
            e["exact"] = bool(
                e["rgb_16_pixels_equal"]
                and np.array_equal(np.array([x["value"] for x in e["rgb"]], F32), pred_half)
            )
            cases[key]["e"] = e

    # H4(f): the converted class with alpha below 1 (measurement only).
    f_result = None
    if e_space is not None:
        processor = config.getProcessor(e_space, "scene_linear").getDefaultCPUProcessor()
        png_f = write_png(os.path.join(OUT, "h4_f.png"), [[(e_b, e_b, e_b, 128)]])
        c_val = F32(F16(F32(e_b) / F32(255)))
        a_val = F32(F16(F32(128) / F32(255)))
        inv_a = F32(1) / a_val
        f_result = {
            "colorspace": e_space,
            "b": e_b,
            "alpha": fv(a_val),
            "c": fv(c_val),
            "cases": {},
        }
        for mode in ("PREMUL", "STRAIGHT"):
            for pack in (False, True):
                key = f"{mode.lower()}_{'packed' if pack else 'unpacked'}"
                if mode == "PREMUL":
                    cycles_pred = F16(
                        F32(ocio_rgba(processor, np.full(3, c_val * inv_a, F32), a_val)) * a_val
                    )
                    contract_pred = cycles_pred
                else:
                    cycles_pred = F16(
                        F32(
                            ocio_rgba(
                                processor, np.full(3, F32(F16(c_val * a_val)) * inv_a, F32), a_val
                            )
                        )
                        * a_val
                    )
                    contract_pred = F16(
                        F32(F16(ocio_rgba(processor, np.full(3, c_val, F32), a_val))) * a_val
                    )
                rendered = render_case("h4_f", png_f, e_space, mode, "Closest", UV_ORIGIN, pack)
                f_result["cases"][key] = {
                    "rendered": rendered["rgb"],
                    "cycles_pipeline_prediction": fvs(np.array(cycles_pred, F32)),
                    "caller_contract_prediction": fvs(np.array(contract_pred, F32)),
                }

    cases["control"] = control
    supported = bool(control["exact"])
    h4_checks = {}
    for key in ("unpacked", "packed"):
        block = cases[key]
        checks = {
            "a": block["a"]["exact"],
            "b": block["b"]["exact"],
            "c": block["c"]["exact"],
            "d_closer": block["d"]["closer_to_srgb_to_linear_of_half"],
            "e": block.get("e", {}).get("exact") if e_space is not None else None,
        }
        h4_checks[key] = checks
        if not all(v for v in checks.values() if v is not None):
            supported = False
    if e_space is None:
        supported = False
    return {
        "control": control,
        "cases": cases,
        "checks": h4_checks,
        "e": e_result,
        "f": f_result,
        "supported": supported,
    }


def e_selection(module):
    """(e)'s colour space: the first converted-class identifier; b: the smallest b that separates
    the predictions."""
    table = classify.classification_table(module)
    e_space = next((name for name, cls in table if cls == "converted"), None)
    if e_space is None:
        return None, None
    processor = ocio_processor(e_space)
    for b in range(1, 255):
        half = np.array(
            [
                F16(x)
                for x in ocio_rgba(processor, np.full(3, F16(F32(b) / F32(255)).astype(F32)), 1.0)
            ],
            F32,
        )
        flt = ocio_rgba(processor, np.full(3, F32(b) / F32(255), F32), 1.0)
        if not np.array_equal(half, flt.astype(F32)):
            return e_space, b
    return None, None


_PROCESSOR_CONFIG = None


def ocio_processor(colourspace):
    return _PROCESSOR_CONFIG.getProcessor(colourspace, "scene_linear").getDefaultCPUProcessor()


def main():
    global _PROCESSOR_CONFIG
    config = ocio.Config.CreateFromFile(config_path())
    _PROCESSOR_CONFIG = config
    module = classify.load_image_module()

    h1_result = h1(config)
    h2_result = h2(module, config)
    h3_result = h3(config)

    h3_png = os.path.join(OUT, "h3_fixture.png")
    exr_path = os.path.join(OUT, "h3_float.exr")
    e_space, e_b = e_selection(module)
    h4_result = h4(config, module, h3_png, exr_path, e_space, e_b)

    try:
        current = ocio.GetCurrentConfig().getCacheID()
        current_matches = current == config.getCacheID()
    except Exception as error:  # the measurement records the failure instead of stopping
        current_matches = f"unavailable: {error}"

    results = {
        "registration": REGISTRATION,
        "run_date": datetime.date.today().isoformat(),
        "blender_version": bpy.app.version_string,
        "ocio_version": ocio.__version__,
        "H1": h1_result,
        "H2": h2_result,
        "H3": h3_result,
        "H4": h4_result,
        "measurements": {
            "H3_b_channels_p_differs_from_b_over_255": h3_result[
                "b_measured_channels_p_differs_from_b_over_255"
            ],
            "current_config_cache_id_equals_loaded": current_matches,
            "H2_classification_table": h2_result["classification_table"],
            "H4_f": h4_result["f"],
            "H4_e_colorspace_and_b": {"colorspace": e_space, "b": e_b},
        },
    }
    with open(RESULTS, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(results, indent=2, sort_keys=True) + "\n")
    print("X-COLOUR", {k: results[k]["supported"] for k in ("H1", "H2", "H3", "H4")})


main()
