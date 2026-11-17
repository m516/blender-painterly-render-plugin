/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* V1X-NODES batch 33 (SPEC §6): the Ray Portal BSDF. A portal closure restarts the ray at its
 * Position along its Direction, as Cycles' integrate_surface_ray_portal does
 * (intern/cycles/kernel/integrator/shade_surface.h:158-215). The throughput is the closure's Color
 * over its selection probability, no K is drawn, and the restart counts as a transparent vertex in
 * bounce = cycles (Portal Depth, path_state.h:118-141).
 *
 * Scene: the camera (smallpaint, at the origin, looking down -z) sees a portal plane z = -2 whose
 * node material is a Ray Portal of Color (0.5, 0.25, 1.0) and Direction (1, 0, 0). The restart
 * from the centre pixel's hit runs along +x and meets a wall x = 5 of constant emission
 * (0.5, 0.25, 0.125) at emission_gain 2. The background is black. So the radiance of the centre
 * pixel is (1, 0.5, 0.25) * (0.5, 0.25, 1.0) = (0.5, 0.125, 0.25), exactly. Every value is dyadic,
 * so each comparison is exact. */

#include <doctest/doctest.h>

#include <cstdint>
#include <memory>
#include <vector>

#include "bitwise.h"
#include "cycles/shader_node_registry.h"
#include "graph/node_type.h"
#include "painterly/kernel/bvh/bvh.h"
#include "painterly/kernel/camera/camera.h"
#include "painterly/kernel/integrator/path.h"
#include "painterly/kernel/integrator/path_state.h"
#include "painterly/kernel/svm/collect.h"
#include "painterly/kernel/svm/hit_material.h"
#include "painterly/kernel/svm/shader_data.h"
#include "painterly/scene/device_scene.h"
#include "painterly/scene/scene.h"
#include "scene/shader_graph.h"
#include "scene/shader_nodes.h"
#include "util/string.h"

CCL_NAMESPACE_BEGIN

namespace {

constexpr int WIDTH = 64;
constexpr int HEIGHT = 64;
constexpr int MAX_DEPTH = 20;
constexpr double EMISSION_GAIN = 2.0;
constexpr double RAY_EPSILON = double(1e-4f);
constexpr double PLANE_Z = 2.0; /* the portal plane n.p + d = 0 with n = (0, 0, 1): z = -2 */
constexpr double WALL_X = 5.0;  /* the wall n.p + d = 0 with n = (-1, 0, 0): x = 5 */

KernelPainterlyLobe lobe(const int kind, const double3 weight)
{
  KernelPainterlyLobe l{};
  l.kind = kind;
  l.weight = weight;
  return l;
}

double3 d3(const float x, const float y, const float z)
{
  return make_double3(double(x), double(y), double(z));
}

ShaderNode *create_node_by_name(ShaderGraph &graph, const char *type_name)
{
  const NodeType *type = NodeType::find(ustring(type_name));
  REQUIRE(type != nullptr);
  return graph.create_node(type);
}

/* Surface <- Ray Portal of Color (0.5, 0.25, 1.0), Position unlinked (the hit point), Direction
 * (1, 0, 0). */
std::unique_ptr<ShaderGraph> portal_graph(const float3 direction)
{
  painterly_cycles_shader_node_types();
  std::unique_ptr<ShaderGraph> graph = std::make_unique<ShaderGraph>();
  ShaderNode *portal = create_node_by_name(*graph, "ray_portal_bsdf");
  portal->input("Color")->set(make_float3(0.5f, 0.25f, 1.0f));
  portal->input("Direction")->set(direction);
  graph->connect(portal->output("BSDF"), graph->output()->input("Surface"));
  return graph;
}

/* The pixel (row, col) of painterly_trace_pixel, pass 0, with K at the chain start of that row. */
PainterlyPathResult trace_one_pixel(PainterlyScene &scene, const int row, const int col)
{
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const PainterlyGlobalsCPU kg = ds.globals();
  std::vector<PainterlyPathVertex> scratch(MAX_DEPTH + 1 + 8);
  uint64_t K = painterly_chain_start(kg.data->integrator, row, 0, 0);
  return painterly_trace_pixel(&kg, row, col, 0, &K, scratch.data());
}

/* The scene of the file's header. `direction` is the portal's Direction; `bounce` the bounce
 * mode; `transparent_max_depth` the transparent budget. */
void build_scene(PainterlyScene &scene,
                 const float3 direction,
                 const int bounce,
                 const int transparent_max_depth)
{
  const int portal = scene.add_node_material(scene.add_shader(portal_graph(direction)));
  const int wall = scene.add_material({lobe(LOBE_DIFFUSE, make_double3(0.0))},
                                      d3(0.5f, 0.25f, 0.125f));
  scene.add_plane(make_double3(0.0, 0.0, 1.0), PLANE_Z, portal, -1);
  scene.add_plane(make_double3(-1.0, 0.0, 0.0), WALL_X, wall, -1);
  scene.set_camera_smallpaint(WIDTH, HEIGHT);
  scene.set_background(make_double3(0.0));
  scene.integrator.set_bounce(bounce);
  scene.integrator.set_max_depth(MAX_DEPTH);
  scene.integrator.set_transparent_max_depth(transparent_max_depth);
  scene.integrator.set_emission_gain(float(EMISSION_GAIN));
  scene.integrator.set_ray_epsilon(float(RAY_EPSILON));
  scene.integrator.set_continue_after_emitter(false);
}

}  // namespace

