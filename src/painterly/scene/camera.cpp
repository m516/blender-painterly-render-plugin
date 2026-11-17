/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#include "painterly/scene/camera.h"

#include "kernel/types.h"
#include "util/projection.h"
#include "util/transform.h"

CCL_NAMESPACE_BEGIN

namespace {

/* Row-major 3x3 inverse of m, in double, by the cofactor form (as painterly_normal_matrix).
 * Returns false, and writes nothing, when det(m) == 0. */
bool painterly_camera_inverse_3x3(const double m[9], double out[9])
{
  const double c00 = m[4] * m[8] - m[5] * m[7];
  const double c01 = m[5] * m[6] - m[3] * m[8];
  const double c02 = m[3] * m[7] - m[4] * m[6];
  const double c10 = m[2] * m[7] - m[1] * m[8];
  const double c11 = m[0] * m[8] - m[2] * m[6];
  const double c12 = m[1] * m[6] - m[0] * m[7];
  const double c20 = m[1] * m[5] - m[2] * m[4];
  const double c21 = m[2] * m[3] - m[0] * m[5];
  const double c22 = m[0] * m[4] - m[1] * m[3];
  const double det = m[0] * c00 + m[1] * c01 + m[2] * c02;
  if (det == 0.0) {
    return false;
  }
  /* The inverse is the transposed cofactor matrix over det. */
  out[0] = c00 / det;
  out[1] = c10 / det;
  out[2] = c20 / det;
  out[3] = c01 / det;
  out[4] = c11 / det;
  out[5] = c21 / det;
  out[6] = c02 / det;
  out[7] = c12 / det;
  out[8] = c22 / det;
  return true;
}

/* Row-major 4x4 product out = a * b, in double (the Cycles camera's raster and camera matrices are
 * composed here, before the one float cast). */
void painterly_camera_multiply_4x4(const double a[16], const double b[16], double out[16])
{
  for (int row = 0; row < 4; row++) {
    for (int col = 0; col < 4; col++) {
      double sum = 0.0;
      for (int k = 0; k < 4; k++) {
        sum += a[4 * row + k] * b[4 * k + col];
      }
      out[4 * row + col] = sum;
    }
  }
}

}  // namespace

void PainterlyCamera::set_smallpaint(const int new_width,
                                     const int new_height,
                                     const double *new_camera_to_world)
{
  type = PAINTERLY_CAMERA_SMALLPAINT;
  width = new_width;
  height = new_height;
  for (double &m : raster_to_camera) {
    m = 0.0;
  }
  if (new_camera_to_world != nullptr) {
    /* SPEC §7: the rays follow the camera object, so camera_to_world is its world transform. */
    for (int i = 0; i < 12; i++) {
      camera_to_world[i] = new_camera_to_world[i];
    }
    smallpaint_follows_object = 1;
  }
  else {
    /* SPEC §1: M_s->cam has the columns (0,-1,0), (1,0,0), (0,0,1), so its transpose has the rows
     * (0,-1,0), (1,0,0), (0,0,1). D19: the translation is 0. The transpose is derived from
     * PAINTERLY_M_S_TO_CAM (camera.h), the matrix's single definition. */
    for (int i = 0; i < 12; i++) {
      camera_to_world[i] = PAINTERLY_M_S_TO_CAM_TRANSPOSE_3X4[size_t(i)];
    }
    smallpaint_follows_object = 0;
  }
  clip_start = 0.0;
  clip_end = 1.0e30;
}

void PainterlyCamera::set_projective(const PainterlyCameraType new_type,
                                     const int new_width,
                                     const int new_height,
                                     const double new_raster_to_camera[16],
                                     const double new_camera_to_world[12],
                                     const PainterlyCameraFit new_fit,
                                     const double new_clip_start,
                                     const double new_clip_end)
{
  type = new_type;
  width = new_width;
  height = new_height;
  fit = new_fit;
  clip_start = new_clip_start;
  clip_end = new_clip_end;
  smallpaint_follows_object = 0;
  for (int i = 0; i < 16; i++) {
    raster_to_camera[i] = new_raster_to_camera[i];
  }
  for (int i = 0; i < 12; i++) {
    camera_to_world[i] = new_camera_to_world[i];
  }
}

