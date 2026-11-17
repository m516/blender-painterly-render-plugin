/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* painterly_bench: render-speed benchmark and per-hit cost breakdown (research note R2,
 * docs/research/R2-render-performance.md). Not a test: it has no doctest, ctest does not run it,
 * and `make build` does not build it. Run it with `make bench` (BENCH_ARGS passes options).
 *
 * Three scenes, built here in code (no .blend):
 *   smallpaint  SPEC §9's reference scene with its constant lobe materials and reference knobs.
 *   nodes       the same geometry, the six planes as UV-mapped quad meshes, and every material a
 *               node graph: walls Image Texture -> Principled Base Color, Image Texture -> Math
 *               (multiply) -> Principled Roughness; Principled metal and glass spheres; an
 *               Emission light.
 *   cornell     a Cornell box in the style of the user's scene (millimetre coordinates, open
 *               front, two rotated boxes, a quad emitter of strength 100 under the ceiling, a
 *               45 mm perspective camera, black world), every material a Diffuse BSDF or
 *               Emission node graph, as the add-on exports a Blender material.
 *
 * Modes:
 *   render   times device_update and PainterlyPathTrace::render_passes (the work Session.start
 *            does), `--reps` times, and prints every run, the median, min and max, and an
 *            FNV-1a hash of the film and the K counts, so two builds can be checked bit for bit.
 *   profile  one thread: a timed copy of painterly_trace_pixel's walk (each phase between two
 *            rdtsc reads), checked against painterly_trace_pixel bit for bit on every pixel; then
 *            the node-material hits it recorded are re-run with each step of
 *            painterly_hit_material timed apart (ShaderData zeroing, whole and before the closure
 *            array only; setup; svm_eval_nodes; collect). */

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <memory>
#include <string>
#include <vector>

#if defined(__x86_64__) || defined(_M_X64)
#  include <x86intrin.h>
#  define PAINTERLY_BENCH_RDTSC 1
#endif

#include "cycles/shader_node_registry.h"
#include "graph/node_type.h"
#include "painterly/integrator/buffers.h"
#include "painterly/integrator/path_trace.h"
#include "painterly/kernel/integrator/path.h"
#include "painterly/kernel/sample/sampler.h"
#include "painterly/kernel/svm/collect.h"
#include "painterly/kernel/svm/hit_material.h"
#include "painterly/kernel/svm/shader_data.h"
#include "painterly/scene/device_scene.h"
#include "painterly/scene/scene.h"
#include "painterly/util/thread_pool.h"
#include "scene/image.h"
#include "scene/shader_graph.h"
#include "scene/shader_nodes.h"
#include "svm_eval_nodes.h" /* profile mode calls svm_eval_nodes() directly (V1X-SVMTU: no longer via hit_material.h) */

CCL_NAMESPACE_BEGIN

