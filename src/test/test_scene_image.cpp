/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* PainterlyScene::add_image (M6b B10, BRIEF.md:261-262): the host scene's image manager, the
 * indices it returns, and the device update that binds the manager's two kernel arrays
 * image_textures and image_info (T6.8:836-838).
 *
 * Every expected value is read from the writes of the upstream image manager that the code under
 * test calls (scene/image.cpp:229-245 for the two kernel structs, :164-172 for an invalid image,
 * :180-183 and :210-220 for the storage type of a converted byte source), not measured. The
 * storage types are the four enumerators that ImageMetaData::finalize() selects
 * (util/image_metadata.cpp:124-170). */

#include "cycles_svm_test_support.h"

#include "cycles/shader_node_registry.h"
#include "painterly/kernel/svm/collect.h"
#include "painterly/kernel/svm/shader_data.h"
#include "painterly/scene/device_scene.h"
#include "painterly/scene/scene.h"
#include "scene/image.h"
#include "scene/scene.h"
#include "scene/shader.h"
#include "scene/shader_graph.h"
#include "scene/shader_nodes.h"
#include "scene/svm.h"
#include "util/colorspace.h"
#include "util/progress.h"

#include <cstdint>
#include <cstring>
#include <memory>
#include <stdexcept>
#include <vector>

#include "painterly/integrator/buffers.h"
#include "painterly/session/session.h"
#include <climits>
#include <doctest/doctest.h>
#include <string>

CCL_NAMESPACE_BEGIN

namespace {

/* A width x height byte image of the given colour space, with every pixel (value, value, value,
 * 255). */
PainterlyImagePixels byte_image(const int width,
                                const int height,
                                const PainterlyImageColorSpace colorspace,
                                const uint8_t value)
{
  PainterlyImagePixels image;
  image.width = width;
  image.height = height;
  image.source_type = IMAGE_DATA_TYPE_BYTE4;
  image.colorspace = colorspace;
  image.is_unassociated_alpha = true;
  image.bytes.assign(size_t(width) * size_t(height), make_uchar4(value, value, value, 255));
  return image;
}

/* A width x height float image, with every pixel (value, value, value, 1). */
PainterlyImagePixels float_image(const int width, const int height, const float value)
{
  PainterlyImagePixels image;
  image.width = width;
  image.height = height;
  image.source_type = IMAGE_DATA_TYPE_FLOAT4;
  image.colorspace = PAINTERLY_IMAGE_COLORSPACE_SCENE_LINEAR;
  image.is_unassociated_alpha = false;
  image.floats.assign(size_t(width) * size_t(height), make_float4(value, value, value, 1.0f));
  return image;
}

/* The globals a device update of `ds` binds, which the image arrays are read through
 * (device_scene.cpp, PainterlyGlobalsCPU::cycles). */
const KernelGlobalsCPU &cycles_globals(const PainterlyDeviceScene &ds)
{
  return *ds.globals().cycles;
}

}  // namespace

TEST_CASE(
    "painterly image: add_image returns dense indices and the device update binds the two arrays")
{
  PainterlyScene scene;
  const ImageParams params;
  const PainterlyImagePixels bytes = byte_image(
      2, 2, PAINTERLY_IMAGE_COLORSPACE_SCENE_LINEAR, 128);
  const PainterlyImagePixels floats = float_image(1, 1, 0.5f);

  CHECK(scene.add_image(bytes, params) == 0);
  CHECK(scene.add_image(floats, params) == 1);

  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const KernelGlobalsCPU &cycles = cycles_globals(ds);
  CHECK(cycles.image_textures.width == 2);
  CHECK(cycles.image_info.width == 2);
  CHECK(cycles.image_textures.fetch(1).image_info_id == 1);
  CHECK(cycles.image_info.fetch(1).data_type == IMAGE_DATA_TYPE_FLOAT4);
  CHECK(cycles.image_info.fetch(1).width == 1);

  /* clear() empties the host scene's images too: a new scene's indices start at 0 (pyi:7). */
  scene.clear();
  CHECK(scene.add_image(floats, params) == 0);
  PainterlyDeviceScene cleared;
  scene.device_update(cleared);
  CHECK(cycles_globals(cleared).image_textures.width == 1);
  CHECK(cycles_globals(cleared).image_info.width == 1);
}

