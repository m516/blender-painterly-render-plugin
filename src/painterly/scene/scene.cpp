/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#include "painterly/scene/scene.h"

#include <stdexcept>

#include "painterly/scene/device_scene.h"
#include "painterly/scene/svm/shader_manager.h"
#include "scene/image.h"
#include "scene/scene.h"
#include "scene/shader.h"
#include "scene/shader_graph.h"

CCL_NAMESPACE_BEGIN

/* SPEC §9: object_id < 0 means auto, the running count of add_sphere/add_plane/add_object calls.
 */
static int painterly_resolve_object_id(const int requested, int &next_object_id)
{
  const int object_id = (requested < 0) ? next_object_id : requested;
  next_object_id++;
  return object_id;
}

/* BRIEF.md section 1, decision 4: the Cycles host scene lives inside PainterlyScene, with
 * painterly's shader manager, and nothing else. */
PainterlyScene::PainterlyScene() : cycles_(make_unique<Scene>())
{
  cycles_->shader_manager = make_unique<PainterlyShaderManager>();
}

/* ~Scene calls shader_manager->device_free (shim scene.h:57-62), which removes the lookup tables
 * before ~LookupTables asserts that none is left (intern/cycles/scene/tables.cpp:24). */
PainterlyScene::~PainterlyScene() = default;

void PainterlyScene::clear()
{
  materials.clear();
  analytic.clear();
  meshes.clear();
  objects.clear();
  camera = PainterlyCamera();
  background = PainterlyBackground();
  integrator = PainterlyIntegrator();
  next_object_id_ = 0;
  has_spiral_object_ = false;
  spiral_object_rotation_ = PAINTERLY_IDENTITY_3X3;
  /* A material index must not outlive the shaders it names. The next device update frees and
   * rebuilds cycles_->dscene. */
  cycles_->shaders.clear();
  /* The images are the host scene's too: a new scene starts its indices at 0 (the pyi's
   * contract). The next device update rebinds the kernel arrays to the new manager. */
  cycles_->image_manager = make_unique<ImageManager>();
  image_handles_.clear();
}

int PainterlyScene::add_material(const std::vector<KernelPainterlyLobe> &lobes,
                                 const double3 emission)
{
  PainterlyMaterial material;
  material.lobes = lobes;
  material.emission = emission;
  material.validate();
  materials.push_back(material);
  return int(materials.size()) - 1;
}

/* The pixels of `count` RGBA float32 values, row 0 first, as the image's floats. */
static vector<float4> float4_pixels(const float *rgba, const size_t count)
{
  /* RGBA: the four channels of an image, the last axis of the pyi's (H, W, 4). */
  constexpr size_t RGBA_CHANNELS = 4;
  vector<float4> pixels(count);
  for (size_t i = 0; i < count; i++) {
    const float *px = rgba + i * RGBA_CHANNELS;
    pixels[i] = make_float4(px[0], px[1], px[2], px[3]);
  }
  return pixels;
}

/* Scene.add_image's converted pixels must be given exactly for the CONVERTED class
 * (scene/image.h:57-75). */
static void check_converted_pixels(const PainterlyImagePixels &image, const float *converted_rgba)
{
  const bool converted = image.colorspace == PAINTERLY_IMAGE_COLORSPACE_CONVERTED;
  if (converted && converted_rgba == nullptr) {
    throw std::invalid_argument(
        "add_image: the converted colour space needs its converted pixels");
  }
  if (!converted && converted_rgba != nullptr) {
    throw std::invalid_argument(
        "add_image: converted pixels are given only for the converted colour space");
  }
}

