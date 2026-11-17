/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#pragma once

/* The path state that a node graph sees (SPEC §6, "Path state"; ruling R2; card V1X-LIGHTPATH).
 * A hit's node graph sees the state of the ray that made the hit: the camera ray at depth 0, and
 * after a bounce the ray-type flags and depth counters that Cycles' path_state_next() gives for
 * the lobe that was sampled (kernel/integrator/path_state.h:110-242). Painterly keeps no
 * integrator state, so PainterlyPathState holds the fields that Cycles' Light Path node reads
 * (kernel/svm/light_path.h).
 *
 * The state reaches the vendored svm_node_light_path() as the ConstIntegratorGenericState argument
 * of svm_eval_nodes(): a `const PainterlyPathState *`, or nullptr for an evaluation that has no
 * path (the tests of the SVM, which pass path_visibility 0 and path_flag 0 as before). The
 * integrator_state_* accessors below are its overloads, and they are declared here, before the
 * vendored light_path.h: a nullptr argument has no associated namespace, so its call inside the
 * template body is found only by ordinary lookup at the template's definition. The include order
 * is the one of src/cycles/svm_nodes.toml, which lists this header before kernel/svm/light_path.h.
 */

#include <cstddef>
#include <cstdint>
#include <limits>

#include "kernel/globals.h"
#include "kernel/types.h"

#include "painterly/kernel/types.h"

CCL_NAMESPACE_BEGIN

/* The path state of the ray that made a hit (SPEC §6, "Path state"). The fields are Cycles' names
 * (kernel/integrator/state.h, path): `visibility` is path.visibility, `flag` is path.flag, and the
 * counters are path.bounce and the four type depths. Ray Depth and the type depths count
 * non-transparent and transparent bounces separately, whatever `bounce` mode the scene uses. A
 * node graph gets `visibility` and `flag` unmasked, as Cycles' shaders get them
 * (kernel/integrator/shade_surface.h:774-789, shade_background.h:46-47 and :86-87);
 * path_state_ray_visibility() masks a transmitted ray's DIFFUSE and GLOSSY bits for intersection
 * only (kernel/integrator/intersect_closest.h:362). */
struct PainterlyPathState {
  PathRayVisibility visibility; /* PATH_RAY_VISIBILITY_* bits of the ray. */
  uint32_t flag;           /* PATH_RAY_* bits of the ray (REFLECT, SINGULAR, TRANSPARENT...). */
  int bounce;              /* Non-transparent bounces (Ray Depth). */
  int diffuse_bounce;      /* Diffuse Depth. */
  int glossy_bounce;       /* Glossy Depth: glossy and singular reflections. */
  int transmission_bounce; /* Transmission Depth. */
  int transparent_bounce;  /* Transparent Depth. */
  int portal_bounce;       /* Portal Depth: the Ray Portal restarts on the path (SPEC §6). */
  /* Cycles' min_ray_pdf (kernel/integrator/path_state.h:62, shade_surface.h:609-613): the smallest
   * pdf of the bounces so far, which Filter Glossy turns into the blur (V1X-LIGHTPATHS). FLT_MAX
   * at the camera ray. Only bounce = cycles updates it (path.h); the Light Path node does not read
   * it. */
  float min_ray_pdf;
};

/* The state of a camera ray at depth 0: path_state_init_integrator
 * (kernel/integrator/path_state.h:59-60) sets visibility PATH_RAY_VISIBILITY_CAMERA and flag
 * PATH_RAY_MIS_SKIP | PATH_RAY_TRANSPARENT_BACKGROUND. Cycles has no PATH_RAY_CAMERA flag: the
 * camera is a visibility bit. */
ccl_device_inline PainterlyPathState painterly_path_state_camera()
{
  PainterlyPathState state;
  state.visibility = PATH_RAY_VISIBILITY_CAMERA;
  state.flag = PATH_RAY_MIS_SKIP | PATH_RAY_TRANSPARENT_BACKGROUND;
  state.bounce = 0;
  state.diffuse_bounce = 0;
  state.glossy_bounce = 0;
  state.transmission_bounce = 0;
  state.transparent_bounce = 0;
  state.portal_bounce = 0;
  state.min_ray_pdf = std::numeric_limits<float>::max();
  return state;
}

/* The path state after the lobe `lobe` was sampled at a hit (SPEC §6, "Path state"). The label of
 * each lobe is the one its Cycles closure returns (kernel/closure/bsdf_diffuse.h:72,
 * bsdf_microfacet.h:919-920 and :1355, :1363, bsdf_transparent.h:85):
 * - LOBE_DIFFUSE: REFLECT | DIFFUSE;
 * - LOBE_MIRROR: REFLECT | SINGULAR, a perfect reflection whatever its roughness, so GLOSSY and
 *   SINGULAR visibility (path_state_next's singular branch sets both);
 * - LOBE_GLASS: TRANSMIT | SINGULAR (Snell-only refraction; a total internal reflection ends the
 *   path, so no state is needed after it);
 * - LOBE_TRANSPARENT: TRANSPARENT, which keeps the flags and visibility of the previous ray and
 *   counts only transparent_bounce (path_state.h:118-141).
 * The non-transparent case is path_state_next() itself (path_state.h:143-241): bounce counts every
 * non-transparent bounce, and the flag bits REFLECT, SINGULAR, TRANSPARENT and MIS_SKIP are
 * cleared before the lobe's own bits are set. */