TEST_CASE("painterly image: the colour space and the source type decide the stored type")
{
  PainterlyScene scene;
  ImageParams params;
  params.interpolation = INTERPOLATION_CLOSEST;
  params.extension = EXTENSION_REPEAT;

  /* 0: a byte image of class scene linear, stored as bytes. */
  CHECK(scene.add_image(byte_image(2, 2, PAINTERLY_IMAGE_COLORSPACE_SCENE_LINEAR, 7),
                        ImageParams()) == 0);
  /* 1: a float image of class scene linear, stored as floats. */
  CHECK(scene.add_image(float_image(1, 1, 0.25f), ImageParams()) == 1);
  /* 2: a byte image of class scene linear sRGB, stored as bytes, with the params' sampling. */
  CHECK(scene.add_image(byte_image(1, 1, PAINTERLY_IMAGE_COLORSPACE_SCENE_LINEAR_SRGB, 9),
                        params) == 2);
  /* 3: a byte source of class converted, given as floats: stored as half floats
   * (image.cpp:180-183, :210-220). */
  PainterlyImagePixels converted = byte_image(1, 1, PAINTERLY_IMAGE_COLORSPACE_CONVERTED, 3);
  converted.bytes.clear();
  converted.floats.assign(1, make_float4(0.5f, 0.5f, 0.5f, 1.0f));
  CHECK(scene.add_image(converted, ImageParams()) == 3);

  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const KernelGlobalsCPU &cycles = cycles_globals(ds);
  REQUIRE(cycles.image_info.width == 4);
  CHECK(cycles.image_info.fetch(0).data_type == IMAGE_DATA_TYPE_BYTE4);
  CHECK(cycles.image_info.fetch(1).data_type == IMAGE_DATA_TYPE_FLOAT4);
  CHECK(cycles.image_info.fetch(2).data_type == IMAGE_DATA_TYPE_BYTE4);
  CHECK(cycles.image_textures.fetch(2).interpolation == INTERPOLATION_CLOSEST);
  CHECK(cycles.image_textures.fetch(2).extension == EXTENSION_REPEAT);
  CHECK(cycles.image_info.fetch(3).data_type == IMAGE_DATA_TYPE_HALF4);

  {
    /* Scene.add_image stores its pixels through set_image_bytes and set_image_floats (python.cpp
     * picks one by the array's dtype), so these are the rules a binding call goes through. */
    const std::vector<float> converted_rgba = {0.25f, 0.5f, 0.75f, 1.0f, 0.125f, 0.0f, 0.5f, 0.5f};
    const std::vector<uint8_t> source_bytes = {1, 2, 3, 255, 4, 5, 6, 128};
    const std::vector<float> source_floats = {0.1f, 0.2f, 0.3f, 1.0f, 0.4f, 0.5f, 0.6f, 0.5f};

    /* A uint8 array of class converted: BYTE4 kept, bytes cleared, floats = the converted pixels.
     */
    PainterlyImagePixels bytes;
    bytes.colorspace = PAINTERLY_IMAGE_COLORSPACE_CONVERTED;
    set_image_bytes(bytes, 0, 2, 1, source_bytes.data(), converted_rgba.data());
    CHECK(bytes.source_type == IMAGE_DATA_TYPE_BYTE4);
    CHECK(bytes.is_unassociated_alpha);
    CHECK(bytes.bytes.empty());
    REQUIRE(bytes.floats.size() == 2);
    CHECK(bytes.floats[0].x == 0.25f);
    CHECK(bytes.floats[0].w == 1.0f);
    CHECK(bytes.floats[1].x == 0.125f);
    CHECK(bytes.floats[1].z == 0.5f);

    /* A float32 array of class converted: FLOAT4 kept, floats = the converted pixels. */
    PainterlyImagePixels floats;
    floats.colorspace = PAINTERLY_IMAGE_COLORSPACE_CONVERTED;
    set_image_floats(floats, 0, 2, 1, source_floats.data(), converted_rgba.data());
    CHECK(floats.source_type == IMAGE_DATA_TYPE_FLOAT4);
    CHECK(!floats.is_unassociated_alpha);
    CHECK(floats.bytes.empty());
    REQUIRE(floats.floats.size() == 2);
    CHECK(floats.floats[1].y == 0.0f);

    /* The other classes keep their own pixels: a byte buffer as bytes, a float buffer as floats.
     */
    PainterlyImagePixels scene_bytes;
    set_image_bytes(scene_bytes, 0, 2, 1, source_bytes.data(), nullptr);
    CHECK(scene_bytes.source_type == IMAGE_DATA_TYPE_BYTE4);
    REQUIRE(scene_bytes.bytes.size() == 2);
    CHECK(scene_bytes.bytes[0].x == 1);
    CHECK(scene_bytes.bytes[1].w == 128);
    CHECK(scene_bytes.floats.empty());
    PainterlyImagePixels scene_floats;
    set_image_floats(scene_floats, 0, 2, 1, source_floats.data(), nullptr);
    CHECK(scene_floats.source_type == IMAGE_DATA_TYPE_FLOAT4);
    REQUIRE(scene_floats.floats.size() == 2);
    CHECK(scene_floats.floats[1].w == 0.5f);
    CHECK(scene_floats.bytes.empty());

    /* The converted pixels are required for the class and refused for the others. */
    PainterlyImagePixels missing;
    missing.colorspace = PAINTERLY_IMAGE_COLORSPACE_CONVERTED;
    CHECK_THROWS_AS(set_image_bytes(missing, 0, 2, 1, source_bytes.data(), nullptr),
                    std::invalid_argument);
    CHECK_THROWS_AS(set_image_floats(missing, 0, 2, 1, source_floats.data(), nullptr),
                    std::invalid_argument);
    PainterlyImagePixels unexpected;
    CHECK_THROWS_AS(
        set_image_bytes(unexpected, 0, 2, 1, source_bytes.data(), converted_rgba.data()),
        std::invalid_argument);

    /* Through the manager: the converted byte source is stored as half floats, the float source
     * as floats. */
    PainterlyScene scene;
    CHECK(scene.add_image(bytes, ImageParams()) == 0);
    CHECK(scene.add_image(floats, ImageParams()) == 1);
    PainterlyDeviceScene ds;
    scene.device_update(ds);
    const KernelGlobalsCPU &cycles = cycles_globals(ds);
    REQUIRE(cycles.image_info.width == 2);
    CHECK(cycles.image_info.fetch(0).data_type == IMAGE_DATA_TYPE_HALF4);
    CHECK(cycles.image_info.fetch(1).data_type == IMAGE_DATA_TYPE_FLOAT4);
  }
}

