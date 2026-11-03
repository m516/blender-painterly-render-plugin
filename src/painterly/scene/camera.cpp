/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#include "painterly/scene/camera.h"

#include <stdexcept>

#include "kernel/types.h"
#include "util/projection.h"
#include "util/transform.h"

CCL_NAMESPACE_BEGIN

namespace {

/* Row-major 3x3 inverse of m, in double, by the cofactor form (as painterly_normal_matrix). Throws
 * std::invalid_argument when det(m) == 0: a singular camera has no inverse plane mapping. */
void painterly_camera_inverse_3x3(const double m[9], double out[9])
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
    throw std::invalid_argument("PainterlyCamera: singular raster_to_camera plane mapping");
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
}

}  // namespace

void PainterlyCamera::set_smallpaint(const int new_width, const int new_height)
{
  type = PAINTERLY_CAMERA_SMALLPAINT;
  width = new_width;
  height = new_height;
  for (double &m : raster_to_camera) {
    m = 0.0;
  }
  /* SPEC §1: M_s->cam has the columns (0,-1,0), (1,0,0), (0,0,1), so its transpose has the rows
   * (0,-1,0), (1,0,0), (0,0,1). D19: the translation is 0. The transpose is derived from
   * PAINTERLY_M_S_TO_CAM (camera.h), the matrix's single definition. */
  for (int i = 0; i < 12; i++) {
    camera_to_world[i] = PAINTERLY_M_S_TO_CAM_TRANSPOSE_3X4[size_t(i)];
  }
}

void PainterlyCamera::set_projective(const PainterlyCameraType new_type,
                                     const int new_width,
                                     const int new_height,
                                     const double new_raster_to_camera[16],
                                     const double new_camera_to_world[12],
                                     const PainterlyCameraFit new_fit)
{
  type = new_type;
  width = new_width;
  height = new_height;
  fit = new_fit;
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
}

void PainterlyCamera::device_update_cycles(KernelCamera &cam) const
{
  cam.type = (type == PAINTERLY_CAMERA_ORTHOGRAPHIC) ? CAMERA_ORTHOGRAPHIC : CAMERA_PERSPECTIVE;
  cam.width = float(width);
  cam.height = float(height);

  const double *c = camera_to_world;
  cam.cameratoworld = make_transform(float(c[0]),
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
  /* upstream scene/camera.cpp:284 */
  cam.worldtocamera = transform_inverse(cam.cameratoworld);

  if (type == PAINTERLY_CAMERA_SMALLPAINT) {
    /* Zero by construction (see camera.h). */
    cam.rastertocamera = ProjectionTransform{};
    cam.worldtondc = ProjectionTransform{};
    return;
  }

  const double *r = raster_to_camera;
  cam.rastertocamera = make_projection(float(r[0]),
                                       float(r[1]),
                                       float(r[2]),
                                       float(r[3]),
                                       float(r[4]),
                                       float(r[5]),
                                       float(r[6]),
                                       float(r[7]),
                                       float(r[8]),
                                       float(r[9]),
                                       float(r[10]),
                                       float(r[11]),
                                       float(r[12]),
                                       float(r[13]),
                                       float(r[14]),
                                       float(r[15]));

  /* The Window output is the raster point's ndc: x = 2 col / W - 1, y = 2 row / H - 1, z = 0
   * (kernel/camera/camera.h:572-600 applies cam.worldtondc to the world point). The camera-space
   * image plane is z = -1 (painterly/kernel/camera/camera.h:73-77), so the chain is ndc <- raster
   * <- image plane (u, v) <- camera space <- world. raster_to_ndc: the definition above.
   * plane_divide: (x, y, z, 1) -> (x / -z, y / -z, 0, 1). plane_to_raster: the inverse of the
   * raster -> (x, y) map, i.e. of the 3x3 homogeneous matrix whose rows are raster_to_camera's
   * rows x, y and w, in double (cofactor form), cast to float. */
  const double raster_to_ndc_x = 2.0 / double(width);
  const double raster_to_ndc_y = 2.0 / double(height);
  const ProjectionTransform raster_to_ndc = make_projection(float(raster_to_ndc_x),
                                                            0.0f,
                                                            0.0f,
                                                            -1.0f,
                                                            0.0f,
                                                            float(raster_to_ndc_y),
                                                            0.0f,
                                                            -1.0f,
                                                            0.0f,
                                                            0.0f,
                                                            0.0f,
                                                            0.0f,
                                                            0.0f,
                                                            0.0f,
                                                            0.0f,
                                                            1.0f);

  const double plane_matrix[9] = {r[0], r[1], r[3], r[4], r[5], r[7], r[12], r[13], r[15]};
  double plane_inverse[9];
  painterly_camera_inverse_3x3(plane_matrix, plane_inverse);
  const double *p = plane_inverse;
  const ProjectionTransform plane_to_raster = make_projection(float(p[0]),
                                                              float(p[1]),
                                                              0.0f,
                                                              float(p[2]),
                                                              float(p[3]),
                                                              float(p[4]),
                                                              0.0f,
                                                              float(p[5]),
                                                              0.0f,
                                                              0.0f,
                                                              0.0f,
                                                              0.0f,
                                                              float(p[6]),
                                                              float(p[7]),
                                                              0.0f,
                                                              float(p[8]));

  /* (X, Y, Z, 1) -> (X, Y, 0, -Z): the homogeneous w is -Z, and transform_perspective divides by
   * it. */
  const ProjectionTransform plane_divide = make_projection(1.0f,
                                                           0.0f,
                                                           0.0f,
                                                           0.0f,
                                                           0.0f,
                                                           1.0f,
                                                           0.0f,
                                                           0.0f,
                                                           0.0f,
                                                           0.0f,
                                                           0.0f,
                                                           0.0f,
                                                           0.0f,
                                                           0.0f,
                                                           -1.0f,
                                                           0.0f);
  cam.worldtondc = raster_to_ndc * plane_to_raster * plane_divide * cam.worldtocamera;
}

CCL_NAMESPACE_END
