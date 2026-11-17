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
#include <mutex>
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

/* The channels of one image pixel: RGBA, the last axis of the (H, W, 4) pixels that
 * Scene.add_image takes (set_image_bytes, set_image_floats). Its single definition in the core
 * (CORE-7): a count of channels, not a tuned value. */
constexpr size_t PAINTERLY_RGBA_CHANNELS = 4;

class ImageHandle;
class ImageParams;
class PainterlyDeviceScene;
class Scene;
class ShaderGraph;
struct PainterlyImagePixels;

/* PainterlyScene owns the Cycles host scene (cycles_, BRIEF.md section 1, decision 4): its shader
 * manager, its shaders and the scratch DeviceScene that device_update writes. The shaders are the
 * only Cycles state a caller sees, through add_shader and add_node_material.
 *
 * Thread safety (CORE-2): one mutex serializes device_update and every mutator (add_*, set_*,
 * clear), and image_handle. The binding releases the GIL during Session.start, which calls
 * device_update, so another Python thread may mutate the scene at the same time; the lock keeps
 * the two apart. The public lists below are read by device_update under the lock, and a caller
 * that edits them directly (the tests do, and nothing else does) must not do so while another
 * thread runs a method of this class. */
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
   * object, the colour rows (back to Linear Rec.709) and the automatic object-id counter. Images
   * are cleared too, but a device scene that was updated before keeps the pixels it copied
   * (CORE-1). */
  void clear();

  /* V1X-NODES batch 32: the scene's current time, for Scene Time (kernel/svm/scene_time.h).
   * `frame` is the subframe-aware frame and `seconds` the frame's time in seconds, both computed
   * by the add-on (Blender's FRA2TIME, the same quantity as Cycles'
   * BlenderSync::sync_scene_attributes, blender/sync.cpp:598-604). Both are stored together, so a
   * render never reads a half-updated pair, and written into kernel_data.scene_time at the next
   * device_update. The values are reset to 0 by clear(). Throws std::invalid_argument for a
   * non-finite value, before anything is stored. Takes the scene's mutex (CORE-2). */
  void set_time(double seconds, double frame);

  /* A material with at least one lobe (SPEC §6). Validated by PainterlyMaterial::validate().
   * Returns its index. */
  int add_material(const std::vector<KernelPainterlyLobe> &lobes, const double3 emission);

  /* An image for the shader graphs (BRIEF.md section 2, "B10"). Adds the pixels to the host
   * scene's image manager with the given params (scene/image.h) and returns the image's index into
   * the kernel array image_textures, dense from 0 because every call adds one image. device_update
   * copies the image arrays and shares the pixel storage (CORE-1), so a later add_image or clear()
   * does not change what a running render reads: the render reads its own copies. An image added
   * after an update is seen by the next update. Invalid pixels give a missing image whose index is
   * still assigned. The handle of every call is kept, so image_handle() can give it to an image
   * node (M6b N10). */
  int add_image(const PainterlyImagePixels &pixels, const ImageParams &params);

  /* The number of images since the last clear(): the index that the next add_image returns. The
   * binding names it in the error of an image too large to hold (CORE-6). */
  int image_count() const;

  /* An IES light profile (V1X-NODES batch 29; Cycles' LightManager::add_ies,
   * scene/light.cpp:1551-1589). `text` is the raw bytes of an IES file (LM-63 text), which the
   * core parses with the vendored IESFile. Returns the slot, dense from 0 since the last clear():
   * equal bytes give the same slot, and an empty or unparsable text takes an invalid slot
   * (ies_is_valid is false for it). */
  int add_ies(const std::string &text);
  /* True when the slot's table parsed. Throws std::invalid_argument for a slot that add_ies did
   * not return since the last clear(). */
  bool ies_is_valid(int slot) const;
  /* The number of slots since the last clear(): the index that the next add_ies returns. */
  int ies_count() const;

  /* The ImageHandle of an index that add_image returned, which an image node takes as its image
   * (the `image` parameter of add_shader). Returned by value, so the lock covers the copy
   * (CORE-2). Throws std::invalid_argument for an index that add_image did not return since the
   * last clear(). */
  ImageHandle image_handle(int image) const;

  /* A shader graph, compiled at the next device_update (BRIEF.md section 2, "B2"). Returns the
   * shader index, which is also Cycles' shader id (sd->shader). The scene takes ownership of the
   * graph. pass_index is the shader's Material Index (Cycles' Shader::pass_id, R10): 0 unless
   * the caller passes one. */
  int add_shader(std::unique_ptr<ShaderGraph> graph, int pass_index = 0);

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
   * optional arrays of M6b B3: a mesh without them has no UV and no Generated attribute.
   * tri_smooth is the per-triangle smooth flag (SMOOTHFLAG; 1 smooth, 0 flat, empty to infer it
   * from the corner normals, PainterlyMesh::tri_smooth). Validated by PainterlyMesh::validate().
   * Returns its index. */
  int add_mesh(const std::vector<float> &vertices,
               const std::vector<uint32_t> &triangles,
               const std::vector<int> &tri_material,
               const std::vector<float> &corner_normals,
               const std::vector<float> &corner_uvs,
               const std::vector<float> &generated,
               const std::vector<PainterlyMeshAttribute> &attributes = {},
               const std::vector<uint8_t> &tri_smooth = {});
  /* An instance of `mesh`: a row-major 3x4 affine object_to_world of 12 floats, exactly as
   * Blender exports it and as Embree receives it (painterly/bvh/embree.h). Returns its index.
   * color, alpha, pass_index and random_id are what Object Info reads (R10, V1X-OBJINFO): the
   * defaults are Cycles' socket defaults, which read zero. random_id is unsigned (Cycles' Random
   * ID). */
  int add_object(int mesh,
                 const float object_to_world[12],
                 int object_id,
                 double3 color = make_double3(0.0, 0.0, 0.0),
                 double alpha = 0.0,
                 int pass_index = 0,
                 uint32_t random_id = 0);
  /* Incremental edits for the viewport (V1X-VIEWPORTEDITS, R10). Both take an index that
   * add_object returned: an unknown index, or a removed one, throws std::invalid_argument.
   * set_object_transform replaces the object's object_to_world (the row-major 3x4 of add_object).
   * remove_object is a tombstone: the object is no longer intersected, and its index is never
   * reused, so no other index moves and add_object keeps returning one more than the largest index
   * so far. Removing a removed object throws. Both take the scene's mutex (CORE-2). */
  void set_object_transform(int object, const float object_to_world[12]);
  void remove_object(int object);

  /* SPEC §7 cameras. The smallpaint camera has no fit (D19). Without camera_to_world (nullptr) its
   * rays stay in smallpaint space; with a row-major 3x4 camera_to_world (the camera object's world
   * transform) they follow the object (SPEC §7). The perspective and orthographic cameras take the
   * clip (clip_start, clip_end) of SPEC §7 (R8): throws std::invalid_argument unless
   * 0 <= clip_start < clip_end. The defaults (0, 1e30) clip nothing.
   */
  void set_camera_smallpaint(int width, int height, const double camera_to_world[12] = nullptr);
  void set_camera_perspective(int width,
                              int height,
                              const double raster_to_camera[16],
                              const double camera_to_world[12],
                              PainterlyCameraFit fit,
                              double clip_start = 0.0,
                              double clip_end = 1.0e30);
  void set_camera_orthographic(int width,
                               int height,
                               const double raster_to_camera[16],
                               const double camera_to_world[12],
                               PainterlyCameraFit fit,
                               double clip_start = 0.0,
                               double clip_end = 1.0e30);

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

  /* V1X-COLOUR-ROWS (R6): the scene-linear working space's colour rows, row-major 3x3, as
   * Cycles derives them from OCIO (scene/shader.cpp:995-1023). xyz_to_rgb[i] is xyz_to_r,
   * xyz_to_g, xyz_to_b (i = 0, 1, 2) and rec709_to_rgb[i] is rec709_to_r, rec709_to_g,
   * rec709_to_b. The core derives rgb_to_y, white_xyz and the thin-film table from them at
   * device_update. Until a call and after clear(), the rows are the textbook Linear Rec.709 ones.
   * The values are copied. */
  void set_colour_rows(const float xyz_to_rgb[9], const float rec709_to_rgb[9]);

  /* SPEC §1: the rotation R_obj of spiral_frame `object`, row-major 3x3, double. The caller
   * passes an orthonormal rotation (Blender's matrix_world.to_quaternion().to_matrix(), M5); the
   * core never orthonormalizes. */
  void set_spiral_object(const double rotation[9]);

  /* Writes every kernel-consumed field into ds and rebuilds the Embree scene when the scene has
   * triangles (device_scene.h). Holds the scene's mutex for the whole update (CORE-2). It is not
   * const: it writes the shaders' ids and the scratch DeviceScene of cycles_ through the owning
   * pointer, and the session holds a non-const scene for that reason. Throws std::invalid_argument
   * for a mesh that does not validate, a material index out of range, a material or world shader
   * that is not referenced (CORE-4), a singular object transform of an object with triangles, or
   * spiral_frame `object` with no spiral object set. */
  void device_update(PainterlyDeviceScene &ds);

  /* Test hook (CORE-2): the number of times the scene's mutex has been taken since construction.
   * device_update and every mutator take it exactly once, so a test that sees the count rise by
   * one per call knows the call took the lock, without relying on timing. */
  size_t lock_acquisitions() const;

 private:
  /* Takes the scene's mutex and counts the take (lock_acquisitions). */
  std::unique_lock<std::mutex> lock_scene() const;

  /* Guards every member of the class: the public lists, cycles_, image_handles_ and the fields
   * below (CORE-2). mutable, so that the const reader image_handle() takes it too. */
  mutable std::mutex mutex_;
  mutable size_t lock_acquisitions_ = 0;
  /* The Cycles host scene this object owns. device_update writes only its scratch dscene: graph
   * finalization and shader numbering are a cache that Cycles fills at the first device update. */
  std::unique_ptr<Scene> cycles_;
  /* The handle of each add_image call, indexed by the index that call returned (M6b N10). */
  std::vector<ImageHandle> image_handles_;
  /* SPEC §9 object ids: the running count of add_sphere/add_plane/add_object calls, used when the
   * caller passes object_id < 0. */
  int next_object_id_ = 0;
  bool has_spiral_object_ = false;
  /* The colour rows of set_colour_rows (V1X-COLOUR-ROWS); colour_rows_set_ false keeps the
   * textbook rows of the shim's constructor. */
  bool colour_rows_set_ = false;
  std::array<float, 9> colour_xyz_to_rgb_{};
  std::array<float, 9> colour_rec709_to_rgb_{};
  /* Row-major 3x3, the identity until set_spiral_object is called. */
  std::array<double, 9> spiral_object_rotation_ = PAINTERLY_IDENTITY_3X3;
  /* The scene's time of set_time (V1X-NODES batch 32), 0 after clear(). */
  double scene_time_seconds_ = 0.0;
  double scene_time_frame_ = 0.0;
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
 * std::invalid_argument. A dimension above INT_MAX, or a pixel count that does not fit in size_t,
 * throws std::invalid_argument naming `index`, the index the image gets from add_image, and the
 * dimensions, before anything is resized (CORE-6). The pixel-count product test is unreachable on
 * a 64-bit size_t, where two dimensions each at most INT_MAX multiply to less than 2^62; it guards
 * a 32-bit size_t. The dimensions are size_t because the binding passes the array's shape
 * unconverted, so a value above INT_MAX reaches this check and is not truncated. Declared with a
 * forward-declared image so that this header stays free of shim includes (python.cpp:34). */
void set_image_bytes(PainterlyImagePixels &image,
                     size_t index,
                     size_t width,
                     size_t height,
                     const uint8_t *rgba,
                     const float *converted_rgba);
void set_image_floats(PainterlyImagePixels &image,
                      size_t index,
                      size_t width,
                      size_t height,
                      const float *rgba,
                      const float *converted_rgba);

CCL_NAMESPACE_END