namespace {

/* ------------------------------------------------------------------------------------------- */
/* Clock. */

using steady = std::chrono::steady_clock;

inline uint64_t ticks()
{
#ifdef PAINTERLY_BENCH_RDTSC
  return __rdtsc();
#else
  return uint64_t(
      std::chrono::duration_cast<std::chrono::nanoseconds>(steady::now().time_since_epoch())
          .count());
#endif
}

/* Nanoseconds per tick, measured against steady_clock over 200 ms. */
double ns_per_tick()
{
  const steady::time_point t0 = steady::now();
  const uint64_t c0 = ticks();
  while (steady::now() - t0 < std::chrono::milliseconds(200)) {
  }
  const uint64_t c1 = ticks();
  const double ns = double(
      std::chrono::duration_cast<std::chrono::nanoseconds>(steady::now() - t0).count());
  return ns / double(c1 - c0);
}

/* CPU seconds of the whole process (all threads). On a loaded host wall time also counts the time
 * the render threads wait for a core; CPU time does not, so it is the steadier of the two. */
double process_cpu_seconds()
{
  return double(std::clock()) / double(CLOCKS_PER_SEC);
}

double seconds_since(const steady::time_point t0)
{
  return std::chrono::duration<double>(steady::now() - t0).count();
}

/* ------------------------------------------------------------------------------------------- */
/* Scenes. */

KernelPainterlyLobe lobe(const int kind, const double3 weight, const double ior = 0.0)
{
  KernelPainterlyLobe l{};
  l.kind = kind;
  l.weight = weight;
  l.ior = ior;
  return l;
}

double3 d3(const float x, const float y, const float z)
{
  return make_double3(double(x), double(y), double(z));
}

std::unique_ptr<ShaderGraph> new_graph()
{
  painterly_cycles_shader_node_types();
  return std::make_unique<ShaderGraph>();
}

ShaderNode *node(ShaderGraph &graph, const char *type_name)
{
  const NodeType *type = NodeType::find(ustring(type_name));
  if (type == nullptr) {
    std::fprintf(stderr, "painterly_bench: no node type %s\n", type_name);
    std::exit(2);
  }
  return graph.create_node(type);
}

void set_enum(ShaderNode *n, const char *member_name, const char *enum_name)
{
  n->set(*n->type->find_input(ustring(member_name)), ustring(enum_name));
}

void to_surface(ShaderGraph &graph, ShaderNode *closure, const char *output)
{
  graph.connect(closure->output(output), graph.output()->input("Surface"));
}

int diffuse_material(PainterlyScene &scene, const float3 color)
{
  std::unique_ptr<ShaderGraph> graph = new_graph();
  ShaderNode *diffuse = node(*graph, "diffuse_bsdf");
  diffuse->input("Color")->set(color);
  diffuse->input("Roughness")->set(0.0f);
  to_surface(*graph, diffuse, "BSDF");
  return scene.add_node_material(scene.add_shader(std::move(graph)));
}

int emission_material(PainterlyScene &scene, const float3 color, const float strength)
{
  std::unique_ptr<ShaderGraph> graph = new_graph();
  ShaderNode *emission = node(*graph, "emission");
  emission->input("Color")->set(color);
  emission->input("Strength")->set(strength);
  to_surface(*graph, emission, "Emission");
  return scene.add_node_material(scene.add_shader(std::move(graph)));
}

/* Texture Coordinate UV -> Image Texture -> Principled Base Color; Image Texture -> Math multiply
 * 0.5 -> Roughness. */
int textured_principled_material(PainterlyScene &scene, const int image)
{
  std::unique_ptr<ShaderGraph> graph = new_graph();
  ShaderNode *uv = node(*graph, "texture_coordinate");
  ShaderNode *tex = node(*graph, "image_texture");
  set_image_slot_handle(*tex, scene.image_handle(image));
  graph->connect(uv->output("UV"), tex->input("Vector"));
  set_enum(tex, "extension", "periodic");
  ShaderNode *math = node(*graph, "math");
  set_enum(math, "math_type", "multiply");
  math->input("Value2")->set(0.5f);
  ShaderNode *principled = node(*graph, "principled_bsdf");
  graph->connect(tex->output("Color"), principled->input("Base Color"));
  graph->connect(tex->output("Color"), math->input("Value1"));
  graph->connect(math->output("Value"), principled->input("Roughness"));
  to_surface(*graph, principled, "BSDF");
  return scene.add_node_material(scene.add_shader(std::move(graph)));
}

int principled_material(PainterlyScene &scene,
                        const float3 base_color,
                        const float metallic,
                        const float roughness,
                        const float transmission)
{
  std::unique_ptr<ShaderGraph> graph = new_graph();
  ShaderNode *principled = node(*graph, "principled_bsdf");
  principled->input("Base Color")->set(base_color);
  principled->input("Metallic")->set(metallic);
  principled->input("Roughness")->set(roughness);
  principled->input("Transmission Weight")->set(transmission);
  to_surface(*graph, principled, "BSDF");
  return scene.add_node_material(scene.add_shader(std::move(graph)));
}

/* A 256 x 256 sRGB byte checker of two colours, 16 squares a side, repeating. */
int add_checker_image(PainterlyScene &scene)
{
  constexpr int SIDE = 256;
  PainterlyImagePixels image;
  image.width = SIDE;
  image.height = SIDE;
  image.source_type = IMAGE_DATA_TYPE_BYTE4;
  image.colorspace = PAINTERLY_IMAGE_COLORSPACE_SCENE_LINEAR_SRGB;
  image.is_unassociated_alpha = true;
  image.bytes.resize(size_t(SIDE) * SIDE);
  for (int y = 0; y < SIDE; y++) {
    for (int x = 0; x < SIDE; x++) {
      const bool odd = ((x / 16) + (y / 16)) % 2 != 0;
      image.bytes[size_t(y) * SIDE + x] = odd ? make_uchar4(200, 180, 140, 255) :
                                                make_uchar4(90, 110, 160, 255);
    }
  }
  /* Repeat, as Blender's default Image Texture extension, since the quads' UVs span many tiles. */
  ImageParams params;
  params.extension = EXTENSION_REPEAT;
  return scene.add_image(image, params);
}

void set_reference_knobs(PainterlyScene &scene)
{
  /* src/blender/addon/sync/reference.py apply_reference_knobs. */
  scene.integrator.set_spiral_frame(SPIRAL_FRAME_SMALLPAINT);
  scene.integrator.set_max_depth(20);
  scene.integrator.set_diffuse_gain(0.1f);
  scene.integrator.set_emission_gain(2.0f);
  scene.integrator.set_ray_epsilon(1e-4f);
}

/* SPEC §9, reference.py REFERENCE_SCENE: the three spheres, the six planes, the light. */
struct ReferencePlane {
  double3 normal;
  double d;
};
const ReferencePlane REFERENCE_PLANES[6] = {
    {{-1.0, 0.0, 0.0}, 2.5},
    {{0.0, 0.0, 1.0}, 5.5},
    {{0.0, 1.0, 0.0}, 2.75},
    {{0.0, -1.0, 0.0}, 2.75},
    {{1.0, 0.0, 0.0}, 3.0},
    {{0.0, 0.0, -1.0}, 0.5},
};

void build_smallpaint(PainterlyScene &scene, const int size)
{
  const double3 white = make_double3(1.0);
  const double3 black = make_double3(0.0);
  const int mirror = scene.add_material({lobe(LOBE_MIRROR, white)}, black);
  const int glass = scene.add_material({lobe(LOBE_GLASS, white, 1.5)}, black);
  const int blue = scene.add_material({lobe(LOBE_DIFFUSE, d3(4.0f, 4.0f, 12.0f))}, black);
  const int grey = scene.add_material({lobe(LOBE_DIFFUSE, make_double3(6.0))}, black);
  const int red = scene.add_material({lobe(LOBE_DIFFUSE, d3(10.0f, 2.0f, 2.0f))}, black);
  const int green = scene.add_material({lobe(LOBE_DIFFUSE, d3(2.0f, 10.0f, 2.0f))}, black);
  const int light = scene.add_material({lobe(LOBE_DIFFUSE, black)}, make_double3(120.0));
  const int plane_material[6] = {grey, grey, red, green, grey, grey};

  scene.add_sphere(make_double3(1.45, -0.75, -4.4), 1.05, mirror, SPHERE_GHOST, -1, nullptr);
  scene.add_sphere(make_double3(2.05, 2.0, -3.7), 0.5, glass, SPHERE_GHOST, -1, nullptr);
  scene.add_sphere(make_double3(1.95, -1.75, -3.1), 0.6, blue, SPHERE_GHOST, -1, nullptr);
  for (int i = 0; i < 6; i++) {
    scene.add_plane(REFERENCE_PLANES[i].normal, REFERENCE_PLANES[i].d, plane_material[i], -1);
  }
  scene.add_sphere(make_double3(-1.9, 0.0, -3.0), 0.5, light, SPHERE_GHOST, -1, nullptr);
  scene.set_camera_smallpaint(size, size);
  set_reference_knobs(scene);
}

const float IDENTITY_3X4[12] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0};