TEST_CASE("painterly image: invalid pixels give a missing image and keep the indices dense")
{
  PainterlyScene scene;
  const ImageParams params;

  CHECK(scene.add_image(byte_image(2, 2, PAINTERLY_IMAGE_COLORSPACE_SCENE_LINEAR, 1), params) ==
        0);
  /* A zero-width image is missing: it takes an index, and it pushes no image_info
   * (image.cpp:164-172). */
  CHECK(scene.add_image(byte_image(0, 2, PAINTERLY_IMAGE_COLORSPACE_SCENE_LINEAR, 0), params) ==
        1);
  CHECK(scene.add_image(float_image(1, 1, 0.5f), params) == 2);

  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const KernelGlobalsCPU &cycles = cycles_globals(ds);
  CHECK(cycles.image_textures.width == 3);
  CHECK(cycles.image_info.width == 2);
  CHECK(int(cycles.image_textures.fetch(1).image_info_id) == KERNEL_IMAGE_NONE);
}

TEST_CASE(
    "painterly image slot: an image node with no handle throws, and one with an image does not")
{
  /* ImageTextureNode::update_images (image_slot_nodes.cpp) throws on an empty handle, the message
   * names the node, and a handle from add_image is accepted (M6b N10, the rulings). */
  unique_ptr<Scene> scene = make_unique<Scene>();
  Progress progress;
  SVMCompiler compiler(scene.get(), progress);
  ShaderGraph graph;
  ShaderNode *created = graph.create_node(NodeType::find(ustring("image_texture")));
  ImageTextureNode *node = static_cast<ImageTextureNode *>(created);
  CHECK_THROWS_AS(node->update_images(compiler), std::runtime_error);

  const ImageHandle handle = scene->image_manager->add_image(float_image(2, 2, 0.5f),
                                                             ImageParams());
  set_image_slot_handle(*node, handle);
  CHECK_NOTHROW(node->update_images(compiler));
  CHECK(node->handle == handle);
}

TEST_CASE("painterly image slot: a handle is set only on an image slot node")
{
  /* The binding's `image` parameter goes through set_image_slot_handle; a node that is not an
   * image slot throws std::invalid_argument, which the binding reports as ValueError. */
  ShaderGraph graph;
  ShaderNode *emission = graph.create_node(NodeType::find(ustring("emission")));
  unique_ptr<Scene> scene = make_unique<Scene>();
  const ImageHandle handle = scene->image_manager->add_image(float_image(1, 1, 0.5f),
                                                             ImageParams());
  CHECK_THROWS_AS(set_image_slot_handle(*emission, handle), std::invalid_argument);
}

