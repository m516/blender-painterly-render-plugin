/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#include "painterly/scene/scene.h"

#include <algorithm>
#include <climits>
#include <cmath>
#include <cstdint>
#include <mutex>
#include <stdexcept>
#include <string>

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

/* CORE-2: the one place that takes mutex_. It counts the take for the test hook (scene.h). */
std::unique_lock<std::mutex> PainterlyScene::lock_scene() const
{
  std::unique_lock<std::mutex> lock(mutex_);
  lock_acquisitions_++;
  return lock;
}

size_t PainterlyScene::lock_acquisitions() const
{
  const std::lock_guard<std::mutex> lock(mutex_);
  return lock_acquisitions_;
}

void PainterlyScene::set_colour_rows(const float xyz_to_rgb[9], const float rec709_to_rgb[9])
{
  const std::unique_lock<std::mutex> lock = lock_scene();
  std::copy(xyz_to_rgb, xyz_to_rgb + 9, colour_xyz_to_rgb_.begin());
  std::copy(rec709_to_rgb, rec709_to_rgb + 9, colour_rec709_to_rgb_.begin());
  colour_rows_set_ = true;
}

void PainterlyScene::clear()
{
  const std::unique_lock<std::mutex> lock = lock_scene();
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
  colour_rows_set_ = false;
  scene_time_seconds_ = 0.0;
  scene_time_frame_ = 0.0;
  /* A material index must not outlive the shaders it names. The next device update frees and
   * rebuilds cycles_->dscene. */
  cycles_->shaders.clear();
  /* The images are the host scene's too: a new scene starts its indices at 0 (the pyi's
   * contract). The old manager is freed here, so the kernel's image arrays dangle until the next
   * device_update rebinds them to the new manager. No render may start before that. */
  cycles_->image_manager = make_unique<ImageManager>();
  image_handles_.clear();
  /* The IES slots are cleared with the images: the next add_ies starts at slot 0 (V1X-NODES batch
   * 29). */
  cycles_->light_manager->clear();
}

/* V1X-NODES batch 32. The values are stored, not validated against Blender: the add-on computes
 * them (sync/__init__.py scene_time). A NaN or an infinity would make Scene Time's output
 * non-finite in every sample, so it is refused here, where the value is passed in. */
void PainterlyScene::set_time(const double seconds, const double frame)
{
  if (!std::isfinite(seconds) || !std::isfinite(frame)) {
    throw std::invalid_argument("Scene.set_time: seconds and frame must be finite");
  }
  const std::unique_lock<std::mutex> lock = lock_scene();
  scene_time_seconds_ = seconds;
  scene_time_frame_ = frame;
}