void set_image_bytes(PainterlyImagePixels &image,
                     const int width,
                     const int height,
                     const uint8_t *rgba,
                     const float *converted_rgba)
{
  check_converted_pixels(image, converted_rgba);
  constexpr size_t RGBA_CHANNELS = 4;
  const size_t count = size_t(width) * size_t(height);
  image.width = width;
  image.height = height;
  /* A byte buffer is unassociated (blender/image.cpp:62), and its source type is BYTE4 whatever
   * the colour space: a converted byte source is stored as half floats (image.cpp:180-183). */
  image.source_type = IMAGE_DATA_TYPE_BYTE4;
  image.is_unassociated_alpha = true;
  image.bytes.clear();
  image.floats.clear();
  if (converted_rgba != nullptr) {
    /* The converted floats replace the bytes; the source bytes are not kept. */
    image.floats = float4_pixels(converted_rgba, count);
    return;
  }
  image.bytes.resize(count);
  for (size_t i = 0; i < count; i++) {
    const uint8_t *px = rgba + i * RGBA_CHANNELS;
    image.bytes[i] = make_uchar4(px[0], px[1], px[2], px[3]);
  }
}

void set_image_floats(PainterlyImagePixels &image,
                      const int width,
                      const int height,
                      const float *rgba,
                      const float *converted_rgba)
{
  check_converted_pixels(image, converted_rgba);
  const size_t count = size_t(width) * size_t(height);
  image.width = width;
  image.height = height;
  /* A float buffer is not associated (blender/image.cpp:62). */
  image.source_type = IMAGE_DATA_TYPE_FLOAT4;
  image.is_unassociated_alpha = false;
  image.bytes.clear();
  image.floats = float4_pixels(converted_rgba != nullptr ? converted_rgba : rgba, count);
}

int PainterlyScene::add_image(const PainterlyImagePixels &pixels, const ImageParams &params)
{
  /* The Cycles host scene is B2's `cycles_` (BRIEF.md:38-39); its image manager is the one this
   * card adds. Every call adds a new image (image.h:170-175), so the index is the count of images
   * so far: dense from 0, which the pyi promises. Invalid pixels give a missing image whose
   * kernel_id() is still assigned (image.cpp:164-172, 247-254), so a caller's index stays dense.
   * The handle is kept under the same index (M6b N10). */
  const int index = int(image_handles_.size());
  image_handles_.push_back(cycles_->image_manager->add_image(pixels, params));
  return index;
}

const ImageHandle &PainterlyScene::image_handle(const int image) const
{
  if (image < 0 || size_t(image) >= image_handles_.size()) {
    throw std::invalid_argument("PainterlyScene::image_handle: image index out of range");
  }
  return image_handles_[size_t(image)];
}

int PainterlyScene::add_shader(std::unique_ptr<ShaderGraph> graph)
{
  unique_ptr<Shader> shader = make_unique<Shader>();
  /* A null graph is stored as is: the shader manager reports it at device_update (TQ.4 F5).
   * Shader::set_graph would dereference it (scene/shader.cpp:283-312 reads graph->output()). */
  if (graph != nullptr) {
    shader->set_graph(std::move(graph));
  }
  cycles_->shaders.push_back(std::move(shader));
  return int(cycles_->shaders.size()) - 1;
}

int PainterlyScene::add_node_material(const int shader)
{
  if (shader < 0 || size_t(shader) >= cycles_->shaders.size()) {
    throw std::invalid_argument("PainterlyScene::add_node_material: shader index out of range");
  }
  /* Cycles compiles only a referenced shader (SVMCompiler.compile_type.inc:69; BRIEF.md:47-48). */
  cycles_->shaders[size_t(shader)]->reference();
  PainterlyMaterial material;
  material.shader = shader;
  materials.push_back(material);
  return int(materials.size()) - 1;
}

int PainterlyScene::add_sphere(const double3 center,
                               const double radius,
                               const int material,
                               const PainterlySphereIntersection intersection,
                               const int object_id,
                               const KernelPainterlySpotProfile *spot)
{
  PainterlyAnalyticPrimitive prim;
  prim.type = ANALYTIC_SPHERE;
  prim.intersection = intersection;
  prim.material = material;
  prim.object_id = painterly_resolve_object_id(object_id, next_object_id_);
  prim.a = center;
  prim.b = radius;
  if (spot != nullptr) {
    prim.spot = *spot;
  }
  analytic.push_back(prim);
  return int(analytic.size()) - 1;
}