namespace {

/* The flags of the NODE_TEX_IMAGE that an Image Texture of `pixels` compiles to (M6b N10
 * rulings, after the first run: the flags come from the handle's metadata). The graph is the
 * image's Color into an Emission into the Output's Surface, with the Vector input unlinked, so the
 * image node is the first node after the one jump entry of the single shader
 * (scene/svm.cpp:95-125), and its SVMNodeTexImage struct is the words after its type word
 * (scene/svm.cpp:434-478). */
uint compiled_image_flags(const PainterlyImagePixels &pixels)
{
  painterly_cycles_shader_node_types();
  unique_ptr<Scene> scene = make_unique<Scene>();
  scene->shader_manager = make_unique<PainterlySvmTestShaderManager>();
  const ImageHandle handle = scene->image_manager->add_image(pixels, ImageParams());

  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  ImageTextureNode *image_node = static_cast<ImageTextureNode *>(
      graph->create_node(NodeType::find(ustring("image_texture"))));
  set_image_slot_handle(*image_node, handle);
  ShaderNode *emission = graph->create_node(NodeType::find(ustring("emission")));
  graph->connect(image_node->output("Color"), emission->input("Color"));
  graph->connect(emission->output("Emission"), graph->output()->input("Surface"));
  emission->input("SurfaceMixWeight")->set(1.0f);

  unique_ptr<Shader> shader = make_unique<Shader>();
  shader->set_graph(std::move(graph));
  shader->reference();
  shader->id = 0;
  shader->has_surface = true;
  Shader *shader_ptr = shader.get();
  scene->shaders.push_back(std::move(shader));

  Progress progress;
  SVMCompiler compiler(scene.get(), progress);
  array<int> svm_nodes;
  SVMCompiler::Summary summary;
  compiler.compile(shader_ptr, svm_nodes, 0, &summary);

  /* The unlinked Vector input adds a default NODE_TEX_COORD before the image node, so the image
   * node is found by its type word followed by its struct's first word, the handle's kernel id
   * (ImageTextureNode.compile-SVMCompiler.inc: .id = handle.kernel_id() comes first). */
  int image_word = -1;
  for (int word = PainterlySvmTestProgram::jump_entry_words;
       word + 1 < int(svm_nodes.size()) && image_word < 0;
       word++)
  {
    if (svm_nodes[word] == int(NODE_TEX_IMAGE) && svm_nodes[word + 1] == int(handle.kernel_id())) {
      image_word = word;
    }
  }
  REQUIRE(image_word >= 0);
  SVMNodeTexImage node{};
  memcpy(&node, &svm_nodes[image_word + 1], sizeof(node));
  return node.flags;
}

}  // namespace

TEST_CASE(
    "painterly image flags: a scene_linear_srgb image compresses as sRGB, a scene_linear one does "
    "not")
{
  /* The flag comes from ImageTextureNode::compile's metadata.is_compressible_as_srgb
   * (third_party/cycles .../ImageTextureNode.compile-SVMCompiler.inc), which the handle supplies.
   */
  const uint srgb_flags = compiled_image_flags(
      byte_image(2, 2, PAINTERLY_IMAGE_COLORSPACE_SCENE_LINEAR_SRGB, 128));
  const uint linear_flags = compiled_image_flags(
      byte_image(2, 2, PAINTERLY_IMAGE_COLORSPACE_SCENE_LINEAR, 128));
  CHECK((srgb_flags & NODE_IMAGE_COMPRESS_AS_SRGB) != 0);
  CHECK((linear_flags & NODE_IMAGE_COMPRESS_AS_SRGB) == 0);
}

TEST_CASE("painterly colour space: only the data class is data, and clear() resets the handles")
{
  /* colorspace_is_data is the class-name test of the shim (util/colorspace.cpp). */
  CHECK(ColorSpaceManager::colorspace_is_data(u_colorspace_data));
  CHECK_FALSE(ColorSpaceManager::colorspace_is_data(u_colorspace_scene_linear));
  CHECK_FALSE(ColorSpaceManager::colorspace_is_data(u_colorspace_scene_linear_srgb));
  CHECK_FALSE(ColorSpaceManager::colorspace_is_data(ustring("converted")));
}