/* Adds a mesh of quads (four corners each, counter-clockwise seen from the front), two triangles
 * per quad, corner UVs (0,0) (k,0) (k,k) (0,k) with k = uv_scale, and one object. */
void add_quads(PainterlyScene &scene,
               const std::vector<std::array<double3, 4>> &quads,
               const std::vector<int> &materials,
               const float uv_scale)
{
  std::vector<float> vertices;
  std::vector<uint32_t> triangles;
  std::vector<int> tri_material;
  std::vector<float> uvs;
  const float corner_uv[4][2] = {{0, 0}, {uv_scale, 0}, {uv_scale, uv_scale}, {0, uv_scale}};
  for (size_t q = 0; q < quads.size(); q++) {
    const uint32_t base = uint32_t(vertices.size() / 3);
    for (const double3 &c : quads[q]) {
      vertices.insert(vertices.end(), {float(c.x), float(c.y), float(c.z)});
    }
    const int tris[2][3] = {{0, 1, 2}, {0, 2, 3}};
    for (const auto &t : tris) {
      for (const int k : t) {
        triangles.push_back(base + uint32_t(k));
        uvs.insert(uvs.end(), {corner_uv[k][0], corner_uv[k][1]});
      }
      tri_material.push_back(materials[q]);
    }
  }
  const int mesh = scene.add_mesh(vertices, triangles, tri_material, {}, uvs, {});
  scene.add_object(mesh, IDENTITY_3X4, -1);
}

/* tests/core/scenes.py _plane_quad: the quad of the plane n.p + d = 0, half-size `extent`. */
std::array<double3, 4> plane_quad(const double3 n, const double d, const double extent)
{
  const double3 centre = n * (-d);
  double3 helper = make_double3(0.0);
  const double ax = std::fabs(n.x), ay = std::fabs(n.y), az = std::fabs(n.z);
  if (ax <= ay && ax <= az) {
    helper.x = 1.0;
  }
  else if (ay <= az) {
    helper.y = 1.0;
  }
  else {
    helper.z = 1.0;
  }
  const double3 u = normalize(cross(helper, n));
  const double3 v = cross(n, u);
  return {centre - u * extent - v * extent,
          centre + u * extent - v * extent,
          centre + u * extent + v * extent,
          centre - u * extent + v * extent};
}

void build_nodes(PainterlyScene &scene, const int size)
{
  const int image = add_checker_image(scene);
  const int walls = textured_principled_material(scene, image);
  const int metal = principled_material(scene, make_float3(0.9f, 0.9f, 0.9f), 1.0f, 0.0f, 0.0f);
  const int glass = principled_material(scene, make_float3(1.0f, 1.0f, 1.0f), 0.0f, 0.0f, 1.0f);
  const int blue = principled_material(scene, make_float3(0.3f, 0.3f, 0.9f), 0.0f, 0.5f, 0.0f);
  const int light = emission_material(scene, make_float3(1.0f, 1.0f, 1.0f), 120.0f);

  scene.add_sphere(make_double3(1.45, -0.75, -4.4), 1.05, metal, SPHERE_GHOST, -1, nullptr);
  scene.add_sphere(make_double3(2.05, 2.0, -3.7), 0.5, glass, SPHERE_GHOST, -1, nullptr);
  scene.add_sphere(make_double3(1.95, -1.75, -3.1), 0.6, blue, SPHERE_GHOST, -1, nullptr);
  std::vector<std::array<double3, 4>> quads;
  for (const ReferencePlane &plane : REFERENCE_PLANES) {
    quads.push_back(plane_quad(plane.normal, plane.d, 50.0));
  }
  add_quads(scene, quads, std::vector<int>(6, walls), 25.0f);
  scene.add_sphere(make_double3(-1.9, 0.0, -3.0), 0.5, light, SPHERE_GHOST, -1, nullptr);
  scene.set_camera_smallpaint(size, size);
  set_reference_knobs(scene);
  /* tests/core/scenes.py: a quad keeps smallpaint's plane normal. */
  scene.integrator.set_two_sided(false);
}

