/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* Lobe normals (V1X-LOBENORMAL; SPEC §6, "Lobe normal"). A node material's lobe carries its
 * closure's shading normal N_c, the N that the SVM wrote for the closure. On a triangle the
 * diffuse, mirror and transparent bounces use N_c (flipped to face the incoming ray when
 * two_sided), the glass lobe uses it unflipped, and both bounce modes do the same.
 *
 * What is compared, and how exactly. The tested quad lies in the plane y = -2.75 with axis-aligned
 * vertices, so its geometric normal is exactly (0, +-1, 0) (every cross-product term is an exact
 * float). Every normal the test links is then one of those exact vectors, and normalize() of an
 * exact unit axis is exact, so each comparison below is bit for bit (memcmp):
 * - the lobe of a node material on the quad carries no normal (zero, the hit's) while its Normal
 *   is unlinked, and the linked normal when a Normal input is set (the collector,
 *   painterly_hit_material); linking the Normal to the hit normal is the same default, so it
 *   carries zero too;
 * - linking the Normal to the hit normal changes no bit of the film or of the K counts;
 * - linking it to the negated hit normal changes no bit either, because two_sided flips both to
 *   the face the ray meets (the flip of painterly_triangle_shading_normal);
 * - linking the glass lobe to the hit normal changes no bit (it is the authored normal);
 * - a node material on the quad renders as its constant equivalent, bit for bit, K included, so
 *   the constant triangle lobes (which keep the hit normal and never read the lobe's field) are
 *   unchanged;
 * - a tilted normal changes the film (the test of the power of the comparison).
 * No value here is a tolerance. */

#include <doctest/doctest.h>

#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <functional>
#include <memory>
#include <string>
#include <vector>

#include "cycles/shader_node_registry.h"
#include "graph/node_type.h"
#include "painterly/integrator/buffers.h"
#include "painterly/integrator/path_trace.h"
#include "painterly/kernel/bvh/bvh.h"
#include "painterly/kernel/camera/camera.h"
#include "painterly/kernel/geom/triangle.h"
#include "painterly/kernel/integrator/path.h"
#include "painterly/kernel/svm/collect.h"
#include "painterly/kernel/svm/hit_material.h"
#include "painterly/kernel/svm/shader_data.h"
#include "painterly/scene/device_scene.h"
#include "painterly/scene/scene.h"
#include "painterly/util/thread_pool.h"
#include "scene/shader_graph.h"
#include "scene/shader_nodes.h"

CCL_NAMESPACE_BEGIN

namespace {

/* A small image: the room of the SPEC §9 reference with the left wall replaced by the quad. */
constexpr int WIDTH = 48;
constexpr int HEIGHT = 48;
constexpr int PASSES = 2;
/* The reference knobs (src/blender/addon/sync/reference.py:72-86, SPEC §8). */
constexpr int MAX_DEPTH = 8;
constexpr double DIFFUSE_GAIN = double(0.1f); /* smallpaint_painterly.cpp:209-211 */
constexpr double EMISSION_GAIN = 2.0;         /* smallpaint_painterly.cpp:200 */
constexpr double RAY_EPSILON = double(1e-4f); /* smallpaint_painterly.cpp:39 */
constexpr double LIGHT_EMISSION = 120.0;      /* reference.py LIGHT_EMISSION */
constexpr int QUAD_OBJECT = 5;                /* the object id of the quad */
/* The quad: the reference's left plane n.p + d = 0 with n = (0, 1, 0), d = 2.75, i.e. y = -2.75,
 * over x in [-2.5, 3] and z in [-5.5, 0.5] (between the reference walls). Dyadic corners. */
const float QUAD_VERTICES[12] = {
    -2.5f, -2.75f, -5.5f, 3.0f, -2.75f, -5.5f, 3.0f, -2.75f, 0.5f, -2.5f, -2.75f, 0.5f};
const uint32_t QUAD_TRIANGLES[6] = {0, 1, 2, 0, 2, 3};
/* A tilted normal, not unit length in float: safe_normalize (kernel/svm/closure.h) makes it unit.
 * Any direction that faces the camera side differs from the hit normal. */
const float3 TILTED = make_float3(0.0f, -0.6f, 0.8f);
const float3 DIFFUSE_COLOUR = make_float3(0.5f, 0.25f, 0.125f);

KernelPainterlyLobe lobe(const int kind, const double3 weight, const double ior = 0.0)
{
  KernelPainterlyLobe l{};
  l.kind = kind;
  l.weight = weight;
  l.ior = ior;
  return l;
}

std::unique_ptr<ShaderGraph> new_graph()
{
  painterly_cycles_shader_node_types();
  return std::make_unique<ShaderGraph>();
}

ShaderNode *create_node_by_name(ShaderGraph &graph, const char *type_name)
{
  const NodeType *type = NodeType::find(ustring(type_name));
  REQUIRE(type != nullptr);
  return graph.create_node(type);
}

/* Links the BSDF's Normal input to a Combine XYZ node of `normal`. An unlinked Normal input takes
 * the closure's default (the hit normal), so a value set on the socket alone would change nothing.
 */
void link_normal(ShaderGraph &graph, ShaderNode *bsdf, const float3 normal)
{
  ShaderNode *combine = create_node_by_name(graph, "combine_xyz");
  combine->input("X")->set(normal.x);
  combine->input("Y")->set(normal.y);
  combine->input("Z")->set(normal.z);
  graph.connect(combine->output("Vector"), bsdf->input("Normal"));
}

/* A Diffuse BSDF of DIFFUSE_COLOUR. With `with_normal`, its Normal input is linked to `normal`. */
std::unique_ptr<ShaderGraph> diffuse_graph(const bool with_normal, const float3 normal)
{
  std::unique_ptr<ShaderGraph> graph = new_graph();
  ShaderNode *diffuse = create_node_by_name(*graph, "diffuse_bsdf");
  diffuse->input("Color")->set(DIFFUSE_COLOUR);
  if (with_normal) {
    link_normal(*graph, diffuse, normal);
  }
  graph->connect(diffuse->output("BSDF"), graph->output()->input("Surface"));
  return graph;
}

/* A GGX Glass BSDF, as test_svm_path.cpp builds it. With `with_normal`, its Normal is linked. */
std::unique_ptr<ShaderGraph> glass_graph(const bool with_normal, const float3 normal)
{
  std::unique_ptr<ShaderGraph> graph = new_graph();
  ShaderNode *glass = create_node_by_name(*graph, "glass_bsdf");
  const SocketType *distribution = glass->type->find_input(ustring("distribution"));
  REQUIRE(distribution != nullptr);
  glass->set(*distribution, ustring("ggx"));
  glass->input("Color")->set(make_float3(0.5f, 0.25f, 1.0f));
  glass->input("IOR")->set(1.45f);
  if (with_normal) {
    link_normal(*graph, glass, normal);
  }
  graph->connect(glass->output("BSDF"), graph->output()->input("Surface"));
  return graph;
}

/* A node material whose shader is `graph`. */
int add_node(PainterlyScene &scene, std::unique_ptr<ShaderGraph> graph)
{
  return scene.add_node_material(scene.add_shader(std::move(graph)));
}

int add_constant_diffuse(PainterlyScene &scene, const double3 colour)
{
  return scene.add_material({lobe(LOBE_DIFFUSE, colour, 0.0)}, make_double3(0.0));
}

/* The room (the reference walls and a ghost light) with the quad carrying `tested`, the camera
 * and the knobs. */
void build_room(PainterlyScene &scene, const int tested, const int bounce, const bool two_sided)
{
  const double3 black = make_double3(0.0);
  const int white = scene.add_material({lobe(LOBE_DIFFUSE, make_double3(6.0), 0.0)}, black);
  const int light = scene.add_material({lobe(LOBE_DIFFUSE, black, 0.0)},
                                       make_double3(LIGHT_EMISSION));
  scene.add_sphere(make_double3(-1.9, 0.0, -3.0), 0.5, light, SPHERE_GHOST, -1, nullptr);
  scene.add_plane(make_double3(-1.0, 0.0, 0.0), 2.5, white, -1);
  scene.add_plane(make_double3(0.0, 0.0, 1.0), 5.5, white, -1);
  scene.add_plane(make_double3(1.0, 0.0, 0.0), 3.0, white, -1);
  scene.add_plane(make_double3(0.0, 0.0, -1.0), 0.5, white, -1);
  scene.add_plane(make_double3(0.0, -1.0, 0.0), 2.75, white, -1);

  const std::vector<float> vertices(QUAD_VERTICES, QUAD_VERTICES + 12);
  const std::vector<uint32_t> triangles(QUAD_TRIANGLES, QUAD_TRIANGLES + 6);
  const std::vector<int> tri_material = {tested, tested};
  const int mesh = scene.add_mesh(vertices, triangles, tri_material, {}, {}, {});
  const float identity[12] = {
      1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f};
  scene.add_object(mesh, identity, QUAD_OBJECT);

  scene.set_camera_smallpaint(WIDTH, HEIGHT);
  scene.integrator.set_spiral_frame(SPIRAL_FRAME_SMALLPAINT);
  scene.integrator.set_max_depth(MAX_DEPTH);
  scene.integrator.set_diffuse_gain(float(DIFFUSE_GAIN));
  scene.integrator.set_emission_gain(float(EMISSION_GAIN));
  scene.integrator.set_ray_epsilon(float(RAY_EPSILON));
  scene.integrator.set_continue_after_emitter(true);
  scene.integrator.set_bounce(bounce);
  scene.integrator.set_two_sided(two_sided);
}

/* Renders all passes on one thread, as test_svm_path.cpp's render_one_thread does. */
PainterlyRenderBuffers render_one_thread(PainterlyScene &scene)
{
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  PainterlyThreadPool pool(1);
  PainterlyRenderBuffers buffers;
  buffers.reset(WIDTH, HEIGHT);
  const PainterlyGlobalsCPU kg = ds.globals();
  PainterlyPathTrace trace(kg, buffers, pool);
  const std::atomic<bool> never_cancelled{false};
  REQUIRE(trace.render_passes(0, PASSES, never_cancelled));
  return buffers;
}

/* True when the film sums and the K counts hold the same bits (memcmp, so -0.0 and +0.0 differ).
 */
bool bit_identical(const PainterlyRenderBuffers &a, const PainterlyRenderBuffers &b)
{
  return a.combined.size() == b.combined.size() && a.k_consumed.size() == b.k_consumed.size() &&
         std::memcmp(a.combined.data(), b.combined.data(), a.combined.size() * sizeof(double)) ==
             0 &&
         std::memcmp(a.k_consumed.data(),
                     b.k_consumed.data(),
                     a.k_consumed.size() * sizeof(uint64_t)) == 0;
}

/* Equal components. Not memcmp: -0.0 and +0.0 are the same direction, and n * -1.0 has a -0.0
 * where the normal's own zero is +0.0. Every other value is compared exactly. */
bool same_vector(const double3 a, const double3 b)
{
  return a.x == b.x && a.y == b.y && a.z == b.z;
}

/* The first primary hit (pass 0) on a triangle of material `material`, in row-major order. */
bool first_primary_hit(const PainterlyGlobalsCPU &kg,
                       const int material,
                       PainterlyRay &ray,
                       PainterlyIntersection &isect)
{
  for (int row = 0; row < HEIGHT; row++) {
    for (int col = 0; col < WIDTH; col++) {
      const PainterlyRay r = painterly_camera_generate_ray(&kg, row, col, 0, true);
      PainterlyIntersection hit;
      if (painterly_scene_intersect(&kg, r, &hit) && hit.kind == HIT_TRIANGLE &&
          painterly_triangle_material(&kg, hit) == material)
      {
        ray = r;
        isect = hit;
        return true;
      }
    }
  }
  return false;
}

/* The geometric normal of the quad at its first primary hit, unflipped. It is exactly (0, +-1, 0)
 * (see the header), which the REQUIRE checks. */
double3 quad_normal()
{
  PainterlyScene scene;
  const int tested = add_constant_diffuse(scene, make_double3(0.5));
  build_room(scene, tested, BOUNCE_SMALLPAINT, true);
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const PainterlyGlobalsCPU kg = ds.globals();
  PainterlyRay ray;
  PainterlyIntersection isect;
  REQUIRE(first_primary_hit(kg, tested, ray, isect));
  const double3 n = painterly_triangle_shading_normal(&kg, isect, ray, false);
  REQUIRE(n.x == 0.0);
  REQUIRE(n.z == 0.0);
  REQUIRE(std::abs(n.y) == 1.0);
  return n;
}

/* True when the first primary hit on the quad is a back face (SD_BACKFACING): the SVM's default N
 * is then the negated hit normal (SPEC §6, "Back faces"). The camera of build_room sees the quad
 * from its back, which the expectations below rely on, so they check it. */
bool quad_is_back_face(PainterlyScene &scene, const int tested)
{
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const PainterlyGlobalsCPU kg = ds.globals();
  PainterlyRay ray;
  PainterlyIntersection isect;
  REQUIRE(first_primary_hit(kg, tested, ray, isect));
  ShaderData sd;
  painterly_svm_shader_setup(&kg, ray, isect, kg.materials[tested].cycles_shader, &sd);
  return (sd.flag & SD_BACKFACING) != 0;
}

/* The lobe list the path resolves at the first primary hit on the quad (painterly_hit_material,
 * the function painterly_trace_pixel calls). Returns the first lobe. */
KernelPainterlyLobe first_lobe_at_quad(PainterlyScene &scene, const int tested)
{
  PainterlyDeviceScene ds;
  scene.device_update(ds);
  const PainterlyGlobalsCPU kg = ds.globals();
  PainterlyRay ray;
  PainterlyIntersection isect;
  REQUIRE(first_primary_hit(kg, tested, ray, isect));
  ShaderData sd;
  PainterlySvmMaterial svm{};
  painterly_hit_material(&kg, ray, isect, kg.materials[tested], &sd, &svm);
  REQUIRE(svm.num_lobes >= 1);
  return svm.lobes[0];
}

using MaterialMaker = std::function<int(PainterlyScene &)>;

PainterlyRenderBuffers render_with(const MaterialMaker &make,
                                   const int bounce,
                                   const bool two_sided)
{
  PainterlyScene scene;
  const int tested = make(scene);
  build_room(scene, tested, bounce, two_sided);
  return render_one_thread(scene);
}

/* The bounce modes of SPEC §4. Every film comparison runs in both. */
const int BOUNCE_MODES[2] = {BOUNCE_SMALLPAINT, BOUNCE_CYCLES};

}  // namespace

TEST_CASE("painterly lobe normal: a node triangle's diffuse lobe carries its closure's normal")
{
  const double3 n = quad_normal();

  /* Unlinked: the closure's N is the SVM's default, the hit normal, so the lobe carries zero. */
  PainterlyScene unlinked_scene;
  const int unlinked_tested = add_node(unlinked_scene, diffuse_graph(false, make_float3(0.0f)));
  build_room(unlinked_scene, unlinked_tested, BOUNCE_SMALLPAINT, true);
  CHECK(
      same_vector(first_lobe_at_quad(unlinked_scene, unlinked_tested).normal, make_double3(0.0)));

  /* Linked to the negated hit normal. The quad is hit from its back, so the SVM starts from the
   * negated hit normal (shader_data.h: N is negated on SD_BACKFACING, before the program). The
   * linked -n is that starting normal, so it is the default and the lobe carries zero, the hit's
   * normal, which the path bounces about (the flip to the ray gives the same as before). This
   * expectation was n * -1.0 before the back-face convention (V1X-BACKFACE): then the SVM's N
   * was the unflipped n and -n was not the default. */
  const float3 minus_n = make_float3(float(-n.x), float(-n.y), float(-n.z));
  PainterlyScene linked_scene;
  const int linked_tested = add_node(linked_scene, diffuse_graph(true, minus_n));
  build_room(linked_scene, linked_tested, BOUNCE_SMALLPAINT, true);
  REQUIRE(quad_is_back_face(linked_scene, linked_tested));
  CHECK(same_vector(first_lobe_at_quad(linked_scene, linked_tested).normal, make_double3(0.0)));

  /* A normal that is not the starting normal is carried: a tilted one. */
  PainterlyScene tilted_scene;
  const int tilted_tested = add_node(tilted_scene, diffuse_graph(true, TILTED));
  build_room(tilted_scene, tilted_tested, BOUNCE_SMALLPAINT, true);
  CHECK(painterly_lobe_has_normal(first_lobe_at_quad(tilted_scene, tilted_tested).normal));
}

TEST_CASE("painterly lobe normal: a glass lobe carries its closure's normal, unflipped")
{
  /* The quad is hit from its back, so the SVM starts from -n. A glass Normal linked to +n is the
   * authored normal, which is not the starting normal, so the lobe carries +n (unflipped: the
   * SVM does not negate an authored Normal input). The glass bounce then uses +n, as the
   * unflipped hit normal does (the test below). Before the back-face convention this expectation
   * was zero, because the SVM's N was then +n, the starting normal. */
  const double3 n = quad_normal();
  PainterlyScene scene;
  const float3 plus_n = make_float3(float(n.x), float(n.y), float(n.z));
  const int tested = add_node(scene, glass_graph(true, plus_n));
  build_room(scene, tested, BOUNCE_SMALLPAINT, true);
  REQUIRE(quad_is_back_face(scene, tested));
  CHECK(same_vector(first_lobe_at_quad(scene, tested).normal, n));
}

TEST_CASE(
    "painterly lobe normal: linking the Normal to the hit normal changes no bit (both bounces)")
{
  const double3 n = quad_normal();
  const float3 plus_n = make_float3(float(n.x), float(n.y), float(n.z));
  for (const int bounce : BOUNCE_MODES) {
    const PainterlyRenderBuffers unlinked = render_with(
        [](PainterlyScene &scene) {
          return add_node(scene, diffuse_graph(false, make_float3(0.0f)));
        },
        bounce,
        true);
    const PainterlyRenderBuffers linked = render_with(
        [plus_n](PainterlyScene &scene) { return add_node(scene, diffuse_graph(true, plus_n)); },
        bounce,
        true);
    CHECK(bit_identical(linked, unlinked));
  }
}

TEST_CASE("painterly lobe normal: a two-sided negated Normal faces the ray as the hit normal does")
{
  const double3 n = quad_normal();
  const float3 plus_n = make_float3(float(n.x), float(n.y), float(n.z));
  const float3 minus_n = make_float3(float(-n.x), float(-n.y), float(-n.z));
  for (const int bounce : BOUNCE_MODES) {
    const PainterlyRenderBuffers plus = render_with(
        [plus_n](PainterlyScene &scene) { return add_node(scene, diffuse_graph(true, plus_n)); },
        bounce,
        true);
    const PainterlyRenderBuffers minus = render_with(
        [minus_n](PainterlyScene &scene) { return add_node(scene, diffuse_graph(true, minus_n)); },
        bounce,
        true);
    CHECK(bit_identical(minus, plus));
  }
}

TEST_CASE("painterly lobe normal: linking a glass lobe's Normal to the hit normal changes no bit")
{
  /* bounce = smallpaint only. In bounce = cycles (V1X-TRANSMISSION) a glass closure of the
   * cycles-sampled set is sampled by Cycles' own sampler, which reads the closure's N as the SVM
   * wrote it: on a back face the linked +n is not flipped, so cos_NI <= 0 rejects the sample
   * (kernel/closure/bsdf_microfacet.h:791-792), as Cycles does. The unlinked glass starts from the
   * flipped hit normal and is accepted. That difference is Cycles' rule, not a lobe-normal bug;
   * see the card's open question on SPEC §4/§6. */
  const double3 n = quad_normal();
  const float3 plus_n = make_float3(float(n.x), float(n.y), float(n.z));
  for (const int bounce : {BOUNCE_SMALLPAINT}) {
    const PainterlyRenderBuffers unlinked = render_with(
        [](PainterlyScene &scene) {
          return add_node(scene, glass_graph(false, make_float3(0.0f)));
        },
        bounce,
        true);
    const PainterlyRenderBuffers linked = render_with(
        [plus_n](PainterlyScene &scene) { return add_node(scene, glass_graph(true, plus_n)); },
        bounce,
        true);
    CHECK(bit_identical(linked, unlinked));
  }
}

TEST_CASE("painterly lobe normal: a tilted Normal changes the film, so the comparisons have power")
{
  const double3 n = quad_normal();
  const float3 plus_n = make_float3(float(n.x), float(n.y), float(n.z));
  for (const int bounce : BOUNCE_MODES) {
    const PainterlyRenderBuffers hit_normal = render_with(
        [plus_n](PainterlyScene &scene) { return add_node(scene, diffuse_graph(true, plus_n)); },
        bounce,
        true);
    const PainterlyRenderBuffers tilted = render_with(
        [](PainterlyScene &scene) { return add_node(scene, diffuse_graph(true, TILTED)); },
        bounce,
        true);
    CHECK(!bit_identical(tilted, hit_normal));
  }
}

TEST_CASE("painterly lobe normal: a node diffuse on the quad renders as its constant equivalent")
{
  /* The constant triangle lobes keep the hit normal and never read the lobe's field, so this
   * holds only if the node lobe carries that same normal (both bounce modes). */
  for (const int bounce : BOUNCE_MODES) {
    const PainterlyRenderBuffers constant = render_with(
        [](PainterlyScene &scene) {
          return add_constant_diffuse(scene, make_double3(DIFFUSE_COLOUR));
        },
        bounce,
        true);
    const PainterlyRenderBuffers node = render_with(
        [](PainterlyScene &scene) {
          return add_node(scene, diffuse_graph(false, make_float3(0.0f)));
        },
        bounce,
        true);
    CHECK(bit_identical(node, constant));
  }
}

CCL_NAMESPACE_END