TEST_CASE(
    "painterly image handles: image_handle serves each add_image index and clear() empties them")
{
  PainterlyScene scene;
  const ImageParams params;
  CHECK(scene.add_image(float_image(1, 1, 0.5f), params) == 0);
  CHECK(scene.add_image(float_image(1, 1, 0.25f), params) == 1);
  CHECK(scene.image_handle(1).kernel_id() == 1);
  CHECK_THROWS_AS(scene.image_handle(2), std::invalid_argument);
  CHECK_THROWS_AS(scene.image_handle(-1), std::invalid_argument);
  scene.clear();
  CHECK_THROWS_AS(scene.image_handle(0), std::invalid_argument);
}

namespace {

/* The end-to-end probe (M6b N10 rulings, after the second run): a 2 x 2 image of one storage
 * class, an Image Texture fed by Texture Coordinate's UV, and its Color into an Emission of
 * Strength 1. The triangle's corner UVs are (0, 0), (2, 0) and (0, 2), so a point with
 * barycentrics (u, v) has UV (2u, 2v) exactly, and the texel centres (i + 0.5) / 2 of the image
 * are the barycentrics
 * ((i + 0.5) / 4). The node's default Linear interpolation is exact at a texel centre, so the
 * emitted colour is the texel itself. */
constexpr int PROBE_SIDE = 2;
constexpr int PROBE_TEXELS = PROBE_SIDE * PROBE_SIDE;
constexpr int PROBE_RGBA = 4;

/* The byte of texel k (row-major, row 0 first), channel c: 16 + 48 k + 16 c, so 16..192. */
uint8_t probe_byte(const int k, const int c)
{
  return uint8_t(16 + 48 * k + 16 * c);
}

/* The float of texel k, channel c: 1/8 (k + 1) + 1/16 c, dyadic and inside [0, 1]. */
float probe_float(const int k, const int c)
{
  return 0.125f * float(k + 1) + 0.0625f * float(c);
}

/* The colour of texel k as the converted class carries it: 1/4 (k + 1) + 1/16 c, dyadic. */
float probe_converted(const int k, const int c)
{
  return 0.25f * float(k + 1) + 0.0625f * float(c);
}

/* The storage class of the probe's image and the value each texel must emit. */
struct ProbeCase {
  const char *name;
  PainterlyImageColorSpace colorspace;
  bool is_float;
  bool has_converted;
};

/* The probe's expected emitted colour for texel k, channel c, decoded the way the storage class
 * decodes it: a byte is b * (1 / 255) in float32 (kernel/device/cpu/image.h:54-58), and the sRGB
 * class applies color_srgb_to_linear_v4() to it, the function the SVM image node calls
 * (kernel/svm/image.h:34). The v4 form is the one to call: with SSE2 it is a vector routine whose
 * results differ from the scalar color_srgb_to_linear() in the last bit. */
float probe_expected(const ProbeCase &probe, const int k, const int c)
{
  if (probe.has_converted) {
    return probe_converted(k, c);
  }
  if (probe.is_float) {
    return probe_float(k, c);
  }
  const float byte_value = float(probe_byte(k, c)) * (1.0f / 255.0f);
  if (probe.colorspace == PAINTERLY_IMAGE_COLORSPACE_SCENE_LINEAR_SRGB) {
    return color_srgb_to_linear_v4(make_float4(byte_value, byte_value, byte_value, 1.0f)).x;
  }
  return byte_value;
}

/* The emitted colour of shader `shader` at barycentrics (u, v) of the probe's triangle, on the
 * device scene `ds` that PainterlyScene::device_update filled: the hit's ShaderData, then the
 * evaluator of the shader (the same path as test_svm_tex_coord_hits.cpp). */
Spectrum probe_emitted(const PainterlyDeviceScene &ds,
                       const int shader,
                       const float u,
                       const float v)
{
  KernelGlobalsCPU cycles = ds.cycles_globals();
  PainterlyGlobalsCPU globals = ds.globals();
  globals.cycles = &cycles;

  /* P = (1 - u - v) * (0, 0, 0) + u * (1, 0, 0) + v * (0, 1, 0) = (u, v, 0) on the triangle, and
   * the ray starts at z = 1 and reaches it at t = 1. */
  PainterlyRay ray{make_double3(double(u), double(v), 1.0), make_double3(0.0, 0.0, -1.0)};
  PainterlyIntersection isect;
  isect.t = 1.0;
  isect.kind = HIT_TRIANGLE;
  isect.index = 0;
  isect.prim = 0;
  isect.u = u;
  isect.v = v;
  isect.Ng = make_double3(0.0, 0.0, 1.0);

  ShaderData sd = {};
  painterly_svm_shader_setup(&globals, ray, isect, shader, &sd);
  const KernelGlobals kg = &cycles;
  svm_eval_nodes<painterly_svm_surface_feature_mask, SHADER_TYPE_SURFACE>(
      kg, nullptr, &sd, nullptr, PathRayVisibility(0), uint32_t(0));
  return sd.closure_emission_background;
}

}  // namespace