/* The quads of an axis-aligned box [lo, hi] rotated by `angle` about z through its centre,
 * outward-facing, without the bottom face. */
std::vector<std::array<double3, 4>> box_quads(const double3 centre,
                                              const double half,
                                              const double height,
                                              const double angle)
{
  const double c = std::cos(angle), s = std::sin(angle);
  auto corner = [&](const double x, const double y, const double z) {
    return make_double3(centre.x + c * x - s * y, centre.y + s * x + c * y, z);
  };
  const double h = half;
  const double3 b[4] = {corner(-h, -h, 0), corner(h, -h, 0), corner(h, h, 0), corner(-h, h, 0)};
  const double3 t[4] = {
      corner(-h, -h, height), corner(h, -h, height), corner(h, h, height), corner(-h, h, height)};
  std::vector<std::array<double3, 4>> quads;
  quads.push_back({t[0], t[1], t[2], t[3]});
  for (int i = 0; i < 4; i++) {
    const int j = (i + 1) % 4;
    quads.push_back({b[i], b[j], t[j], t[i]});
  }
  return quads;
}

void build_cornell(PainterlyScene &scene, const int size)
{
  /* The user's Cornell box (experiments/015 README "Method"): grey 0.4 walls, red and green
   * 0.5, boxes 0.5, all Diffuse BSDF roughness 0; a white Emission of strength 100. */
  const int grey = diffuse_material(scene, make_float3(0.4f, 0.4f, 0.4f));
  const int red = diffuse_material(scene, make_float3(0.5f, 0.0f, 0.0f));
  const int green = diffuse_material(scene, make_float3(0.0f, 0.5f, 0.0f));
  const int box = diffuse_material(scene, make_float3(0.5f, 0.5f, 0.5f));
  const int light = emission_material(scene, make_float3(1.0f, 1.0f, 1.0f), 100.0f);

  /* The room: x in [-556, 0], y in [0, 559.2], z in [0, 548.8], open towards -y. */
  const double X0 = -556.0, X1 = 0.0, Y1 = 559.2, Z1 = 548.8;
  std::vector<std::array<double3, 4>> room = {
      {make_double3(X0, 0, 0),
       make_double3(X1, 0, 0),
       make_double3(X1, Y1, 0),
       make_double3(X0, Y1, 0)},
      {make_double3(X0, 0, Z1),
       make_double3(X0, Y1, Z1),
       make_double3(X1, Y1, Z1),
       make_double3(X1, 0, Z1)},
      {make_double3(X0, Y1, 0),
       make_double3(X1, Y1, 0),
       make_double3(X1, Y1, Z1),
       make_double3(X0, Y1, Z1)},
      {make_double3(X0, 0, 0),
       make_double3(X0, Y1, 0),
       make_double3(X0, Y1, Z1),
       make_double3(X0, 0, Z1)},
      {make_double3(X1, 0, 0),
       make_double3(X1, 0, Z1),
       make_double3(X1, Y1, Z1),
       make_double3(X1, Y1, 0)},
  };
  add_quads(scene, room, {grey, grey, grey, red, green}, 1.0f);
  std::vector<std::array<double3, 4>> boxes = box_quads(
      make_double3(-368.0, 351.0, 0.0), 82.5, 330.0, 0.2967);
  const std::vector<std::array<double3, 4>> small = box_quads(
      make_double3(-185.0, 169.0, 0.0), 82.5, 165.0, -0.2967);
  boxes.insert(boxes.end(), small.begin(), small.end());
  add_quads(scene, boxes, std::vector<int>(boxes.size(), box), 1.0f);
  add_quads(scene,
            {{make_double3(-343, 227, 547.8),
              make_double3(-343, 332, 547.8),
              make_double3(-213, 332, 547.8),
              make_double3(-213, 227, 547.8)}},
            {light},
            1.0f);

  /* A 45 mm lens on a 32 mm sensor, horizontal fit, at (-278, -800, 273) looking along +y
   * (Blender camera space: -z forward, +y up). raster -> camera: x_c = (2x/W - 1) t,
   * y_c = (1 - 2y/H) t, z_c = -1 with t = 16 / 45. */
  const double t = 16.0 / 45.0;
  const double raster_to_camera[16] = {
      2.0 * t / size, 0, 0, -t, 0, -2.0 * t / size, 0, t, 0, 0, 0, -1, 0, 0, 0, 1};
  const double camera_to_world[12] = {1, 0, 0, -278, 0, 0, -1, -800, 0, 1, 0, 273};
  scene.set_camera_perspective(
      size, size, raster_to_camera, camera_to_world, PainterlyCameraFit::FIT_HORIZONTAL);
  scene.set_background(make_double3(0.0));
  scene.integrator.set_max_depth(20);
}