TEST_CASE("ray portal: the restart follows the Direction, and the Color multiplies the throughput")
{
  /* The centre pixel sees the portal plane; the restart along +x meets the wall. */
  PainterlyScene scene;
  build_scene(scene, make_float3(1.0f, 0.0f, 0.0f), BOUNCE_CYCLES, 8);
  const PainterlyPathResult result = trace_one_pixel(scene, HEIGHT / 2, WIDTH / 2);
  CHECK(same_bits(result.radiance.x, 0.5));
  CHECK(same_bits(result.radiance.y, 0.125));
  CHECK(same_bits(result.radiance.z, 0.25));
  /* The portal draws nothing from K: the wall is emission-only (its lobe is weight 0 and the path
   * ends at the wall because continue_after_emitter is off). */
  CHECK(result.k_consumed == 0);
}

TEST_CASE("ray portal: a Direction that misses the wall gives the background, not the wall")
{
  /* Direction (-1, 0, 0) sends the restart away from the wall (x = 5 is behind it); the background
   * is black, so the radiance is zero. A portal that ignored Direction would run along the camera
   * ray (-z) and also see black, so this case shows the wall is reached only by the restart. */
  PainterlyScene scene;
  build_scene(scene, make_float3(-1.0f, 0.0f, 0.0f), BOUNCE_CYCLES, 8);
  const PainterlyPathResult result = trace_one_pixel(scene, HEIGHT / 2, WIDTH / 2);
  CHECK(same_bits(result.radiance.x, 0.0));
  CHECK(same_bits(result.radiance.y, 0.0));
  CHECK(same_bits(result.radiance.z, 0.0));
}

TEST_CASE("ray portal: the collector gives a LOBE_RAY_PORTAL lobe and its closure index")
{
  PainterlyScene scene;
  build_scene(scene, make_float3(1.0f, 0.0f, 0.0f), BOUNCE_CYCLES, 8);
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const PainterlyGlobalsCPU kg = ds.globals();
  const PainterlyRay ray = painterly_camera_generate_ray(&kg, HEIGHT / 2, WIDTH / 2, 0, true);
  PainterlyIntersection isect;
  REQUIRE(painterly_scene_intersect(&kg, ray, &isect));
  ShaderData sd;
  PainterlySvmMaterial material{};
  const PainterlyHitMaterial hit = painterly_hit_material(
      &kg, ray, isect, kg.materials[kg.analytic[isect.index].material], &sd, &material);
  (void)hit;
  CHECK(material.num_lobes == 1);
  CHECK(material.lobes[0].kind == LOBE_RAY_PORTAL);
  CHECK(material.lobes[0].weight.x == 0.5);
  CHECK(material.lobes[0].weight.y == 0.25);
  CHECK(material.lobes[0].weight.z == 1.0);
  CHECK(material.no_lobe == false);
}

TEST_CASE("ray portal: a restart is a transparent vertex and Portal Depth counts it")
{
  /* The path state (path_state.h:118-141): one restart is one transparent bounce and one portal
   * bounce, and no non-transparent bounce; the Light Path getter reads the portal count. */
  PainterlyPathState path = painterly_path_state_camera();
  painterly_path_state_next(&path, LOBE_RAY_PORTAL);
  CHECK(path.bounce == 0);
  CHECK(path.transparent_bounce == 1);
  CHECK(path.portal_bounce == 1);
  CHECK((path.flag & PATH_RAY_TRANSPARENT) != 0);
  CHECK((path.flag & PATH_RAY_MIS_SKIP) != 0);
  CHECK(integrator_state_portal_bounce(nullptr, &path, 0) == 1);
  CHECK(integrator_state_transparent_bounce(&path, 0) == 1);
  CHECK(integrator_state_bounce(&path, 0) == 0);
  painterly_path_state_next(&path, LOBE_RAY_PORTAL);
  CHECK(path.portal_bounce == 2);
  CHECK(path.transparent_bounce == 2);
  /* A transparent lobe does not count a portal. */
  painterly_path_state_next(&path, LOBE_TRANSPARENT);
  CHECK(path.portal_bounce == 2);
  CHECK(path.transparent_bounce == 3);
}

CCL_NAMESPACE_END