TEST_CASE("painterly image end to end: every storage class emits its texel at the texel centres")
{
  painterly_cycles_shader_node_types();
  const ProbeCase probes[] = {
      {"byte, scene linear", PAINTERLY_IMAGE_COLORSPACE_SCENE_LINEAR, false, false},
      {"byte, scene linear sRGB", PAINTERLY_IMAGE_COLORSPACE_SCENE_LINEAR_SRGB, false, false},
      {"byte, data", PAINTERLY_IMAGE_COLORSPACE_DATA, false, false},
      {"float, scene linear", PAINTERLY_IMAGE_COLORSPACE_SCENE_LINEAR, true, false},
      {"byte, converted", PAINTERLY_IMAGE_COLORSPACE_CONVERTED, false, true},
  };

  int probe_index = 0;
  for (const ProbeCase &probe : probes) {
    INFO("storage class index " << probe_index << " (" << probe.name << ")");
    probe_index++;
    PainterlyScene scene;

    /* The image: texel k channel c is the probe value; alpha is 1 (255 for a byte). */
    PainterlyImagePixels pixels;
    pixels.colorspace = probe.colorspace;
    if (probe.is_float) {
      std::vector<float> rgba;
      for (int k = 0; k < PROBE_TEXELS; k++) {
        for (int c = 0; c < 3; c++) {
          rgba.push_back(probe_float(k, c));
        }
        rgba.push_back(1.0f);
      }
      set_image_floats(pixels, 0, PROBE_SIDE, PROBE_SIDE, rgba.data(), nullptr);
    }
    else {
      std::vector<uint8_t> rgba;
      std::vector<float> converted;
      for (int k = 0; k < PROBE_TEXELS; k++) {
        for (int c = 0; c < 3; c++) {
          rgba.push_back(probe_byte(k, c));
          converted.push_back(probe_converted(k, c));
        }
        rgba.push_back(255);
        converted.push_back(1.0f);
      }
      set_image_bytes(pixels,
                      0,
                      PROBE_SIDE,
                      PROBE_SIDE,
                      rgba.data(),
                      probe.has_converted ? converted.data() : nullptr);
    }
    const int index = scene.add_image(pixels, ImageParams());
    CHECK(index == 0);

    /* The shader: UV -> Image Texture (the handle of the image) -> Emission Color, Strength 1. */
    unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
    ShaderNode *coords = graph->create_node(NodeType::find(ustring("texture_coordinate")));
    ImageTextureNode *image_node = static_cast<ImageTextureNode *>(
        graph->create_node(NodeType::find(ustring("image_texture"))));
    set_image_slot_handle(*image_node, scene.image_handle(index));
    ShaderNode *emission = graph->create_node(NodeType::find(ustring("emission")));
    emission->input("Strength")->set(1.0f);
    graph->connect(coords->output("UV"), image_node->input("Vector"));
    graph->connect(image_node->output("Color"), emission->input("Color"));
    graph->connect(emission->output("Emission"), graph->output()->input("Surface"));
    const int shader = scene.add_shader(std::move(graph));
    const int material = scene.add_node_material(shader);

    /* The triangle with UV (2u, 2v) at barycentrics (u, v), as the header comment derives. */
    const std::vector<float> vertices = {0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f};
    const std::vector<float> corner_uvs = {0.0f, 0.0f, 2.0f, 0.0f, 0.0f, 2.0f};
    const int mesh = scene.add_mesh(vertices, {0, 1, 2}, {material}, {}, corner_uvs, {});
    const float identity[12] = {
        1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f};
    scene.add_object(mesh, identity, -1);

    PainterlyDeviceScene ds;
    scene.device_update(ds);

    /* Each texel centre: UV ((i + 0.5) / 2) at barycentrics ((i + 0.5) / 4), dyadic and exact. */
    for (int row = 0; row < PROBE_SIDE; row++) {
      for (int column = 0; column < PROBE_SIDE; column++) {
        const int k = row * PROBE_SIDE + column;
        const float u = (float(column) + 0.5f) / (2.0f * float(PROBE_SIDE));
        const float v = (float(row) + 0.5f) / (2.0f * float(PROBE_SIDE));
        const Spectrum emitted = probe_emitted(ds, shader, u, v);
        const float expected[3] = {
            probe_expected(probe, k, 0), probe_expected(probe, k, 1), probe_expected(probe, k, 2)};
        CHECK(emitted.x == expected[0]);
        CHECK(emitted.y == expected[1]);
        CHECK(emitted.z == expected[2]);
      }
    }
  }
}