std::unique_ptr<PainterlyScene> build_scene(const std::string &name, const int size)
{
  auto scene = std::make_unique<PainterlyScene>();
  if (name == "smallpaint") {
    build_smallpaint(*scene, size);
  }
  else if (name == "nodes") {
    build_nodes(*scene, size);
  }
  else if (name == "cornell") {
    build_cornell(*scene, size);
  }
  else {
    std::fprintf(stderr, "painterly_bench: unknown scene %s\n", name.c_str());
    std::exit(2);
  }
  return scene;
}

/* ------------------------------------------------------------------------------------------- */
/* render mode. */

uint64_t fnv1a(const void *data, const size_t bytes, uint64_t h)
{
  const unsigned char *p = static_cast<const unsigned char *>(data);
  for (size_t i = 0; i < bytes; i++) {
    h ^= p[i];
    h *= 1099511628211ull;
  }
  return h;
}

struct Stats {
  double median, min, max;
};

Stats stats(std::vector<double> v)
{
  std::sort(v.begin(), v.end());
  const size_t n = v.size();
  const double median = (n % 2) ? v[n / 2] : 0.5 * (v[n / 2 - 1] + v[n / 2]);
  return {median, v.front(), v.back()};
}

void run_render(
    const std::string &name, const int size, const int passes, const int threads, const int reps)
{
  std::unique_ptr<PainterlyScene> scene = build_scene(name, size);
  std::vector<double> update_s, render_s, cpu_s;
  uint64_t first_hash = 0;
  for (int rep = 0; rep < reps; rep++) {
    PainterlyDeviceScene ds;
    steady::time_point t0 = steady::now();
    scene->device_update(ds);
    update_s.push_back(seconds_since(t0));

    PainterlyThreadPool pool(threads);
    PainterlyRenderBuffers buffers;
    buffers.reset(size, size);
    const PainterlyGlobalsCPU kg = ds.globals();
    PainterlyPathTrace trace(kg, buffers, pool);
    const std::atomic<bool> never{false};
    t0 = steady::now();
    const double cpu0 = process_cpu_seconds();
    trace.render_passes(0, passes, never);
    render_s.push_back(seconds_since(t0));
    cpu_s.push_back(process_cpu_seconds() - cpu0);

    uint64_t h = 1469598103934665603ull;
    h = fnv1a(buffers.combined.data(), buffers.combined.size() * sizeof(double), h);
    h = fnv1a(buffers.k_consumed.data(), buffers.k_consumed.size() * sizeof(uint64_t), h);
    if (rep == 0) {
      first_hash = h;
    }
    else if (h != first_hash) {
      std::printf("ERROR: %s: rep %d hash %016llx != %016llx\n",
                  name.c_str(),
                  rep,
                  (unsigned long long)h,
                  (unsigned long long)first_hash);
      std::exit(1);
    }
  }
  const Stats u = stats(update_s), r = stats(render_s), c = stats(cpu_s);
  const double samples = double(size) * size * passes;
  std::printf(
      "render %-10s %dpx %d passes %d threads: render median %.4f s (min %.4f, max %.4f, "
      "spread %.1f%%), cpu median %.4f s (min %.4f, max %.4f), %.3f Msamples/s; device_update "
      "median %.2f ms; hash %016llx\n",
      name.c_str(),
      size,
      passes,
      threads,
      r.median,
      r.min,
      r.max,
      100.0 * (r.max - r.min) / r.median,
      c.median,
      c.min,
      c.max,
      samples / r.median * 1e-6,
      u.median * 1e3,
      (unsigned long long)first_hash);
  std::printf("  runs, wall (s):");
  for (const double s : render_s) {
    std::printf(" %.4f", s);
  }
  std::printf("\n  runs, cpu (s):");
  for (const double s : cpu_s) {
    std::printf(" %.4f", s);
  }
  std::printf("\n");
}

/* ------------------------------------------------------------------------------------------- */
/* profile mode. */

enum Phase {
  PH_CAMERA,
  PH_INTERSECT,
  PH_MISS,
  PH_NORMAL,
  PH_HIT_CONSTANT,
  PH_HIT_NODE,
  PH_SELECT_LOBE,
  PH_BOUNCE_DIFFUSE,
  PH_BOUNCE_OTHER,
  PH_BACKWARD,
  PH_COUNT
};
const char *const PHASE_NAMES[PH_COUNT] = {"camera ray",
                                           "intersect (Embree + analytic)",
                                           "miss (background)",
                                           "normal + material lookup",
                                           "hit material, constant",
                                           "hit material, node (SVM)",
                                           "select lobe",
                                           "diffuse bounce (sampling, K)",
                                           "mirror/glass/transparent bounce",
                                           "backward evaluation"};

