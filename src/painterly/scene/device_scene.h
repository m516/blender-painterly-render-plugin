/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#pragma once

/* PainterlyDeviceScene: the host owner of everything the kernel reads, the counterpart of Cycles'
 * DeviceScene at painterly scale. It holds KernelPainterlyData, the arrays that
 * PainterlyGlobalsCPU points at (painterly/kernel/globals.h) and the Embree scene
 * (painterly/bvh/embree.h), which is built only when the scene has triangles, and the Cycles
 * KernelGlobalsCPU that PainterlyGlobalsCPU::cycles points at (M6b B1). That KernelGlobalsCPU is
 * bound empty by the constructor: zero shaders and zero objects, so every array of
 * kernel/data_arrays.h is empty, until B2 and B3 fill it. PainterlyScene::device_update
 * (device_scene.cpp) is the only writer of the painterly arrays. */

#include <cstdint>
#include <memory>
#include <vector>

#include "kernel/globals.h"
#include "painterly/bvh/embree.h"
#include "painterly/kernel/globals.h"
#include "painterly/kernel/types.h"
#include "scene/image.h"

CCL_NAMESPACE_BEGIN

class PainterlyScene;
class DeviceScene;

class PainterlyDeviceScene {
 public:
  /* Binds the Cycles globals empty and points globals_.cycles at them (M6b B1). */
  PainterlyDeviceScene();
  /* Frees the Embree scene. */
  ~PainterlyDeviceScene();
  /* Non-copyable: globals_ points into this object's arrays. */
  PainterlyDeviceScene(const PainterlyDeviceScene &) = delete;
  PainterlyDeviceScene &operator=(const PainterlyDeviceScene &) = delete;

  /* The kernel data and the arrays, in the layout of painterly/kernel/globals.h. */
  KernelPainterlyData data{};
  std::vector<KernelPainterlyAnalytic> analytic;
  std::vector<KernelPainterlyMaterial> materials;
  std::vector<KernelPainterlyLobe> lobes;
  std::vector<KernelPainterlySun> suns;
  std::vector<KernelPainterlyObject> objects;
  std::vector<KernelPainterlyMesh> meshes;
  std::vector<int> tri_material;
  std::vector<float> tri_corner_normals;
  /* One byte per triangle, 1 for a flat triangle whose mesh gave the smooth flag (SMOOTHFLAG);
   * empty when no mesh has corner normals. Read by painterly_triangle_shading_normal. */
  std::vector<uint8_t> tri_flat;

  /* Cycles' triangle and attribute arrays (BRIEF.md section 1, decision 6; T6.6:259-281): the
   * layout the vendored triangle, attribute and texture-coordinate code reads through kg->cycles.
   * They are Cycles' layout, and device_update builds them from the meshes and objects. */
  std::vector<KernelObject> cycles_objects;
  std::vector<uint> cycles_object_flag;
  /* Cycles' particles array (V1X-N25, the Particle Info node): one zeroed entry, the dummy
   * particle that scene/particles.cpp:49-57 adds at the beginning of every scene. A Painterly
   * object is never a particle, so its particle_index is 0 and every Particle Info output reads
   * this entry. */
  std::vector<KernelParticle> cycles_particles;
  std::vector<packed_uint3> cycles_tri_vindex;
  std::vector<packed_float3> cycles_tri_verts;
  std::vector<AttributeMap> cycles_attributes_map;
  std::vector<float2> cycles_attributes_float2;
  std::vector<packed_float3> cycles_attributes_float3;
  /* The arrays of the named mesh attributes (MESHATTR): one float per element for a k = 1
   * attribute, a float4 for k = 4, and a uchar4 per corner for a byte colour. A k = 2 or k = 3
   * attribute uses cycles_attributes_float2 and cycles_attributes_float3. */
  std::vector<float> cycles_attributes_float;
  std::vector<float4> cycles_attributes_float4;
  std::vector<uchar4> cycles_attributes_uchar4;
  /* The Cycles image arrays (CORE-1): copies of the host scene's image_textures and image_info,
   * taken by device_update. The kernel reads these copies and never the host manager's vectors,
   * which a later Scene.add_image may reallocate. cycles_image_pixels holds shared ownership of
   * the pixel storage that each image_info's data points into, so a Scene.clear() cannot free the
   * pixels a render reads. */
  std::vector<KernelImageTexture> cycles_image_textures;
  std::vector<KernelImageInfo> cycles_image_info;
  std::vector<std::shared_ptr<const ImageManager::Storage>> cycles_image_pixels;
  /* The IES table of Scene.add_ies (V1X-NODES batch 29): a copy of LightManager's device table
   * (shim/scene/light.h), the offsets of the slots, the packed profiles and the invalid table. The
   * kernel reads it as Cycles' dscene->ies_lights (kernel/data_arrays.h:84). */
  std::vector<float> cycles_ies;

  /* The read-only view of this device scene for one render. Valid until the next device_update or
   * until this object is destroyed: it points into the vectors above. */
  PainterlyGlobalsCPU globals() const;

  /* The Cycles globals this device scene owns and binds empty (BRIEF.md section 1, decision 1).
   * Valid while this object lives; the arrays it points at are the device scene's own (empty until
   * B2 and B3 fill them). */
  const KernelGlobalsCPU &cycles_globals() const;

  /* The Cycles device scene that the shader manager filled (B2): its shader arrays, its lookup
   * table and its KernelData. Valid while this object lives; cycles_globals() points into it. */
  const DeviceScene &cycles_device_scene() const;

  /* Releases the Embree scene, if any. */
  void clear_bvh();

 private:
  friend class PainterlyScene;

  /* Takes ownership of `scene` (which may be null) after releasing the previous one. */
  void set_bvh(PainterlyEmbreeScene *scene);
  /* Points globals_ at data and at every array, with its size, and the Cycles globals at the
   * Cycles arrays (cycles_, M6b B3). An empty array gives a null pointer, as PainterlyGlobalsCPU's
   * comments require. Call it after the last change to the size of an array, because a resize may
   * move the elements. */
  void bind_globals();

  template<typename T> static const T *array_or_null(const std::vector<T> &values)
  {
    return values.empty() ? nullptr : values.data();
  }

  /* The Cycles globals that globals_.cycles points at. This object owns it and every array it will
   * point at, and the pointer never changes, so a device_update that throws cannot leave it
   * dangling. */
  KernelGlobalsCPU cycles_{};
  /* The Cycles arrays that cycles_ points into (B2): svm_nodes, shaders, lookup_table and
   * KernelData, owned here so their addresses survive a move of this object's members. */
  std::unique_ptr<DeviceScene> cycles_dscene_;
  PainterlyEmbreeScene *bvh_ = nullptr;
  PainterlyGlobalsCPU globals_{};
};

CCL_NAMESPACE_END