int PainterlyScene::add_material(const std::vector<KernelPainterlyLobe> &lobes,
                                 const double3 emission)
{
  const std::unique_lock<std::mutex> lock = lock_scene();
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
  vector<float4> pixels(count);
  for (size_t i = 0; i < count; i++) {
    const float *px = rgba + i * PAINTERLY_RGBA_CHANNELS;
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

/* CORE-6: the pixel count of a width x height image, which add_image will give the index `index`.
 * Each dimension is at most INT_MAX, the extent the kernel's int arrays and KernelImageTexture
 * hold (scene/image.cpp:483-484), and the product is at most SIZE_MAX, so the allocation below can
 * be sized. Throws std::invalid_argument naming the index and the dimensions, so the binding
 * reports a ValueError for an image it cannot hold. With each dimension at most INT_MAX, the
 * product is at most (2^31 - 1)^2 < 2^62, so on a 64-bit size_t the product test never fails; it
 * is kept for a 32-bit size_t, where a product can overflow. */
static size_t painterly_image_pixel_count(const size_t index,
                                          const size_t width,
                                          const size_t height)
{
  if (width > size_t(INT_MAX) || height > size_t(INT_MAX) ||
      (width != 0 && height > SIZE_MAX / width))
  {
    throw std::invalid_argument("add_image: image " + std::to_string(index) + " of " +
                                std::to_string(width) + " x " + std::to_string(height) +
                                " pixels is too large: each dimension must be at most INT_MAX and "
                                "the pixel count must fit in size_t");
  }
  return width * height;
}

void set_image_bytes(PainterlyImagePixels &image,
                     const size_t index,
                     const size_t width,
                     const size_t height,
                     const uint8_t *rgba,
                     const float *converted_rgba)
{
  const size_t count = painterly_image_pixel_count(index, width, height);
  check_converted_pixels(image, converted_rgba);
  image.width = int(width);
  image.height = int(height);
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
    const uint8_t *px = rgba + i * PAINTERLY_RGBA_CHANNELS;
    image.bytes[i] = make_uchar4(px[0], px[1], px[2], px[3]);
  }
}

void set_image_floats(PainterlyImagePixels &image,
                      const size_t index,
                      const size_t width,
                      const size_t height,
                      const float *rgba,
                      const float *converted_rgba)
{
  const size_t count = painterly_image_pixel_count(index, width, height);
  check_converted_pixels(image, converted_rgba);
  image.width = int(width);
  image.height = int(height);
  /* A float buffer is not associated (blender/image.cpp:62). */
  image.source_type = IMAGE_DATA_TYPE_FLOAT4;
  image.is_unassociated_alpha = false;
  image.bytes.clear();
  image.floats = float4_pixels(converted_rgba != nullptr ? converted_rgba : rgba, count);
}

int PainterlyScene::add_image(const PainterlyImagePixels &pixels, const ImageParams &params)
{
  const std::unique_lock<std::mutex> lock = lock_scene();
  /* The Cycles host scene is B2's `cycles_` (BRIEF.md:38-39); its image manager is the one this
   * card adds. Every call adds a new image (image.h:170-175), so the index is the count of images
   * so far: dense from 0, which the pyi promises. Invalid pixels give a missing image whose
   * kernel_id() is still assigned (image.cpp:164-172, 247-254), so a caller's index stays dense.
   * The handle is kept under the same index (M6b N10). */
  const int index = int(image_handles_.size());
  image_handles_.push_back(cycles_->image_manager->add_image(pixels, params));
  return index;
}

int PainterlyScene::add_ies(const std::string &text)
{
  const std::unique_lock<std::mutex> lock = lock_scene();
  return cycles_->light_manager->add_ies(text);
}

bool PainterlyScene::ies_is_valid(const int slot) const
{
  const std::unique_lock<std::mutex> lock = lock_scene();
  return cycles_->light_manager->ies_is_valid(slot);
}

int PainterlyScene::ies_count() const
{
  const std::unique_lock<std::mutex> lock = lock_scene();
  return cycles_->light_manager->slot_count();
}

int PainterlyScene::image_count() const
{
  const std::unique_lock<std::mutex> lock = lock_scene();
  return int(image_handles_.size());
}

ImageHandle PainterlyScene::image_handle(const int image) const
{
  const std::unique_lock<std::mutex> lock = lock_scene();
  if (image < 0 || size_t(image) >= image_handles_.size()) {
    throw std::invalid_argument("PainterlyScene::image_handle: image index out of range");
  }
  return image_handles_[size_t(image)];
}

int PainterlyScene::add_shader(std::unique_ptr<ShaderGraph> graph, const int pass_index)
{
  const std::unique_lock<std::mutex> lock = lock_scene();
  unique_ptr<Shader> shader = make_unique<Shader>();
  /* Cycles' Shader::pass_id (scene/shader.cpp:79), which device_update writes to KernelShader. */
  shader->set_pass_id(pass_index);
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
  const std::unique_lock<std::mutex> lock = lock_scene();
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
  const std::unique_lock<std::mutex> lock = lock_scene();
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
  const std::unique_lock<std::mutex> lock = lock_scene();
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
                             const std::vector<float> &generated,
                             const std::vector<PainterlyMeshAttribute> &attributes,
                             const std::vector<uint8_t> &tri_smooth)
{
  const std::unique_lock<std::mutex> lock = lock_scene();
  PainterlyMesh mesh;
  mesh.vertices = vertices;
  mesh.triangles = triangles;
  mesh.tri_material = tri_material;
  mesh.corner_normals = corner_normals;
  mesh.corner_uvs = corner_uvs;
  mesh.generated = generated;
  mesh.attributes = attributes;
  mesh.tri_smooth = tri_smooth;
  mesh.validate();
  meshes.push_back(std::move(mesh));
  return int(meshes.size()) - 1;
}

int PainterlyScene::add_object(const int mesh,
                               const float object_to_world[12],
                               const int object_id,
                               const double3 color,
                               const double alpha,
                               const int pass_index,
                               const uint32_t random_id)
{
  const std::unique_lock<std::mutex> lock = lock_scene();
  if (mesh < 0 || size_t(mesh) >= meshes.size()) {
    throw std::invalid_argument("PainterlyScene::add_object: mesh index out of range");
  }
  PainterlyObject object;
  object.mesh = mesh;
  for (int i = 0; i < 12; i++) {
    object.object_to_world[i] = object_to_world[i];
  }
  object.object_id = painterly_resolve_object_id(object_id, next_object_id_);
  object.color[0] = float(color.x);
  object.color[1] = float(color.y);
  object.color[2] = float(color.z);
  object.alpha = float(alpha);
  object.pass_index = pass_index;
  object.random_id = random_id;
  objects.push_back(object);
  return int(objects.size()) - 1;
}

/* The live object an index of set_object_transform or remove_object names (V1X-VIEWPORTEDITS).
 * Throws for an index add_object did not return, and for a removed object. The caller holds the
 * scene's mutex. */
static PainterlyObject &painterly_live_object(std::vector<PainterlyObject> &objects,
                                              const int object,
                                              const char *caller)
{
  if (object < 0 || size_t(object) >= objects.size()) {
    throw std::invalid_argument(std::string(caller) + ": object index " + std::to_string(object) +
                                " is out of range");
  }
  PainterlyObject &target = objects[size_t(object)];
  if (target.removed) {
    throw std::invalid_argument(std::string(caller) + ": object " + std::to_string(object) +
                                " was removed");
  }
  return target;
}

void PainterlyScene::set_object_transform(const int object, const float object_to_world[12])
{
  const std::unique_lock<std::mutex> lock = lock_scene();
  PainterlyObject &target = painterly_live_object(
      objects, object, "PainterlyScene::set_object_transform");
  /* The same 3x4 layout add_object stores; device_update reads it at the next update. */
  for (int i = 0; i < 12; i++) {
    target.object_to_world[i] = object_to_world[i];
  }
}

void PainterlyScene::remove_object(const int object)
{
  const std::unique_lock<std::mutex> lock = lock_scene();
  painterly_live_object(objects, object, "PainterlyScene::remove_object").removed = true;
}

void PainterlyScene::set_camera_smallpaint(const int width,
                                           const int height,
                                           const double camera_to_world[12])
{
  const std::unique_lock<std::mutex> lock = lock_scene();
  camera.set_smallpaint(width, height, camera_to_world);
}

namespace {

/* SPEC §7 (R8): the clip must satisfy 0 <= clip_start < clip_end. NaN fails both comparisons,
 * so it is refused too. */
void check_camera_clip(const double clip_start, const double clip_end)
{
  if (!(0.0 <= clip_start && clip_start < clip_end)) {
    throw std::invalid_argument(
        "Scene.set_camera: the clip must satisfy 0 <= clip_start < clip_end");
  }
}

}  // namespace

void PainterlyScene::set_camera_perspective(const int width,
                                            const int height,
                                            const double raster_to_camera[16],
                                            const double camera_to_world[12],
                                            const PainterlyCameraFit fit,
                                            const double clip_start,
                                            const double clip_end)
{
  check_camera_clip(clip_start, clip_end);
  const std::unique_lock<std::mutex> lock = lock_scene();
  camera.set_projective(PAINTERLY_CAMERA_PERSPECTIVE,
                        width,
                        height,
                        raster_to_camera,
                        camera_to_world,
                        fit,
                        clip_start,
                        clip_end);
}

void PainterlyScene::set_camera_orthographic(const int width,
                                             const int height,
                                             const double raster_to_camera[16],
                                             const double camera_to_world[12],
                                             const PainterlyCameraFit fit,
                                             const double clip_start,
                                             const double clip_end)
{
  check_camera_clip(clip_start, clip_end);
  const std::unique_lock<std::mutex> lock = lock_scene();
  camera.set_projective(PAINTERLY_CAMERA_ORTHOGRAPHIC,
                        width,
                        height,
                        raster_to_camera,
                        camera_to_world,
                        fit,
                        clip_start,
                        clip_end);
}

void PainterlyScene::set_background(const double3 radiance)
{
  const std::unique_lock<std::mutex> lock = lock_scene();
  background.radiance = radiance;
}

void PainterlyScene::set_background_shader(const int shader)
{
  const std::unique_lock<std::mutex> lock = lock_scene();
  /* -1 is the constant radiance (BRIEF.md:184), so it is accepted and unbinds. An index is checked
   * here, where the caller chooses it; device_update checks it again, because `background` is a
   * public member and can be written directly. */
  if (shader < -1 || (shader >= 0 && size_t(shader) >= cycles_->shaders.size())) {
    throw std::invalid_argument(
        "PainterlyScene::set_background_shader: shader index out of range");
  }
  /* BRIEF.md:47-48: Cycles compiles a shader only while it is referenced
   * (SVMCompiler.compile_type.inc:69). Binding the same shader twice must not count twice, and
   * nothing else tests the count than non-zero. CORE-3: the previous world shader is dereferenced
   * before the new one is referenced, and unbinding (-1) dereferences it, so a replaced world
   * shader is no longer compiled. The previous index is checked as the new one is: the field can
   * have been written directly. */
  if (shader != background.cycles_shader) {
    const int previous = background.cycles_shader;
    if (previous >= 0 && size_t(previous) < cycles_->shaders.size()) {
      cycles_->shaders[size_t(previous)]->dereference();
    }
    if (shader >= 0) {
      cycles_->shaders[size_t(shader)]->reference();
    }
  }
  background.cycles_shader = shader;
}

int PainterlyScene::add_sun(const double3 direction, const double angle, const double3 radiance)
{
  const std::unique_lock<std::mutex> lock = lock_scene();
  background.add_sun(direction, angle, radiance);
  return int(background.suns.size()) - 1;
}

void PainterlyScene::set_spiral_object(const double rotation[9])
{
  const std::unique_lock<std::mutex> lock = lock_scene();
  for (int i = 0; i < 9; i++) {
    spiral_object_rotation_[i] = rotation[i];
  }
  has_spiral_object_ = true;
}

CCL_NAMESPACE_END