struct Profile {
  uint64_t ticks[PH_COUNT] = {};
  uint64_t calls[PH_COUNT] = {};
  uint64_t paths = 0;
  uint64_t path_ticks = 0;
};

/* A node-material hit, kept for the step breakdown. */
struct RecordedHit {
  PainterlyRay ray;
  PainterlyIntersection isect;
  int material;
};

#define PB_TIMED(phase, ...) \
  do { \
    const uint64_t pb_t0 = ticks(); \
    __VA_ARGS__; \
    prof.ticks[phase] += ticks() - pb_t0; \
    prof.calls[phase]++; \
  } while (0)

/* painterly_trace_pixel (painterly/kernel/integrator/path.h) with each phase timed. It must stay
 * the same sequence of calls; main() checks its result against painterly_trace_pixel on every
 * pixel. */
PainterlyPathResult traced_pixel(PainterlyGlobals kg,
                                 int row,
                                 int col,
                                 int pass,
                                 uint64_t *K,
                                 PainterlyPathVertex *scratch,
                                 ShaderData &sd,
                                 PainterlySvmMaterial &svm,
                                 Profile &prof,
                                 std::vector<RecordedHit> &hits,
                                 const size_t max_hits)
{
  const KernelPainterlyIntegrator &p = kg->data->integrator;
  const uint64_t K_start = *K;
  const double3 black = make_double3(0.0);
  PainterlyRay ray;
  PB_TIMED(PH_CAMERA, ray = painterly_camera_generate_ray(kg, row, col, pass, true));
  int n = 0;
  for (int depth = 0; depth < p.max_depth; depth++) {
    PainterlyIntersection isect;
    bool hit;
    PB_TIMED(PH_INTERSECT, hit = painterly_scene_intersect(kg, ray, &isect));
    if (!hit) {
      double3 background;
      PB_TIMED(PH_MISS, background = painterly_background_radiance(kg, ray.d, &sd));
      scratch[n++] = PainterlyPathVertex{
          VERTEX_END, painterly_emission_term(background, p.emission_gain), 0.0, black};
      break;
    }
    bool triangle;
    const KernelPainterlyAnalytic *prim;
    double3 P, N;
    int material_index;
    PB_TIMED(PH_NORMAL, {
      triangle = isect.kind == HIT_TRIANGLE;
      prim = triangle ? nullptr : &kg->analytic[isect.index];
      P = ray.o + ray.d * isect.t;
      N = triangle ? painterly_triangle_shading_normal(kg, isect, ray, p.two_sided != 0) :
                     painterly_analytic_normal(*prim, P);
      material_index = triangle ? painterly_triangle_material(kg, isect) : prim->material;
    });
    const KernelPainterlyMaterial &mat = kg->materials[material_index];
    PainterlyHitMaterial hm;
    if (mat.cycles_shader < 0) {
      PB_TIMED(PH_HIT_CONSTANT, hm = painterly_hit_material(kg, ray, isect, mat, &sd, &svm));
    }
    else {
      if (hits.size() < max_hits) {
        hits.push_back(RecordedHit{ray, isect, material_index});
      }
      PB_TIMED(PH_HIT_NODE, hm = painterly_hit_material(kg, ray, isect, mat, &sd, &svm));
    }
    ray.o = P;
    double3 E = hm.emission;
    if (prim != nullptr && prim->spot.enabled) {
      E = E * painterly_spot_attenuation(prim->spot, N);
    }
    const double3 e_term = painterly_emission_term(E, p.emission_gain);
    if (!p.continue_after_emitter && painterly_is_emitter(hm.emission)) {
      scratch[n++] = PainterlyPathVertex{VERTEX_END, e_term, 0.0, black};
      break;
    }
    KernelPainterlyLobe lobe;
    PB_TIMED(PH_SELECT_LOBE,
             lobe = painterly_select_lobe(kg, hm.lobes, hm.num_lobes, row, col, pass, depth));
    bool path_ends = false;
    if (lobe.kind == LOBE_DIFFUSE) {
      double cost;
      PB_TIMED(PH_BOUNCE_DIFFUSE,
               cost = painterly_diffuse_bounce(p, N, K, row, col, pass, depth, &ray));
      scratch[n++] = PainterlyPathVertex{VERTEX_DIFFUSE, e_term, cost, lobe.weight};
    }
    else {
      const uint64_t t0 = ticks();
      switch (lobe.kind) {
        case LOBE_MIRROR:
          painterly_mirror_bounce(N, &ray);
          scratch[n++] = PainterlyPathVertex{VERTEX_TINT, e_term, 0.0, lobe.weight};
          break;
        case LOBE_GLASS: {
          const double3 N_glass = triangle ?
                                      painterly_triangle_shading_normal(kg, isect, ray, false) :
                                      N;
          if (painterly_glass_bounce(N_glass, lobe.ior, &ray)) {
            scratch[n++] = PainterlyPathVertex{VERTEX_TINT, e_term, 0.0, lobe.weight};
          }
          else {
            scratch[n++] = PainterlyPathVertex{VERTEX_END, e_term, 0.0, black};
            path_ends = true;
          }
          break;
        }
        case LOBE_TRANSPARENT:
          scratch[n++] = PainterlyPathVertex{VERTEX_TINT, e_term, 0.0, lobe.weight};
          break;
        default:
          scratch[n++] = PainterlyPathVertex{VERTEX_END, e_term, 0.0, black};
          path_ends = true;
          break;
      }
      prof.ticks[PH_BOUNCE_OTHER] += ticks() - t0;
      prof.calls[PH_BOUNCE_OTHER]++;
    }
    if (path_ends) {
      break;
    }
  }
  double3 L = black;
  {
    const uint64_t t0 = ticks();
    for (int i = n - 1; i >= 0; i--) {
      const PainterlyPathVertex &v = scratch[i];
      double3 Li = v.emission_term;
      if (v.kind == VERTEX_DIFFUSE) {
        Li.x = Li.x + v.cost * (L.x * v.color.x) * p.diffuse_gain;
        Li.y = Li.y + v.cost * (L.y * v.color.y) * p.diffuse_gain;
        Li.z = Li.z + v.cost * (L.z * v.color.z) * p.diffuse_gain;
      }
      else if (v.kind == VERTEX_TINT) {
        Li.x = Li.x + L.x * v.color.x;
        Li.y = Li.y + L.y * v.color.y;
        Li.z = Li.z + L.z * v.color.z;
      }
      L = Li;
    }
    prof.ticks[PH_BACKWARD] += ticks() - t0;
    prof.calls[PH_BACKWARD]++;
  }
  return PainterlyPathResult{L, *K - K_start};
}