ccl_device_inline void painterly_path_state_next(ccl_private PainterlyPathState *state,
                                                 const int lobe)
{
  if (lobe == LOBE_TRANSPARENT) {
    state->flag |= PATH_RAY_TRANSPARENT;
    state->transparent_bounce++;
    return;
  }
  if (lobe == LOBE_RAY_PORTAL) {
    /* Cycles' path_state_next for a LABEL_RAY_PORTAL with SD_RAY_PORTAL (path_state.h:118-141):
     * TRANSPARENT, MIS_SKIP, and one transparent and one portal bounce. Visibility and the other
     * flags keep the previous ray's values. */
    state->flag |= PATH_RAY_TRANSPARENT | PATH_RAY_MIS_SKIP;
    state->transparent_bounce++;
    state->portal_bounce++;
    return;
  }

  PathRayVisibility visibility = PATH_RAY_VISIBILITY_NONE;
  uint32_t flag = state->flag;
  flag &= ~(PATH_RAY_REFLECT | PATH_RAY_SINGULAR | PATH_RAY_TRANSPARENT |
            PATH_RAY_IMPORTANCE_BAKE | PATH_RAY_MIS_SKIP | PATH_RAY_MIS_HAD_TRANSMISSION);
  state->bounce++;

  if (lobe == LOBE_GLASS) {
    /* LABEL_TRANSMIT | LABEL_SINGULAR (path_state.h:195-209, the transmit branch). */
    visibility |= PATH_RAY_VISIBILITY_TRANSMIT;
    flag &= ~PATH_RAY_TRANSPARENT_BACKGROUND;
    state->transmission_bounce++;
    /* Singular, not diffuse: GLOSSY visibility and SINGULAR (path_state.h:219-223). */
    visibility |= PATH_RAY_VISIBILITY_GLOSSY;
    flag |= PATH_RAY_SINGULAR | PATH_RAY_MIS_SKIP;
  }
  else {
    /* LABEL_REFLECT: the reflect branch, path_state.h:176-194. */
    flag |= PATH_RAY_REFLECT;
    flag &= ~PATH_RAY_TRANSPARENT_BACKGROUND;
    if (lobe == LOBE_DIFFUSE) {
      /* LABEL_DIFFUSE (path_state.h:212-215). */
      state->diffuse_bounce++;
      visibility |= PATH_RAY_VISIBILITY_DIFFUSE;
      flag |= PATH_RAY_DIFFUSE_ANCESTOR;
    }
    else {
      /* LABEL_SINGULAR for a mirror: the glossy counter, GLOSSY visibility and SINGULAR. */
      state->glossy_bounce++;
      visibility |= PATH_RAY_VISIBILITY_GLOSSY;
      flag |= PATH_RAY_SINGULAR | PATH_RAY_MIS_SKIP;
    }
  }

  state->visibility = visibility;
  state->flag = flag;
}

/* The integrator_state_* accessors of kernel/integrator/state_util.h (:645-720), for the state of
 * a ray. The path_flag argument is ignored, as Cycles' accessors ignore it. A null pointer is a
 * typed nullptr (a pointer, so it deduces the pointer overload): it gives depth 0, as the
 * nullptr_t overloads below do. Portal Depth counts the Ray Portal restarts of the path (SPEC §6).
 */
ccl_device_inline int integrator_state_bounce(const PainterlyPathState *state, const uint32_t)
{
  return state ? state->bounce : 0;
}

ccl_device_inline int integrator_state_diffuse_bounce(const PainterlyPathState *state,
                                                      const uint32_t)
{
  return state ? state->diffuse_bounce : 0;
}

ccl_device_inline int integrator_state_glossy_bounce(const PainterlyPathState *state,
                                                     const uint32_t)
{
  return state ? state->glossy_bounce : 0;
}

ccl_device_inline int integrator_state_transmission_bounce(const PainterlyPathState *state,
                                                           const uint32_t)
{
  return state ? state->transmission_bounce : 0;
}

ccl_device_inline int integrator_state_transparent_bounce(const PainterlyPathState *state,
                                                          const uint32_t)
{
  return state ? state->transparent_bounce : 0;
}

ccl_device_inline int integrator_state_portal_bounce(KernelGlobals,
                                                     const PainterlyPathState *state,
                                                     const uint32_t)
{
  return state ? state->portal_bounce : 0;
}

/* No path: every depth is zero, as the evaluations before the path state gave them. */
ccl_device_inline int integrator_state_bounce(std::nullptr_t, const uint32_t)
{
  return 0;
}

ccl_device_inline int integrator_state_diffuse_bounce(std::nullptr_t, const uint32_t)
{
  return 0;
}

ccl_device_inline int integrator_state_glossy_bounce(std::nullptr_t, const uint32_t)
{
  return 0;
}

ccl_device_inline int integrator_state_transmission_bounce(std::nullptr_t, const uint32_t)
{
  return 0;
}

ccl_device_inline int integrator_state_transparent_bounce(std::nullptr_t, const uint32_t)
{
  return 0;
}

ccl_device_inline int integrator_state_portal_bounce(KernelGlobals, std::nullptr_t, const uint32_t)
{
  return 0;
}

CCL_NAMESPACE_END