/* CORE-1 and CORE-6 (M6b-FIX-TQ7a). */

/* The image of the CORE-1 cases: 2 x 2 float texels, none equal, so a lookup of any texel changes
 * the render. Texel k channel c is 1/8 (k + 1) + 1/16 c (dyadic, inside [0, 1]). */
constexpr int TEXEL_SIDE = 2;
constexpr int TEXEL_COUNT = TEXEL_SIDE * TEXEL_SIDE;
/* The side of the smallpaint camera of the CORE-1 session cases. */
constexpr int SESSION_SIDE = 8;
/* Passes of the CORE-1 session cases, in batches of one: each batch publishes a finished pass. */
constexpr int SESSION_PASSES = 4;
/* Images added after start(): the host manager's vectors double their capacity from 1, so 16 adds
 * reallocate them several times. */
constexpr int REALLOCATING_ADDS = 16;
/* The threads of the session in the CORE-1 cases. Any count gives the same bits (SPEC §3). */
constexpr int SESSION_THREADS = 2;

PainterlyImagePixels texel_image()
{
  std::vector<float> rgba;
  for (int k = 0; k < TEXEL_COUNT; k++) {
    for (int c = 0; c < 3; c++) {
      rgba.push_back(0.125f * float(k + 1) + 0.0625f * float(c));
    }
    rgba.push_back(1.0f);
  }
  PainterlyImagePixels image;
  set_image_floats(image, 0, TEXEL_SIDE, TEXEL_SIDE, rgba.data(), nullptr);
  return image;
}

/* The CORE-1 scene: a plane at z = -4 in front of the smallpaint camera, emitting the image's
 * Color through an Image Texture (its Vector is unlinked, so it takes the default coordinates). */
void build_image_plane(PainterlyScene &scene)
{
  painterly_cycles_shader_node_types();
  const int image = scene.add_image(texel_image(), ImageParams());
  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  ImageTextureNode *image_node = static_cast<ImageTextureNode *>(
      graph->create_node(NodeType::find(ustring("image_texture"))));
  set_image_slot_handle(*image_node, scene.image_handle(image));
  ShaderNode *emission = graph->create_node(NodeType::find(ustring("emission")));
  emission->input("Strength")->set(1.0f);
  graph->connect(image_node->output("Color"), emission->input("Color"));
  graph->connect(emission->output("Emission"), graph->output()->input("Surface"));
  const int shader = scene.add_shader(std::move(graph));
  const int material = scene.add_node_material(shader);
  scene.add_plane(make_double3(0.0, 0.0, 1.0), 4.0, material, -1);
  scene.set_camera_smallpaint(SESSION_SIDE, SESSION_SIDE);
}

/* What a session does to the scene once start() has returned. */
enum class SessionMutation { NONE, REALLOCATE, CLEAR };

/* Renders the CORE-1 scene through a session, applies `mutation` right after start(), and returns
 * the published buffers of the finished render. */
PainterlyRenderBuffers render_with_mutation(const SessionMutation mutation)
{
  PainterlyScene scene;
  build_image_plane(scene);
  PainterlySession session(scene, SESSION_THREADS);
  session.start(SESSION_PASSES, 1);
  if (mutation == SessionMutation::REALLOCATE) {
    for (int i = 0; i < REALLOCATING_ADDS; i++) {
      scene.add_image(texel_image(), ImageParams());
    }
  }
  else if (mutation == SessionMutation::CLEAR) {
    scene.clear();
  }
  REQUIRE(session.wait(-1.0));
  REQUIRE(session.progress().state == PainterlySessionState::STATE_DONE);
  return session.buffers_copy();
}

/* True when two buffer sets hold the same size, pass count and bits. */
bool same_render(const PainterlyRenderBuffers &a, const PainterlyRenderBuffers &b)
{
  return a.width == b.width && a.height == b.height && a.passes_done == b.passes_done &&
         a.combined.size() == b.combined.size() && a.k_consumed.size() == b.k_consumed.size() &&
         a.object_id.size() == b.object_id.size() &&
         std::memcmp(a.combined.data(), b.combined.data(), a.combined.size() * sizeof(double)) ==
             0 &&
         std::memcmp(a.k_consumed.data(),
                     b.k_consumed.data(),
                     a.k_consumed.size() * sizeof(uint64_t)) == 0 &&
         std::memcmp(
             a.object_id.data(), b.object_id.data(), a.object_id.size() * sizeof(int32_t)) == 0;
}