void run_profile(const std::string &name, const int size, const int passes)
{
  std::unique_ptr<PainterlyScene> scene = build_scene(name, size);
  PainterlyDeviceScene ds;
  scene->device_update(ds);
  const PainterlyGlobalsCPU kg_storage = ds.globals();
  const PainterlyGlobals kg = &kg_storage;
  const KernelPainterlyIntegrator &p = kg->data->integrator;
  const double ns = ns_per_tick();

  /* The cost of one empty timed region, subtracted from nothing but reported. */
  Profile empty;
  {
    Profile &prof = empty;
    for (int i = 0; i < 1000000; i++) {
      PB_TIMED(PH_CAMERA, (void)0);
    }
  }
  const double overhead_ns = double(empty.ticks[PH_CAMERA]) / 1e6 * ns;

  std::vector<PainterlyPathVertex> scratch(painterly_scratch_vertices(p));
  std::vector<PainterlyPathVertex> scratch_ref(painterly_scratch_vertices(p));
  ShaderData *sd = new ShaderData();
  PainterlySvmMaterial *svm = new PainterlySvmMaterial();
  Profile prof;
  std::vector<RecordedHit> hits;
  const size_t max_hits = 200000;
  uint64_t mismatches = 0;
  const steady::time_point t_all = steady::now();
  for (int pass = 0; pass < passes; pass++) {
    for (int row = 0; row < size; row++) {
      uint64_t K = painterly_chain_start(p, row, 0, pass);
      for (int col = 0; col < size; col++) {
        uint64_t K_ref = K;
        const PainterlyPathResult ref = painterly_trace_pixel(
            kg, row, col, pass, &K_ref, scratch_ref.data());
        const uint64_t t0 = ticks();
        const PainterlyPathResult got = traced_pixel(
            kg, row, col, pass, &K, scratch.data(), *sd, *svm, prof, hits, max_hits);
        prof.path_ticks += ticks() - t0;
        prof.paths++;
        if (K != K_ref || std::memcmp(&ref.radiance, &got.radiance, sizeof(double3)) != 0) {
          mismatches++;
        }
      }
    }
  }
  const double wall = seconds_since(t_all);
  if (mismatches != 0) {
    std::printf("ERROR: the timed walk differs from painterly_trace_pixel on %llu pixels\n",
                (unsigned long long)mismatches);
    std::exit(1);
  }

  uint64_t hits_total = prof.calls[PH_HIT_CONSTANT] + prof.calls[PH_HIT_NODE];
  std::printf(
      "profile %s %dpx %d passes (1 thread): %llu paths, %.2f hits/path, %.1f ns/path, "
      "timer overhead %.1f ns/region, walk == painterly_trace_pixel on every pixel "
      "(%.2f s incl. the reference walk)\n",
      name.c_str(),
      size,
      passes,
      (unsigned long long)prof.paths,
      double(hits_total) / double(prof.paths),
      double(prof.path_ticks) * ns / double(prof.paths),
      overhead_ns,
      wall);
  std::printf("  %-34s %12s %10s %10s %8s\n", "phase", "calls", "ns/call", "ns/path", "share");
  for (int i = 0; i < PH_COUNT; i++) {
    if (prof.calls[i] == 0) {
      continue;
    }
    const double t = double(prof.ticks[i]) * ns;
    std::printf("  %-34s %12llu %10.1f %10.1f %7.1f%%\n",
                PHASE_NAMES[i],
                (unsigned long long)prof.calls[i],
                t / double(prof.calls[i]),
                t / double(prof.paths),
                100.0 * double(prof.ticks[i]) / double(prof.path_ticks));
  }

  if (hits.empty()) {
    delete sd;
    delete svm;
    return;
  }
  /* The steps of painterly_hit_material on the recorded node hits, in the kernel's order on one
   * reused ShaderData: zeroing, setup, svm_eval_nodes, collect. */
  /* Two clearings are timed, each followed by the same setup, evaluation and collect: the whole
   * `*sd = ShaderData{}` (painterly_hit_material before CORE-5) and the zeroing of the bytes
   * before the closure array only (painterly_svm_shader_data_clear since CORE-5, written out here
   * so the table means the same on a build of either). */
  enum { ST_ZERO_WHOLE, ST_ZERO_HEADER, ST_SETUP, ST_EVAL, ST_COLLECT, ST_COUNT };
  const char *const step_names[ST_COUNT] = {"zeroing, whole (*sd = ShaderData{})",
                                            "zeroing, fields before closure[]",
                                            "painterly_svm_shader_setup",
                                            "svm_eval_nodes",
                                            "painterly_svm_collect"};
  const size_t header_bytes = size_t(reinterpret_cast<const char *>(sd->closure) -
                                     reinterpret_cast<const char *>(sd));
  uint64_t st[ST_COUNT] = {};
  int closures = 0;
  constexpr int ROUNDS = 3;
  for (int round = 0; round < ROUNDS; round++) {
    for (const int clearing : {int(ST_ZERO_WHOLE), int(ST_ZERO_HEADER)}) {
      for (const RecordedHit &h : hits) {
        const KernelPainterlyMaterial &mat = kg->materials[h.material];
        const uint64_t c0 = ticks();
        if (clearing == ST_ZERO_WHOLE) {
          *sd = ShaderData{};
        }
        else {
          std::memset(static_cast<void *>(sd), 0, header_bytes);
        }
        const uint64_t c1 = ticks();
        painterly_svm_shader_setup(kg, h.ray, h.isect, mat.cycles_shader, sd);
        const uint64_t c2 = ticks();
        svm_eval_nodes<painterly_svm_surface_feature_mask, SHADER_TYPE_SURFACE>(
            kg->cycles, nullptr, sd, nullptr, PathRayVisibility(0), uint32_t(0));
        const uint64_t c3 = ticks();
        painterly_svm_collect(sd, svm);
        const uint64_t c4 = ticks();
        st[clearing] += c1 - c0;
        st[ST_SETUP] += c2 - c1;
        st[ST_EVAL] += c3 - c2;
        st[ST_COLLECT] += c4 - c3;
        closures += sd->num_closure;
      }
    }
  }
  /* Each clearing ran ROUNDS times per hit; the other steps ran twice as often. */
  const double per_clearing = double(ROUNDS) * double(hits.size());
  std::printf(
      "  node-hit steps over %zu recorded hits (%.2f closures/hit, %zu-byte ShaderData, %zu bytes "
      "before closure[]):\n",
      hits.size(),
      closures / (2.0 * per_clearing),
      sizeof(ShaderData),
      header_bytes);
  for (int i = 0; i < ST_COUNT; i++) {
    const double calls = (i == ST_ZERO_WHOLE || i == ST_ZERO_HEADER) ? per_clearing :
                                                                       2.0 * per_clearing;
    std::printf("    %-40s %10.1f ns/hit\n", step_names[i], double(st[i]) * ns / calls);
  }
  delete sd;
  delete svm;
}

}  // namespace

