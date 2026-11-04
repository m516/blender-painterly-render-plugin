/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#pragma once

/* PainterlyScene: the host scene, the counterpart of Cycles' Scene at painterly scale (T3.13).
 * It owns the materials, the analytic primitives, the meshes, the objects, the camera, the
 * background and the integrator; PainterlyScene::device_update (device_scene.cpp) is the only
 * bridge to the kernel (docs/architecture.md, "Dependency direction"). The methods mirror the
 * _painterly.pyi Scene API, so the bindings (T3.15) are a thin conversion layer. */

#include <array>
#include <cstdint>
#include <memory>
#include <vector>

#include "painterly/scene/analytic.h"
#include "painterly/scene/background.h"
#include "painterly/scene/camera.h"
#include "painterly/scene/integrator.h"
#include "painterly/scene/material.h"
#include "painterly/scene/mesh.h"
#include "painterly/scene/object.h"

CCL_NAMESPACE_BEGIN

/* The 3x3 identity, row-major. Its single definition: the spiral object's rotation starts here
 * (spiral_object_rotation_), and the spiral frame `smallpaint` is F = I (SPEC §1). The 3x3
 * identity is a mathematical definition (delta(r, c)), not a tuned value. */
constexpr std::array<double, 9> PAINTERLY_IDENTITY_3X3 = {
    1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0};

class ImageHandle;
class ImageParams;
class PainterlyDeviceScene;
class Scene;
class ShaderGraph;
struct PainterlyImagePixels;

/* PainterlyScene owns the Cycles host scene (cycles_, BRIEF.md section 1, decision 4): its shader
 * manager, its shaders and the scratch DeviceScene that device_update writes. The shaders are the
 * only Cycles state a caller sees, through add_shader and add_node_material. */
class PainterlyScene {
 public:
  std::vector<PainterlyMaterial> materials;
  std::vector<PainterlyAnalyticPrimitive> analytic;
  std::vector<PainterlyMesh> meshes;
  std::vector<PainterlyObject> objects;
  PainterlyCamera camera;
  PainterlyBackground background;
  PainterlyIntegrator integrator;

  /* Creates the Cycles host scene with painterly's shader manager. Move-only: the host scene is
   * owned through a unique_ptr. */
  PainterlyScene();
  /* Defined in scene.cpp, where the shim Scene is complete. */
  ~PainterlyScene();
  PainterlyScene(const PainterlyScene &) = delete;
  PainterlyScene &operator=(const PainterlyScene &) = delete;

  /* Empties every list, the shaders and the camera, the background, the integrator, the spiral
   * object and the automatic object-id counter. */
  void clear();

  /* A material with at least one lobe (SPEC §6). Validated by PainterlyMaterial::validate().
   * Returns its index. */
  int add_material(const std::vector<KernelPainterlyLobe> &lobes, const double3 emission);

  /* An image for the shader graphs (BRIEF.md section 2, "B10"). Adds the pixels to the host
   * scene's image manager with the given params (scene/image.h) and returns the image's index into
   * the kernel array image_textures, dense from 0 because every call adds one image. Add images
   * before a device update (the kernel arrays point into the manager's vectors, which a later
   * add_image may move). Invalid pixels give a missing image whose index is still assigned. The
   * handle of every call is kept, so image_handle() can give it to an image node (M6b N10). */
  int add_image(const PainterlyImagePixels &pixels, const ImageParams &params);

  /* The ImageHandle of an index that add_image returned, which an image node takes as its image
   * (the `image` parameter of add_shader). Throws std::invalid_argument for an index that
   * add_image did not return since the last clear(). */
  const ImageHandle &image_handle(int image) const;

  /* A shader graph, compiled at the next device_update (BRIEF.md section 2, "B2"). Returns the
   * shader index, which is also Cycles' shader id (sd->shader). The scene takes ownership of the
   * graph. */
  int add_shader(std::unique_ptr<ShaderGraph> graph);

  /* A material whose lobes and emission come from shader `shader` per hit (BRIEF.md section 1,
   * decision 3). Calls Shader::reference(), because Cycles compiles only a referenced shader.
   * Returns the material index. */
  int add_node_material(int shader);

  /* A sphere (SPEC §5, §9). `intersection` selects smallpaint's ghost quadratic or the exact one.
   * `spot` is nullopt for isotropic emission. Returns the primitive's index. */
  int add_sphere(const double3 center,
                 double radius,
                 int material,
                 PainterlySphereIntersection intersection,
                 int object_id,
                 const KernelPainterlySpotProfile *spot);
  /* A plane n.p + d = 0 (SPEC §9). Returns the primitive's index. */
  int add_plane(const double3 normal, double d, int material, int object_id);