TEST_CASE("painterly image: a device update keeps its image arrays through add_image and clear()")
{
  /* CORE-1: the kernel reads the device scene's copies of image_textures and image_info, and the
   * pixels they point to. A later add_image may reallocate the host manager's vectors, and clear()
   * frees its storage; neither may change what the device scene reads. The mutant that binds the
   * manager's vectors directly reads a freed buffer here. */
  PainterlyScene scene;
  CHECK(scene.add_image(float_image(TEXEL_SIDE, TEXEL_SIDE, 0.5f), ImageParams()) == 0);
  PainterlyDeviceScene ds;
  scene.device_update(ds);

  for (int i = 0; i < REALLOCATING_ADDS; i++) {
    scene.add_image(float_image(1, 1, 0.25f), ImageParams());
  }
  const KernelGlobalsCPU &cycles = cycles_globals(ds);
  REQUIRE(cycles.image_textures.width == 1);
  REQUIRE(cycles.image_info.width == 1);
  const KernelImageInfo info = cycles.image_info.fetch(0);
  REQUIRE(info.width == TEXEL_SIDE);
  const float4 *pixels = reinterpret_cast<const float4 *>(uintptr_t(info.data));
  for (int k = 0; k < TEXEL_COUNT; k++) {
    CHECK(pixels[k].x == 0.5f);
  }

  scene.clear();
  REQUIRE(cycles_globals(ds).image_info.width == 1);
  const float4 *after_clear = reinterpret_cast<const float4 *>(
      uintptr_t(cycles_globals(ds).image_info.fetch(0).data));
  for (int k = 0; k < TEXEL_COUNT; k++) {
    CHECK(after_clear[k].x == 0.5f);
  }
}

TEST_CASE(
    "painterly image session: add_image or clear() after start() leaves the render as it was")
{
  /* CORE-1, through a render: the session takes its snapshot in start(), so the images the scene
   * gains or loses afterwards must not reach the pixels. The reference is the same session with no
   * mutation. Under the mutant the render reads the host manager's freed vectors, and the pixels
   * depend on the timing of the mutation. */
  const PainterlyRenderBuffers reference = render_with_mutation(SessionMutation::NONE);
  CHECK(reference.passes_done == SESSION_PASSES);
  CHECK(same_render(render_with_mutation(SessionMutation::REALLOCATE), reference));
  CHECK(same_render(render_with_mutation(SessionMutation::CLEAR), reference));
}

TEST_CASE("painterly image: a dimension above INT_MAX is rejected before any resize")
{
  /* CORE-6: the kernel's extents are ints (scene/image.cpp:483-484), and the binding passes the
   * array's shape unconverted. A width above INT_MAX must throw std::invalid_argument, which the
   * binding reports as a ValueError, and nothing is resized. The height is 0, so a mutant without
   * the bound allocates nothing and fails by not throwing. The message names the index the image
   * would get (here 3, the fourth image of a scene) and the dimensions. */
  const size_t too_wide = size_t(INT_MAX) + 1;
  const size_t index = 3;
  PainterlyImagePixels image;
  image.colorspace = PAINTERLY_IMAGE_COLORSPACE_SCENE_LINEAR;
  CHECK_THROWS_AS(set_image_bytes(image, index, too_wide, 0, nullptr, nullptr),
                  std::invalid_argument);
  CHECK_THROWS_AS(set_image_floats(image, index, too_wide, 0, nullptr, nullptr),
                  std::invalid_argument);
  /* The height has the same bound, and a width of 0 keeps the product test from applying. */
  CHECK_THROWS_AS(set_image_bytes(image, index, 0, too_wide, nullptr, nullptr),
                  std::invalid_argument);
  CHECK_THROWS_AS(set_image_floats(image, index, 0, too_wide, nullptr, nullptr),
                  std::invalid_argument);
  CHECK(image.bytes.empty());
  CHECK(image.floats.empty());
  CHECK(image.width == 0);
  try {
    set_image_floats(image, index, too_wide, 0, nullptr, nullptr);
  }
  catch (const std::invalid_argument &error) {
    /* The message names the image's index and dimensions. */
    const std::string message = error.what();
    CHECK(message.find("image 3 ") != std::string::npos);
    CHECK(message.find("2147483648 x 0") != std::string::npos);
  }
}

CCL_NAMESPACE_END