CCL_NAMESPACE_END

int main(int argc, char **argv)
{
  using namespace ccl;
  std::string mode = "render";
  std::vector<std::string> scenes = {"smallpaint", "nodes", "cornell"};
  int size = 128, passes = 8, threads = 1, reps = 7;
  for (int i = 1; i < argc; i++) {
    const std::string a = argv[i];
    auto next = [&]() -> std::string {
      if (i + 1 >= argc) {
        std::fprintf(stderr, "painterly_bench: %s needs a value\n", a.c_str());
        std::exit(2);
      }
      return argv[++i];
    };
    if (a == "--mode") {
      mode = next();
    }
    else if (a == "--scene") {
      scenes = {next()};
    }
    else if (a == "--size") {
      size = std::atoi(next().c_str());
    }
    else if (a == "--passes") {
      passes = std::atoi(next().c_str());
    }
    else if (a == "--threads") {
      threads = std::atoi(next().c_str());
    }
    else if (a == "--reps") {
      reps = std::atoi(next().c_str());
    }
    else {
      std::fprintf(stderr,
                   "usage: painterly_bench [--mode render|profile] [--scene smallpaint|nodes|"
                   "cornell] [--size N] [--passes N] [--threads N (0 = all)] [--reps N]\n");
      return 2;
    }
  }
  for (const std::string &scene : scenes) {
    if (mode == "render") {
      run_render(scene, size, passes, threads, reps);
    }
    else if (mode == "profile") {
      run_profile(scene, size, passes);
    }
    else {
      std::fprintf(stderr, "painterly_bench: unknown mode %s\n", mode.c_str());
      return 2;
    }
  }
  return 0;
}
