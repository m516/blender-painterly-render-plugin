/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* EXP-017 emulation: one closest-hit query per ray against one triangle mesh, through whichever
 * Embree 4.4.1 this file is linked against (build_emulate.sh links it twice: our prebuilt static
 * Embree, and Blender 5.2.2's libembree4.so.4).
 *
 * stdin (text):
 *   instance build_quality filter     filter 1 = Cycles' query: scene flag
 *                                     RTC_SCENE_FLAG_FILTER_FUNCTION_IN_ARGUMENTS and an intersect
 *                                     filter in RTCIntersectArguments (cycles/bvh/embree.cpp:130-133,
 *                                     kernel/device/cpu/bvh.h:503-508) that accepts every hit, as
 *                                     Cycles' filter does on this scene (no self hit, no shadow link);
 *                                     0 = Painterly's plain rtcIntersect1
 *                                     instance 1 = the mesh as an instance with the transform
 *                                     (Painterly, src/painterly/bvh/embree.cpp:150-260); 0 = the
 *                                     mesh directly in the scene (Cycles' applied static transform)
 *                                     build_quality: 1 MEDIUM (Cycles), 2 HIGH (Painterly)
 *   nv  then nv lines "x y z"         vertices (float32, %a hex floats)
 *   nt  then nt lines "i j k"         triangles
 *   12 floats                         row-major 3x4 object_to_world (instance mode only)
 *   nr  then nr lines "ox oy oz dx dy dz"   rays (float32, %a hex floats)
 * stdout: one line per ray: "prim u v t" (u, v, t as %a hex floats; prim -1 for a miss).
 * Scene flags RTC_SCENE_FLAG_ROBUST, as both engines set (cycles/bvh/embree.cpp:130-134,
 * embree.cpp:170). */

#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <vector>

#include <embree4/rtcore.h>

RTC_NAMESPACE_USE

/* Accepts every hit: leaves args->valid as Embree set it. */
static void accept_all(const RTCFilterFunctionNArguments * /*args*/) {}

static float read_float()
{
  char buf[64];
  if (std::scanf("%63s", buf) != 1) {
    std::exit(2);
  }
  return std::strtof(buf, nullptr);
}

static long read_int()
{
  long v;
  if (std::scanf("%ld", &v) != 1) {
    std::exit(2);
  }
  return v;
}

int main()
{
  const long instance = read_int();
  const long quality = read_int();
  const long filter = read_int();
  const RTCSceneFlags flags = filter ? RTCSceneFlags(RTC_SCENE_FLAG_ROBUST |
                                                     RTC_SCENE_FLAG_FILTER_FUNCTION_IN_ARGUMENTS) :
                                       RTC_SCENE_FLAG_ROBUST;
  const RTCBuildQuality build_quality = quality == 1 ? RTC_BUILD_QUALITY_MEDIUM :
                                                       RTC_BUILD_QUALITY_HIGH;
  const long nv = read_int();
  std::vector<float> verts(size_t(nv) * 3);
  for (float &f : verts) {
    f = read_float();
  }
  const long nt = read_int();
  std::vector<unsigned> tris(size_t(nt) * 3);
  for (unsigned &i : tris) {
    i = unsigned(read_int());
  }
  float xfm[12];
  for (float &f : xfm) {
    f = read_float();
  }

  RTCDevice device = rtcNewDevice("threads=1,verbose=0");
  RTCScene mesh_scene = rtcNewScene(device);
  rtcSetSceneFlags(mesh_scene, flags);
  rtcSetSceneBuildQuality(mesh_scene, build_quality);
  RTCGeometry geom = rtcNewGeometry(device, RTC_GEOMETRY_TYPE_TRIANGLE);
  rtcSetGeometryBuildQuality(geom, build_quality);
  float *vb = static_cast<float *>(rtcSetNewGeometryBuffer(
      geom, RTC_BUFFER_TYPE_VERTEX, 0, RTC_FORMAT_FLOAT3, 3 * sizeof(float), size_t(nv)));
  for (size_t i = 0; i < verts.size(); ++i) {
    vb[i] = verts[i];
  }
  unsigned *ib = static_cast<unsigned *>(rtcSetNewGeometryBuffer(
      geom, RTC_BUFFER_TYPE_INDEX, 0, RTC_FORMAT_UINT3, 3 * sizeof(unsigned), size_t(nt)));
  for (size_t i = 0; i < tris.size(); ++i) {
    ib[i] = tris[i];
  }
  rtcCommitGeometry(geom);
  rtcAttachGeometry(mesh_scene, geom);
  rtcReleaseGeometry(geom);
  rtcCommitScene(mesh_scene);

  RTCScene top = mesh_scene;
  if (instance) {
    top = rtcNewScene(device);
    rtcSetSceneFlags(top, flags);
    rtcSetSceneBuildQuality(top, build_quality);
    RTCGeometry inst = rtcNewGeometry(device, RTC_GEOMETRY_TYPE_INSTANCE);
    rtcSetGeometryInstancedScene(inst, mesh_scene);
    rtcSetGeometryTransform(inst, 0, RTC_FORMAT_FLOAT3X4_ROW_MAJOR, xfm);
    rtcCommitGeometry(inst);
    rtcAttachGeometry(top, inst);
    rtcReleaseGeometry(inst);
    rtcCommitScene(top);
  }

  const long nr = read_int();
  for (long r = 0; r < nr; ++r) {
    RTCRayHit rh{};
    rh.ray.org_x = read_float();
    rh.ray.org_y = read_float();
    rh.ray.org_z = read_float();
    rh.ray.dir_x = read_float();
    rh.ray.dir_y = read_float();
    rh.ray.dir_z = read_float();
    rh.ray.tnear = 0.0f;
    rh.ray.tfar = INFINITY;
    rh.ray.mask = 0xFFFFFFFFu;
    rh.hit.geomID = RTC_INVALID_GEOMETRY_ID;
    rh.hit.instID[0] = RTC_INVALID_GEOMETRY_ID;
    if (filter) {
      RTCIntersectArguments args;
      rtcInitIntersectArguments(&args);
      args.filter = accept_all;
      rtcIntersect1(top, &rh, &args);
    }
    else {
      rtcIntersect1(top, &rh);
    }
    if (rh.hit.geomID == RTC_INVALID_GEOMETRY_ID) {
      std::printf("-1 0 0 0\n");
    }
    else {
      std::printf("%u %a %a %a\n", rh.hit.primID, rh.hit.u, rh.hit.v, rh.ray.tfar);
    }
  }
  if (instance) {
    rtcReleaseScene(top);
  }
  rtcReleaseScene(mesh_scene);
  rtcReleaseDevice(device);
  return 0;
}