int PainterlyScene::add_plane(const double3 normal,
                              const double d,
                              const int material,
                              const int object_id)
{
  PainterlyAnalyticPrimitive prim;
  prim.type = ANALYTIC_PLANE;
  prim.material = material;
  prim.object_id = painterly_resolve_object_id(object_id, next_object_id_);
  prim.a = normal;
  prim.b = d;
  analytic.push_back(prim);
  return int(analytic.size()) - 1;
}

int PainterlyScene::add_mesh(const std::vector<float> &vertices,
                             const std::vector<uint32_t> &triangles,
                             const std::vector<int> &tri_material,
                             const std::vector<float> &corner_normals,
                             const std::vector<float> &corner_uvs,
                             const std::vector<float> &generated)
{
  PainterlyMesh mesh;
  mesh.vertices = vertices;
  mesh.triangles = triangles;
  mesh.tri_material = tri_material;
  mesh.corner_normals = corner_normals;
  mesh.corner_uvs = corner_uvs;
  mesh.generated = generated;
  mesh.validate();
  meshes.push_back(std::move(mesh));
  return int(meshes.size()) - 1;
}

int PainterlyScene::add_object(const int mesh,
                               const float object_to_world[12],
                               const int object_id)
{
  if (mesh < 0 || size_t(mesh) >= meshes.size()) {
    throw std::invalid_argument("PainterlyScene::add_object: mesh index out of range");
  }
  PainterlyObject object;
  object.mesh = mesh;
  for (int i = 0; i < 12; i++) {
    object.object_to_world[i] = object_to_world[i];
  }
  object.object_id = painterly_resolve_object_id(object_id, next_object_id_);
  objects.push_back(object);
  return int(objects.size()) - 1;
}

void PainterlyScene::set_camera_smallpaint(const int width, const int height)
{
  camera.set_smallpaint(width, height);
}

void PainterlyScene::set_camera_perspective(const int width,
                                            const int height,
                                            const double raster_to_camera[16],
                                            const double camera_to_world[12],
                                            const PainterlyCameraFit fit)
{
  camera.set_projective(
      PAINTERLY_CAMERA_PERSPECTIVE, width, height, raster_to_camera, camera_to_world, fit);
}

void PainterlyScene::set_camera_orthographic(const int width,
                                             const int height,
                                             const double raster_to_camera[16],
                                             const double camera_to_world[12],
                                             const PainterlyCameraFit fit)
{
  camera.set_projective(
      PAINTERLY_CAMERA_ORTHOGRAPHIC, width, height, raster_to_camera, camera_to_world, fit);
}

void PainterlyScene::set_background(const double3 radiance)
{
  background.radiance = radiance;
}

void PainterlyScene::set_background_shader(const int shader)
{
  /* -1 is the constant radiance (BRIEF.md:184), so it is accepted and unbinds. An index is checked
   * here, where the caller chooses it; device_update checks it again, because `background` is a
   * public member and can be written directly. */
  if (shader < -1 || (shader >= 0 && size_t(shader) >= cycles_->shaders.size())) {
    throw std::invalid_argument(
        "PainterlyScene::set_background_shader: shader index out of range");
  }
  /* BRIEF.md:47-48: Cycles compiles a shader only while it is referenced
   * (SVMCompiler.compile_type.inc:69). Binding the same shader twice must not count twice, and
   * nothing else tests the count than non-zero. */
  if (shader >= 0 && shader != background.cycles_shader) {
    cycles_->shaders[size_t(shader)]->reference();
  }
  background.cycles_shader = shader;
}

int PainterlyScene::add_sun(const double3 direction, const double angle, const double3 radiance)
{
  background.add_sun(direction, angle, radiance);
  return int(background.suns.size()) - 1;
}

void PainterlyScene::set_spiral_object(const double rotation[9])
{
  for (int i = 0; i < 9; i++) {
    spiral_object_rotation_[i] = rotation[i];
  }
  has_spiral_object_ = true;
}

CCL_NAMESPACE_END