  /* A triangle mesh (see PainterlyMesh for the layouts). corner_uvs and generated are the two
   * optional arrays of M6b B3: a mesh without them has no UV and no Generated attribute. Validated
   * by PainterlyMesh::validate(). Returns its index. */
  int add_mesh(const std::vector<float> &vertices,
               const std::vector<uint32_t> &triangles,
               const std::vector<int> &tri_material,
               const std::vector<float> &corner_normals,
               const std::vector<float> &corner_uvs,
               const std::vector<float> &generated);
  /* An instance of `mesh`: a row-major 3x4 affine object_to_world of 12 floats, exactly as
   * Blender exports it and as Embree receives it (painterly/bvh/embree.h). Returns its index. */
  int add_object(int mesh, const float object_to_world[12], int object_id);

  /* SPEC §7 cameras. The smallpaint camera has no fit and no matrices (D19). */
  void set_camera_smallpaint(int width, int height);
  void set_camera_perspective(int width,
                              int height,
                              const double raster_to_camera[16],
                              const double camera_to_world[12],
                              PainterlyCameraFit fit);
  void set_camera_orthographic(int width,
                               int height,
                               const double raster_to_camera[16],
                               const double camera_to_world[12],
                               PainterlyCameraFit fit);

  /* The constant world radiance seen on a miss (SPEC §6). */
  void set_background(const double3 radiance);
  /* The world shader: a shader index from add_shader, or -1 for the constant radiance of
   * set_background (SPEC §6; BRIEF.md:184-185). Throws std::invalid_argument for an index below
   * -1 or outside cycles_' shader list. The shader is referenced here, so Cycles compiles it
   * (SVMCompiler.compile_type.inc:69); device_update binds it as the shader manager's
   * background_shader. */
  void set_background_shader(int shader);
  /* A sun: `direction` toward the sun, normalized here; `angle` the angular diameter in radians
   * (SPEC §6). Returns its index. */
  int add_sun(const double3 direction, double angle, const double3 radiance);

  /* SPEC §1: the rotation R_obj of spiral_frame `object`, row-major 3x3, double. The caller
   * passes an orthonormal rotation (Blender's matrix_world.to_quaternion().to_matrix(), M5); the
   * core never orthonormalizes. */
  void set_spiral_object(const double rotation[9]);

  /* Writes every kernel-consumed field into ds and rebuilds the Embree scene when the scene has
   * triangles (device_scene.h). Throws std::invalid_argument for a mesh that does not validate, a
   * material index out of range, a singular object transform of an object with triangles, or
   * spiral_frame `object` with no spiral object set. */
  void device_update(PainterlyDeviceScene &ds) const;

 private:
  /* The Cycles host scene this object owns. device_update writes only its scratch dscene: graph
   * finalization and shader numbering are a cache that Cycles fills at the first device update. */
  std::unique_ptr<Scene> cycles_;
  /* The handle of each add_image call, indexed by the index that call returned (M6b N10). */
  std::vector<ImageHandle> image_handles_;
  /* SPEC §9 object ids: the running count of add_sphere/add_plane/add_object calls, used when the
   * caller passes object_id < 0. */
  int next_object_id_ = 0;
  bool has_spiral_object_ = false;
  /* Row-major 3x3, the identity until set_spiral_object is called. */
  std::array<double, 9> spiral_object_rotation_ = PAINTERLY_IDENTITY_3X3;
};

/* Scene.add_image's storage rule (scene/image.h:46-101), the one place that decides an image's
 * source type, alpha association and pixel vectors. The caller sets image.colorspace and gives
 * the (height, width, 4) pixels, row 0 first: a uint8 array is a byte buffer (set_image_bytes),
 * a float32 array a float buffer (set_image_floats). The source type and the alpha association
 * are BlenderImageLoader's (blender/image.cpp:62, :72-91).
 *
 * For PAINTERLY_IMAGE_COLORSPACE_CONVERTED, `converted_rgba` (width * height RGBA float32, row 0
 * first) is required and becomes the floats; the bytes are cleared and the source type is kept, so
 * a converted byte source is still BYTE4 and the manager stores it as HALF4 (image.cpp:180-183,
 * :210-220). For any other class `converted_rgba` must be nullptr. A mismatch throws
 * std::invalid_argument. Declared with a forward-declared image so that this header stays free of
 * shim includes (python.cpp:34). */
void set_image_bytes(PainterlyImagePixels &image,
                     int width,
                     int height,
                     const uint8_t *rgba,
                     const float *converted_rgba);
void set_image_floats(PainterlyImagePixels &image,
                      int width,
                      int height,
                      const float *rgba,
                      const float *converted_rgba);

CCL_NAMESPACE_END