void PainterlyCamera::device_update(KernelPainterlyCamera &cam, const double jitter) const
{
  cam.type = type;
  cam.width = width;
  cam.height = height;
  if (type == PAINTERLY_CAMERA_SMALLPAINT) {
    /* SPEC §7: the smallpaint camera's jitter is in image-plane units, and the socket's fraction
     * of the fitted image side becomes 2 * jitter. Exact in binary floating point. */
    cam.jitter = 2.0 * jitter;
  }
  else {
    const double fitted_side = (fit == PainterlyCameraFit::FIT_HORIZONTAL) ? double(width) :
                                                                             double(height);
    cam.jitter = jitter * fitted_side;
  }
  for (int i = 0; i < 16; i++) {
    cam.raster_to_camera[i] = raster_to_camera[i];
  }
  for (int i = 0; i < 12; i++) {
    cam.camera_to_world[i] = camera_to_world[i];
  }
  cam.clip_start = clip_start;
  cam.clip_end = clip_end;
  cam.smallpaint_follows_object = smallpaint_follows_object;
}

void PainterlyCamera::device_update_cycles(KernelCamera &cam) const
{
  cam.type = (type == PAINTERLY_CAMERA_ORTHOGRAPHIC) ? CAMERA_ORTHOGRAPHIC : CAMERA_PERSPECTIVE;
  cam.width = float(width);
  cam.height = float(height);

  /* Blender's camera points along -z, Cycles' along +z (intern/cycles/blender/camera.cpp:391-393):
   * the camera transform is matrix_world * scale(1, 1, -1), then transform_clear_scale. camera_to_
   * world holds matrix_world, so the same two steps give Cycles' cameratoworld (the z axis is
   * flipped, so camera points in front of the camera have z > 0). */
  const double *c = camera_to_world;
  const Transform blender_camera_to_world = make_transform(float(c[0]),
                                                           float(c[1]),
                                                           float(c[2]),
                                                           float(c[3]),
                                                           float(c[4]),
                                                           float(c[5]),
                                                           float(c[6]),
                                                           float(c[7]),
                                                           float(c[8]),
                                                           float(c[9]),
                                                           float(c[10]),
                                                           float(c[11]));
  cam.cameratoworld = transform_clear_scale(blender_camera_to_world *
                                            transform_scale(1.0f, 1.0f, -1.0f));
  /* upstream scene/camera.cpp:284 */
  cam.worldtocamera = transform_inverse(cam.cameratoworld);

  if (type == PAINTERLY_CAMERA_SMALLPAINT) {
    /* Zero by construction (see camera.h). */
    cam.rastertocamera = ProjectionTransform{};
    cam.worldtondc = ProjectionTransform{};
    return;
  }

  /* rastertocamera (kernel/camera/camera.h, Cycles' rastertocamera of scene/camera.cpp:251-260)
   * takes Cycles' raster: origin at the bottom-left corner, y up, in pixels, so that Cycles'
   * ndc = raster / size (its ndctoraster is scale(width, height) of [0, 1] ndc, camera.cpp:240).
   * Painterly's raster has its origin at the top-left (SPEC §0), so the raster point is
   * (x, height - y): Flip_y. The camera is then the Cycles one, z flipped: Flip_z. The product is
   * Flip_z * raster_to_camera * Flip_y, in double. */
  const double *r = raster_to_camera;
  const double flip_y[16] = {
      1.0, 0.0, 0.0, 0.0, 0.0, -1.0, 0.0, double(height), 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0};
  const double flip_z[16] = {
      1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, -1.0, 0.0, 0.0, 0.0, 0.0, 1.0};
  double raster_flipped[16];
  painterly_camera_multiply_4x4(r, flip_y, raster_flipped);
  double rastertocamera_cycles[16];
  painterly_camera_multiply_4x4(flip_z, raster_flipped, rastertocamera_cycles);
  const double *q = rastertocamera_cycles;
  cam.rastertocamera = make_projection(float(q[0]),
                                       float(q[1]),
                                       float(q[2]),
                                       float(q[3]),
                                       float(q[4]),
                                       float(q[5]),
                                       float(q[6]),
                                       float(q[7]),
                                       float(q[8]),
                                       float(q[9]),
                                       float(q[10]),
                                       float(q[11]),
                                       float(q[12]),
                                       float(q[13]),
                                       float(q[14]),
                                       float(q[15]));

  /* worldtondc: Cycles' Window output is the ndc of the point, ndc = raster / size, with
   * raster = (x, y) of the pixel the camera point projects to (Cycles' raster, as above). The
   * raster point is found from the camera point by inverting the part of rastertocamera that a
   * raster point determines:
   *   perspective: a pixel's ray is the set of camera points proportional to (X, Y, Z), where
   *     (X, Y, Z) = B (x, y, 1) with B the rows 0-2 and the columns 0, 1, 3 of rastertocamera.
   *     So (x, y, 1) is proportional to B^-1 (Xc, Yc, Zc), and the divide is by its third term.
   *   orthographic: a pixel's ray is parallel to the camera's z axis, so (Xc, Yc) fixes the
   *     pixel: (X, Y, W) = A (x, y, 1) with A the rows 0, 1, 3 and the columns 0, 1, 3, so
   *     (x, y, 1) is proportional to A^-1 (Xc, Yc, 1), and the divide is by its third term.
   * The Window output is then ndc = (x / width, y / height, 0), z being zero as in Cycles' kernel
   * (tex_coord.h, `data.z = 0.0f`). Both cases are the product of ndc_from_camera (a 4 x 4 in
   * double) and worldtocamera. */
  const double window_plane_perspective[9] = {
      q[0], q[1], q[3], q[4], q[5], q[7], q[8], q[9], q[11]};
  const double window_plane_orthographic[9] = {
      q[0], q[1], q[3], q[4], q[5], q[7], q[12], q[13], q[15]};
  double inverse[9];
  const bool invertible = painterly_camera_inverse_3x3(
      type == PAINTERLY_CAMERA_ORTHOGRAPHIC ? window_plane_orthographic : window_plane_perspective,
      inverse);
  if (!invertible) {
    /* A camera whose rays have no depth (a singular plane part, e.g. an identity matrix) has no
     * ray for a camera point, so its Window is zero, as for the smallpaint camera. The beauty
     * ray generation never reads these matrices, so the render is unaffected. */
    cam.worldtondc = ProjectionTransform{};
    return;
  }
  const double *g = inverse;
  const double w = double(width);
  const double h = double(height);
  /* With (h0, h1, h2) = g * (camera point), the raster point is (h0 / h2, h1 / h2), so the rows
   * are ndc_x = h0 / (width * h2), ndc_y = h1 / (height * h2), z = 0, and w = h2: the
   * transform_perspective divide of the 4 x 4 gives both. The orthographic g acts on (Xc, Yc, 1),
   * so its Zc column is zero and its constant term sits in the fourth column. */
  double ndc_from_camera[16];
  if (type == PAINTERLY_CAMERA_ORTHOGRAPHIC) {
    const double ndc[16] = {g[0] / w,
                            g[1] / w,
                            0.0,
                            g[2] / w,
                            g[3] / h,
                            g[4] / h,
                            0.0,
                            g[5] / h,
                            0.0,
                            0.0,
                            0.0,
                            0.0,
                            g[6],
                            g[7],
                            0.0,
                            g[8]};
    for (int i = 0; i < 16; i++) {
      ndc_from_camera[i] = ndc[i];
    }
  }
  else {
    const double ndc[16] = {g[0] / w,
                            g[1] / w,
                            g[2] / w,
                            0.0,
                            g[3] / h,
                            g[4] / h,
                            g[5] / h,
                            0.0,
                            0.0,
                            0.0,
                            0.0,
                            0.0,
                            g[6],
                            g[7],
                            g[8],
                            0.0};
    for (int i = 0; i < 16; i++) {
      ndc_from_camera[i] = ndc[i];
    }
  }
  const double *n = ndc_from_camera;
  const ProjectionTransform camera_to_ndc = make_projection(float(n[0]),
                                                            float(n[1]),
                                                            float(n[2]),
                                                            float(n[3]),
                                                            float(n[4]),
                                                            float(n[5]),
                                                            float(n[6]),
                                                            float(n[7]),
                                                            float(n[8]),
                                                            float(n[9]),
                                                            float(n[10]),
                                                            float(n[11]),
                                                            float(n[12]),
                                                            float(n[13]),
                                                            float(n[14]),
                                                            float(n[15]));
  cam.worldtondc = camera_to_ndc * cam.worldtocamera;
}

CCL_NAMESPACE_END
