/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

// Tests of painterly/kernel/closure/bounce.h (T3.9, T3.19). The reference is smallpaint's code:
// Vec and hemisphere() (smallpaint_ref.h), and the three bounce blocks of trace()
// (smallpaint_painterly.cpp:203-237), copied below with their inputs turned into arguments. For
// alpha > 0 it is the oracle's --alpha lines on top of smallpaint's diffuse block, and the
// zero-length d of SPEC §4 is checked against exact constants. The comparisons are bitwise
// (std::memcmp), so they allow no tolerance and tell -0.0 from +0.0. The one comparison with a
// tolerance is the |d| = 1 check of alpha = 1, whose bound is justified where it is defined.

#include <doctest/doctest.h>

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <limits>
#include <random>

#include "painterly/kernel/closure/bounce.h"
#include "painterly/kernel/sample/sampler.h"

#include "bitwise.h"
#include "smallpaint_ref.h"
#include "test_ray.h"

// smallpaint's three bounce blocks of trace(), copied from
// third_party/smallpaint/smallpaint_painterly/smallpaint_painterly.cpp. Each block is the original
// with its inputs turned into arguments: the Halton draws become u1 and u2, the ray direction
// becomes d, and params["refr_index"] becomes n. Nothing else changed. They call smallpaint's Vec
// and hemisphere(), which smallpaint_ref.h holds verbatim. clang-format is off, so that the copy
// keeps the source's tabs.
// clang-format off
namespace smallpaint_bounce_ref {
using smallpaint_ref::Vec;
using smallpaint_ref::hemisphere;

// trace(), type 1 (smallpaint_painterly.cpp:203-206). The Halton draws hal.get() and hal2.get() are
// the arguments u1 and u2. The original's `ray.d` is d. Returns the cost.
double diffuse_block(Vec N, Vec &d, double u1, double u2) {
	d = (N + hemisphere(u1, u2));
	double cost = d.dot(N);
	return cost;
}

// trace(), type 2 (smallpaint_painterly.cpp:215-216).
void mirror_block(Vec N, Vec &d) {
	double cost = d.dot(N);
	d = (d - N*(cost * 2)).norm();
}

// trace(), type 3 (smallpaint_painterly.cpp:224-237). n is params["refr_index"]. Returns false where
// the original reaches `else return;`, which is total internal reflection.
bool glass_block(Vec N, Vec &d, double n) {
	if (N.dot(d) > 0) {
		N = N*-1;
		n = 1 / n;
	}
	n = 1 / n;
	double cost1 = (N.dot(d))*-1;
	double cost2 = 1.0 - n*n*(1.0 - cost1*cost1);
	if (cost2 > 0) {
		d = (d*n) + (N*(n*cost1 - sqrt(cost2)));
		d = d.norm();
		return true;
	} else return false;
}
}  // namespace smallpaint_bounce_ref
// clang-format on

CCL_NAMESPACE_BEGIN

namespace {

// Seed of std::mt19937_64. The C++ standard fixes its output sequence, so the inputs are the same
// on every platform. The value itself has no meaning.
constexpr std::uint64_t BOUNCE_TEST_SEED = 0xB0CE;
// Random inputs per check (T3.9 card: 10^5).
constexpr int BITWISE_TEST_DRAWS = 100000;
// K is drawn from [0, 2^22) (T3.9 card). K + 1 is then below 2^23, the period of vdc (SPEC §2), so
// every reference draw is an ordinary vdc value, and no chain reaches the wrap (SPEC §3).
constexpr std::uint64_t K_DRAW_LIMIT = std::uint64_t(1) << PAINTERLY_K0_BITS;
// The incoming d is drawn from [-DIRECTION_BOUND, DIRECTION_BOUND)^3, so it is unnormalized (SPEC
// §6), with length at most sqrt(3). Both signs of dot(N, d) occur, so the flip of the glass lobe
// is tested.
constexpr double DIRECTION_BOUND = 1.0;
// Origins are drawn from [-ORIGIN_BOUND, ORIGIN_BOUND)^3. The bounces must leave them unchanged.
constexpr double ORIGIN_BOUND = 1.0;
// Refractive index of the glass test, drawn from [GLASS_IOR_MIN, GLASS_IOR_MAX). The lower end is
// air and the upper end is above the index of common glass. Both total internal reflection and
// refraction occur in this range, and the test checks that both were drawn.
constexpr double GLASS_IOR_MIN = 1.0;
constexpr double GLASS_IOR_MAX = 2.0;
// Seed of the stateless RNG in the independent-u2 test. Any value works: the kernel and the oracle
// evaluate the same hash.
constexpr std::uint32_t U2_TEST_SEED = 7;
// Bound on | |d| - 1 | with alpha = 1. The identity |d| * |d|^-1 = 1 holds up to the round-off of
// sqrt, pow and the product, each a few units of 2^-52 (about 2.2e-16). 1e-12 is the float64
// round-off bound that CLAUDE.md allows for an analytic identity, so it is not a hand-picked
// tolerance.
constexpr double FLOAT64_ROUND_OFF_RTOL = 1e-12;
// alpha > 0 values of the bitwise test against the oracle's --alpha lines: the alphas of the
// first-light renders alpha_025, alpha_05 and alpha_1. alpha = 0 is the smallpaint test above.
constexpr double ORACLE_ALPHAS[] = {0.25, 0.5, 1.0};
// K before the zero draw of the zero-length test (T3.19). The draw is vdc(2^23) = vdc(0) = 0
// (SPEC §2), so u1 = u2 = 0 and s = (1, 0, 0).
constexpr std::uint64_t ZERO_DRAW_K0 = (std::uint64_t(1) << PAINTERLY_VDC_BITS) - 1;
// alpha values of the zero-length test: 0 (the default, where the rule changes nothing) and the
// three alphas of ORACLE_ALPHAS, whose first-light renders held NaN pixels before the rule.
constexpr double ZERO_LENGTH_ALPHAS[] = {0.0, 0.25, 0.5, 1.0};
// The spiral frame of the permuted-frame test (TQ.1 F20), row-major: the signed axis permutation
// with rows (0, 0, -1), (1, 0, 0) and (0, -1, 0). It is a rotation (det 1), as every spiral frame
// of SPEC §1 is. It moves every axis and is not symmetric, so an ignored, transposed or
// misindexed F changes the result. Its entries are exact, so F s is exact (see the test).
constexpr double PERMUTED_SPIRAL_FRAME[9] = {0.0, 0.0, -1.0, 1.0, 0.0, 0.0, 0.0, -1.0, 0.0};

// One random input of a bounce: a unit normal N, an origin, an unnormalized incoming direction,
// the sequence counter K0 before the draw, and the indices of the stateless RNG.
struct BounceCase {
  Triple normal;
  Triple origin;
  Triple incoming;
  std::uint64_t K0;
  int row, col, pass, depth;
};

// One random bounce input. The draws happen in a fixed order, so the sequence is the same on every
// platform.
BounceCase draw_case(std::mt19937_64 &rng)
{
  BounceCase c{};
  c.normal = random_unit_normal(rng);
  c.origin = uniform_triple(rng, -ORIGIN_BOUND, ORIGIN_BOUND);
  c.incoming = uniform_triple(rng, -DIRECTION_BOUND, DIRECTION_BOUND);
  c.K0 = rng() & (K_DRAW_LIMIT - 1);
  c.row = draw_index(rng);
  c.col = draw_index(rng);
  c.pass = draw_index(rng);
  c.depth = draw_index(rng);
  return c;
}

// The identity spiral frame (SPEC §1). The other entries are already zero, because the caller
// value-initializes the integrator.
void set_identity_frame(KernelPainterlyIntegrator &p)
{
  p.spiral_frame[0] = 1.0;
  p.spiral_frame[4] = 1.0;
  p.spiral_frame[8] = 1.0;
}

// The oracle's diffuse lines with --alpha (trace() in src/app/smallpaint_oracle.cpp, items 13 and
// 22 of src/app/CHANGES.md): smallpaint's d = N + hemisphere(u1, u2), then d * |d|^-alpha, which
// is skipped for d = 0 (SPEC §4), then the cost of the rescaled d. Returns the cost.
double oracle_alpha_block(const smallpaint_bounce_ref::Vec &N,
                          smallpaint_bounce_ref::Vec &d,
                          const double u1,
                          const double u2,
                          const double alpha)
{
  d = (N + smallpaint_bounce_ref::hemisphere(u1, u2));
  if (d.x != 0 || d.y != 0 || d.z != 0) {
    d = d * std::pow(d.length(), -alpha);
  }
  return d.dot(N);
}

}  // namespace

TEST_CASE(
    "diffuse bounce is bitwise smallpaint's hemisphere block: spiral identity, alpha 0, u2 = u1")
{
  std::mt19937_64 rng(BOUNCE_TEST_SEED);
  KernelPainterlyIntegrator p{};
  p.u2_mode = U2_SAME;
  p.alpha = 0.0;
  set_identity_frame(p);

  int mismatches = 0;
  for (int draw = 0; draw < BITWISE_TEST_DRAWS; draw++) {
    const BounceCase c = draw_case(rng);
    PainterlyRay ray = make_ray(c.origin, c.incoming);
    std::uint64_t K = c.K0;
    const double cost = painterly_diffuse_bounce(
        p, to_double3(c.normal), &K, c.row, c.col, c.pass, c.depth, &ray);

    // The original draws u1 = u2 = vdc after K <- K + 1 (SPEC §4). vdc equals smallpaint's
    // Halton::next() bit for bit for K < 2^23, which test_sampler.cpp checks (T3.6), so the
    // reference takes the value as its input.
    const double u = painterly_vdc(c.K0 + 1);
    smallpaint_bounce_ref::Vec d_ref;
    const double cost_ref = smallpaint_bounce_ref::diffuse_block(to_ref(c.normal), d_ref, u, u);

    const bool same = K == c.K0 + 1 && same_bits(cost, cost_ref) &&
                      same_vec(ray.d, to_double3(d_ref)) && same_vec(ray.o, to_double3(c.origin));
    mismatches += !same;
  }
  CHECK_EQ(mismatches, 0);
}

TEST_CASE(
    "independent u2 is the second draw rng_unit(PURPOSE_U2, depth, row, col, pass) (SPEC §2, §4)")
{
  std::mt19937_64 rng(BOUNCE_TEST_SEED);
  KernelPainterlyIntegrator p{};
  p.u2_mode = U2_INDEPENDENT;
  p.seed = U2_TEST_SEED;
  p.alpha = 0.0;
  set_identity_frame(p);

  int mismatches = 0;
  for (int draw = 0; draw < BITWISE_TEST_DRAWS; draw++) {
    const BounceCase c = draw_case(rng);
    PainterlyRay ray = make_ray(c.origin, c.incoming);
    std::uint64_t K = c.K0;
    const double cost = painterly_diffuse_bounce(
        p, to_double3(c.normal), &K, c.row, c.col, c.pass, c.depth, &ray);

    // u1 is the vdc draw as before. u2 is the oracle's rng_unit, the hash that SPEC §2 defines.
    const double u1 = painterly_vdc(c.K0 + 1);
    const double u2 = smallpaint_oracle::rng_unit(U2_TEST_SEED,
                                                  std::uint32_t(PURPOSE_U2),
                                                  std::uint32_t(c.depth),
                                                  std::uint32_t(c.row),
                                                  std::uint32_t(c.col),
                                                  std::uint32_t(c.pass));
    smallpaint_bounce_ref::Vec d_ref;
    const double cost_ref = smallpaint_bounce_ref::diffuse_block(to_ref(c.normal), d_ref, u1, u2);

    const bool same = K == c.K0 + 1 && same_bits(cost, cost_ref) &&
                      same_vec(ray.d, to_double3(d_ref)) && same_vec(ray.o, to_double3(c.origin));
    mismatches += !same;
  }
  CHECK_EQ(mismatches, 0);
}

TEST_CASE("diffuse bounce with alpha = 1 gives |d| = 1 within float64 round-off")
{
  std::mt19937_64 rng(BOUNCE_TEST_SEED);
  KernelPainterlyIntegrator p{};
  p.u2_mode = U2_SAME;
  p.alpha = 1.0;
  set_identity_frame(p);

  double worst = 0.0;
  for (int draw = 0; draw < BITWISE_TEST_DRAWS; draw++) {
    const BounceCase c = draw_case(rng);
    PainterlyRay ray = make_ray(c.origin, c.incoming);
    std::uint64_t K = c.K0;
    painterly_diffuse_bounce(p, to_double3(c.normal), &K, c.row, c.col, c.pass, c.depth, &ray);
    // The expected length is 1, so the relative and absolute bounds coincide.
    worst = std::max(worst, std::fabs(len(ray.d) - 1.0));
  }
  CHECK(worst <= FLOAT64_ROUND_OFF_RTOL);
}

TEST_CASE("diffuse bounce with alpha > 0 is bitwise the oracle's --alpha lines")
{
  for (const double alpha : ORACLE_ALPHAS) {
    CAPTURE(alpha);
    std::mt19937_64 rng(BOUNCE_TEST_SEED);
    KernelPainterlyIntegrator p{};
    p.u2_mode = U2_SAME;
    p.alpha = alpha;
    set_identity_frame(p);

    int mismatches = 0;
    for (int draw = 0; draw < BITWISE_TEST_DRAWS; draw++) {
      const BounceCase c = draw_case(rng);
      PainterlyRay ray = make_ray(c.origin, c.incoming);
      std::uint64_t K = c.K0;
      const double cost = painterly_diffuse_bounce(
          p, to_double3(c.normal), &K, c.row, c.col, c.pass, c.depth, &ray);

      const double u = painterly_vdc(c.K0 + 1);
      smallpaint_bounce_ref::Vec d_ref;
      const double cost_ref = oracle_alpha_block(to_ref(c.normal), d_ref, u, u, alpha);

      const bool same = K == c.K0 + 1 && same_bits(cost, cost_ref) &&
                        same_vec(ray.d, to_double3(d_ref)) &&
                        same_vec(ray.o, to_double3(c.origin));
      mismatches += !same;
    }
    CHECK_EQ(mismatches, 0);
  }
}

TEST_CASE("zero-length diffuse d stays 0 with cost +0.0 for every alpha (SPEC §4)")
{
  // F = I and N = (-1, 0, 0), the normal of smallpaint's bottom plane (SPEC §9). The draw after
  // ZERO_DRAW_K0 is 0, so s = (1, 0, 0) and d = N + F s = (+0, +0, +0) exactly. The origin is a
  // point of the bottom plane, x = 2.5; the bounce must leave it unchanged. The incoming direction
  // is overwritten.
  const double3 N = make_double3(-1.0, 0.0, 0.0);
  const double3 origin = make_double3(2.5, 0.0, -3.0);
  const double3 incoming = make_double3(1.0, 0.0, 0.0);
  const double3 zero_direction = make_double3(0.0, 0.0, 0.0);
  REQUIRE(same_bits(painterly_vdc(ZERO_DRAW_K0 + 1), 0.0));

  for (const double alpha : ZERO_LENGTH_ALPHAS) {
    CAPTURE(alpha);
    KernelPainterlyIntegrator p{};
    p.u2_mode = U2_SAME;
    p.alpha = alpha;
    set_identity_frame(p);
    PainterlyRay ray{origin, incoming};
    std::uint64_t K = ZERO_DRAW_K0;
    const double cost = painterly_diffuse_bounce(p, N, &K, 0, 0, 0, 0, &ray);

    CHECK_EQ(K, ZERO_DRAW_K0 + 1);
    CHECK(same_vec(ray.d, zero_direction));
    CHECK(same_bits(cost, 0.0));
    CHECK(same_vec(ray.o, origin));
  }

  // The expression before the rule, d * pow(|d|, -alpha), on the same d. For alpha = 0 (-alpha is
  // -0.0) it is d * pow(0, -0) = d * 1 = d, the result checked above, so the rule changes nothing
  // there. For alpha > 0 it is 0 * inf = NaN in every component: the case that the rule removes.
  const double3 d_before_rule = zero_direction * std::pow(len(zero_direction), -0.0);
  CHECK(same_vec(d_before_rule, zero_direction));
  for (const double alpha : ORACLE_ALPHAS) {
    CAPTURE(alpha);
    const double3 d_literal = zero_direction * std::pow(len(zero_direction), -alpha);
    CHECK((std::isnan(d_literal.x) && std::isnan(d_literal.y) && std::isnan(d_literal.z)));
  }
}

TEST_CASE("mirror bounce is bitwise smallpaint's mirror block for unnormalized incoming d")
{
  std::mt19937_64 rng(BOUNCE_TEST_SEED);
  int mismatches = 0;
  for (int draw = 0; draw < BITWISE_TEST_DRAWS; draw++) {
    const BounceCase c = draw_case(rng);
    PainterlyRay ray = make_ray(c.origin, c.incoming);
    painterly_mirror_bounce(to_double3(c.normal), &ray);

    smallpaint_bounce_ref::Vec d_ref = to_ref(c.incoming);
    smallpaint_bounce_ref::mirror_block(to_ref(c.normal), d_ref);

    const bool same = same_vec(ray.d, to_double3(d_ref)) && same_vec(ray.o, to_double3(c.origin));
    mismatches += !same;
  }
  CHECK_EQ(mismatches, 0);
}

TEST_CASE(
    "glass bounce is bitwise smallpaint's glass block; total internal reflection leaves the ray "
    "unchanged")
{
  std::mt19937_64 rng(BOUNCE_TEST_SEED);
  int mismatches = 0;
  int refracted = 0;
  int total_internal_reflection = 0;
  for (int draw = 0; draw < BITWISE_TEST_DRAWS; draw++) {
    const BounceCase c = draw_case(rng);
    const double ior = uniform(rng, GLASS_IOR_MIN, GLASS_IOR_MAX);
    PainterlyRay ray = make_ray(c.origin, c.incoming);
    const bool refracts = painterly_glass_bounce(to_double3(c.normal), ior, &ray);

    smallpaint_bounce_ref::Vec d_ref = to_ref(c.incoming);
    const bool refracts_ref = smallpaint_bounce_ref::glass_block(to_ref(c.normal), d_ref, ior);

    // On total internal reflection the original returns before it touches d, so d_ref is still the
    // incoming direction, and the comparison of ray.d checks that the kernel left it unchanged
    // too.
    bool same = refracts == refracts_ref && same_vec(ray.o, to_double3(c.origin)) &&
                same_vec(ray.d, to_double3(d_ref));
    mismatches += !same;
    refracted += refracts;
    total_internal_reflection += !refracts;
  }
  CHECK_EQ(mismatches, 0);
  CHECK_GT(refracted, 0);
  CHECK_GT(total_internal_reflection, 0);
}

TEST_CASE("diffuse bounce with a permuted spiral frame is bitwise smallpaint's N + F s (SPEC §1)")
{
  // F = PERMUTED_SPIRAL_FRAME. Each row of F has one nonzero entry, +1 or -1, so each component
  // of F s is one component of s, maybe negated: F s = (-s.z, s.x, -s.y). The other two products
  // of a row are zeros, and adding a zero to a nonzero value leaves it unchanged. s has no zero
  // component: s.z = u1 = vdc(K0 + 1) lies in (0, 1) for K0 + 1 in [1, 2^22], so r > 0, and the
  // angle 2 PI u1 is a nonzero double below 2 pi, whose sine and cosine are never 0. The reference
  // is smallpaint's diffuse block with s replaced by that permutation of hemisphere(u, u):
  // d = N + s' and cost = d.N (smallpaint_painterly.cpp:205-206), bit for bit.
  std::mt19937_64 rng(BOUNCE_TEST_SEED);
  KernelPainterlyIntegrator p{};
  p.u2_mode = U2_SAME;
  p.alpha = 0.0;
  std::copy(PERMUTED_SPIRAL_FRAME, PERMUTED_SPIRAL_FRAME + 9, p.spiral_frame);

  int mismatches = 0;
  for (int draw = 0; draw < BITWISE_TEST_DRAWS; draw++) {
    const BounceCase c = draw_case(rng);
    PainterlyRay ray = make_ray(c.origin, c.incoming);
    std::uint64_t K = c.K0;
    const double cost = painterly_diffuse_bounce(
        p, to_double3(c.normal), &K, c.row, c.col, c.pass, c.depth, &ray);

    const double u = painterly_vdc(c.K0 + 1);
    const smallpaint_bounce_ref::Vec s = smallpaint_bounce_ref::hemisphere(u, u);
    const smallpaint_bounce_ref::Vec N_ref = to_ref(c.normal);
    const smallpaint_bounce_ref::Vec d_ref = N_ref + smallpaint_bounce_ref::Vec(-s.z, s.x, -s.y);
    const double cost_ref = d_ref.dot(N_ref);

    const bool same = K == c.K0 + 1 && same_bits(cost, cost_ref) &&
                      same_vec(ray.d, to_double3(d_ref)) && same_vec(ray.o, to_double3(c.origin));
    mismatches += !same;
  }
  CHECK_EQ(mismatches, 0);
}

// ---------------------------------------------------------------------------------------------
// bounce = cycles (SPEC §4, Cycles-consistent bounce). The expected values are SPEC §4's formulas
// written out in the test, with the same operations in the same order. Every comparison is exact.
// ---------------------------------------------------------------------------------------------

namespace {

// Seed of the stateless RNG in the Cycles tests. Any value works: the kernel and the test evaluate
// the same hash.
constexpr std::uint32_t CYCLES_TEST_SEED = 11;
// max_depth of the Cycles tests (SPEC §6 reference value).
constexpr int CYCLES_TEST_MAX_DEPTH = 20;
// Image size of the image-chain base test. It is not a tuning value: any size exercises the
// formula, and the two differ so that a swapped W and H changes the result.
constexpr int CYCLES_TEST_WIDTH = 37;
constexpr int CYCLES_TEST_HEIGHT = 23;
// Lane length of the lane-chain base test. It does not divide the column range, so the last lane
// is short, as SPEC §3 allows.
constexpr int CYCLES_TEST_LANE_LENGTH = 5;
// Pass and row ranges of the base test, and the number of random cases per check.
constexpr int CYCLES_TEST_PASSES = 7;
constexpr int CYCLES_TEST_ROWS = 19;
constexpr int CYCLES_TEST_CASES = 100000;
// Arbitrary counters that the draw index must ignore (the second test).
constexpr std::uint64_t CYCLES_K_OFFSETS[] = {0, 12345, 999999, (std::uint64_t(1) << 22) - 1};

// K0 of the chain (SPEC §3) with lane_in_row, phase lock off, written from the definition.
std::uint64_t test_chain_k0(const int row, const int lane_in_row, const int pass)
{
  const std::uint32_t h = smallpaint_oracle::rng_u32(CYCLES_TEST_SEED,
                                                     std::uint32_t(PURPOSE_LANE_K0),
                                                     0,
                                                     std::uint32_t(row),
                                                     std::uint32_t(lane_in_row),
                                                     std::uint32_t(pass));
  return std::uint64_t(h & ((std::uint32_t(1) << PAINTERLY_K0_BITS) - 1));
}

// SPEC §4's base(pixel) of the row chain: K0 + col * max_depth.
std::uint64_t test_row_base(const int row, const int col, const int pass)
{
  return test_chain_k0(row, 0, pass) + std::uint64_t(col) * std::uint64_t(CYCLES_TEST_MAX_DEPTH);
}

// SPEC §4 evaluated literally: the direction d = N + F s for the draw index base + depth + 1, with
// the two shifts of SPEC §4 and the frame F = p.spiral_frame (row-major, SPEC §1).
double3 expected_cycles_direction(const KernelPainterlyIntegrator &p,
                                  const double3 N,
                                  const std::uint64_t base,
                                  const int pass,
                                  const int depth)
{
  const std::uint64_t k_f = base + std::uint64_t(depth) + 1;
  const double x = painterly_vdc(k_f);
  const double a0 = smallpaint_oracle::rng_unit(p.seed,
                                                std::uint32_t(PURPOSE_BOUNCE_SHIFT),
                                                std::uint32_t(depth),
                                                0,
                                                0,
                                                std::uint32_t(pass));
  const double a1 = smallpaint_oracle::rng_unit(p.seed,
                                                std::uint32_t(PURPOSE_BOUNCE_SHIFT),
                                                std::uint32_t(depth),
                                                1,
                                                0,
                                                std::uint32_t(pass));
  const double u1 = (x + a0) - std::floor(x + a0);
  const double u2 = (x + a1) - std::floor(x + a1);
  const double z = 2.0 * u1 - 1.0;
  const double r = std::sqrt(std::max(0.0, 1.0 - z * z));
  const double phi = 2 * SMALLPAINT_PI * u2;
  const double3 s = make_double3(std::cos(phi) * r, std::sin(phi) * r, z);
  const double m[9] = {p.spiral_frame[0],
                       p.spiral_frame[1],
                       p.spiral_frame[2],
                       p.spiral_frame[3],
                       p.spiral_frame[4],
                       p.spiral_frame[5],
                       p.spiral_frame[6],
                       p.spiral_frame[7],
                       p.spiral_frame[8]};
  const double3 fs = make_double3(m[0] * s.x + m[1] * s.y + m[2] * s.z,
                                  m[3] * s.x + m[4] * s.y + m[5] * s.z,
                                  m[6] * s.x + m[7] * s.y + m[8] * s.z);
  return N + fs;
}

// The identity frame and the permuted frame of the smallpaint test, row-major.
void set_cycles_frame(KernelPainterlyIntegrator &p, const bool permuted)
{
  if (permuted) {
    std::copy(PERMUTED_SPIRAL_FRAME, PERMUTED_SPIRAL_FRAME + 9, p.spiral_frame);
  }
  else {
    set_identity_frame(p);
  }
}

}  // namespace

namespace {

// The fixed table of smallpaint's diffuse bounce (SPEC §4, bounce = smallpaint). The expected
// values are the output of main's bounce.h (aea2804), whose smallpaint block is the one kept here,
// run on these inputs; the bit patterns are the IEEE double values of the cost and of each
// component of d. Each row: N, K0 before the draw (the draw is K0 + 1), row, col, pass, depth,
// u2_mode, seed, alpha, the spiral frame (0 identity, 1 PERMUTED_SPIRAL_FRAME), then the expected
// cost and d.
struct FixedDiffuseCase {
  double N[3];
  std::uint64_t K0;
  int row, col, pass, depth;
  int u2_mode;
  std::uint32_t seed;
  double alpha;
  int frame;
  std::uint64_t cost_bits;
  std::uint64_t d_bits[3];
};

constexpr FixedDiffuseCase SMALLPAINT_FIXED_TABLE[] = {
    {{0.0, 0.0, 1.0},
     0,
     0,
     0,
     0,
     0,
     U2_SAME,
     0,
     0.0,
     0,
     0x3ff8000000000000ull,
     {0xbfebb67ae8584caaull, 0xbda3701f4cc37154ull, 0x3ff8000000000000ull}},
    {{0.6, 0.0, 0.8},
     1234,
     5,
     7,
     3,
     2,
     U2_SAME,
     0,
     0.5,
     0,
     0x3ff452ea971d2391ull,
     {0x3fe1eb9396a1fce7ull, 0xbfdb7d425b9c518cull, 0x3ff2af4de467ad9full}},
    {{0.0, 1.0, 0.0},
     (std::uint64_t(1) << PAINTERLY_K0_BITS) - 3,
     17,
     3,
     9,
     4,
     U2_INDEPENDENT,
     7,
     0.0,
     0,
     0x3ffa52b6ea191638ull,
     {0x3fe27c6e5c58ad28ull, 0x3ffa52b6ea191638ull, 0x3fdfffff00000000ull}},
    {{1.0, 0.0, 0.0},
     99999,
     2,
     40,
     1,
     1,
     U2_SAME,
     0,
     0.0,
     1,
     0x3fef53d000000000ull,
     {0x3fef53d000000000ull, 0x3fefb6de9594e4c6ull, 0xbfc0da0593636b54ull}},
    {{-1.0, 0.0, 0.0},
     (std::uint64_t(1) << PAINTERLY_K0_BITS) - 1,
     0,
     0,
     0,
     0,
     U2_SAME,
     0,
     0.0,
     0,
     0x3d543e0000000000ull,
     {0xbd543e0000000000ull, 0x3ea921fb54448419ull, 0x3e80000000000000ull}},
    {{0.3, -0.4, 0.5},
     7,
     9,
     9,
     2,
     19,
     U2_INDEPENDENT,
     3,
     0.0,
     1,
     0xbfaf257bc9e8bd0cull,
     {0x3fce666666666666ull, 0x3fe154c62dcec180ull, 0x3fc5a57ed6970272ull}},
};

// The bit pattern of a double (IEEE 754 binary64), for the exact comparison of the table.
std::uint64_t bits_of(const double x)
{
  std::uint64_t u = 0;
  std::memcpy(&u, &x, sizeof u);
  return u;
}

}  // namespace

TEST_CASE("smallpaint diffuse bounce is bit-identical to main's output on a fixed table (SPEC §4)")
{
  int index = 0;
  for (const FixedDiffuseCase &c : SMALLPAINT_FIXED_TABLE) {
    CAPTURE(index);
    KernelPainterlyIntegrator p{};
    p.u2_mode = c.u2_mode;
    p.seed = c.seed;
    p.alpha = c.alpha;
    if (c.frame == 0) {
      set_identity_frame(p);
    }
    else {
      std::copy(PERMUTED_SPIRAL_FRAME, PERMUTED_SPIRAL_FRAME + 9, p.spiral_frame);
    }
    PainterlyRay ray{make_double3(0.5, -0.25, 2.0), make_double3(0.1, 0.2, -0.3)};
    std::uint64_t K = c.K0;
    const double3 N = make_double3(c.N[0], c.N[1], c.N[2]);
    const double cost = painterly_diffuse_bounce(p, N, &K, c.row, c.col, c.pass, c.depth, &ray);

    CHECK_EQ(K, c.K0 + 1);
    CHECK_EQ(bits_of(cost), c.cost_bits);
    CHECK_EQ(bits_of(ray.d.x), c.d_bits[0]);
    CHECK_EQ(bits_of(ray.d.y), c.d_bits[1]);
    CHECK_EQ(bits_of(ray.d.z), c.d_bits[2]);
    index++;
  }
}

TEST_CASE("bounce knob: smallpaint is the zero value, so every existing test runs it")
{
  KernelPainterlyIntegrator p{};
  CHECK_EQ(p.bounce, int(BOUNCE_SMALLPAINT));
  CHECK_EQ(int(BOUNCE_SMALLPAINT), 0);
  CHECK_EQ(int(BOUNCE_CYCLES), 1);
}

TEST_CASE("cycles bounce is SPEC §4's formula for every draw, exactly, with cost 1")
{
  for (const bool permuted : {false, true}) {
    CAPTURE(permuted);
    std::mt19937_64 rng(BOUNCE_TEST_SEED);
    KernelPainterlyIntegrator p{};
    p.bounce = BOUNCE_CYCLES;
    p.chain = CHAIN_ROW;
    p.seed = CYCLES_TEST_SEED;
    p.max_depth = CYCLES_TEST_MAX_DEPTH;
    set_cycles_frame(p, permuted);

    int mismatches = 0;
    for (int draw = 0; draw < CYCLES_TEST_CASES; draw++) {
      const BounceCase c = draw_case(rng);
      const double3 N = to_double3(c.normal);
      PainterlyRay ray = make_ray(c.origin, c.incoming);
      std::uint64_t K = c.K0;
      const std::uint64_t base = test_row_base(c.row, c.col, c.pass);
      const double cost = painterly_cycles_bounce(p, N, &K, base, c.pass, c.depth, &ray);

      const double3 d_expected = expected_cycles_direction(p, N, base, c.pass, c.depth);
      const bool same = K == c.K0 + 1 && cost == 1.0 && ray.d.x == d_expected.x &&
                        ray.d.y == d_expected.y && ray.d.z == d_expected.z &&
                        same_vec(ray.o, to_double3(c.origin));
      mismatches += !same;
    }
    CHECK_EQ(mismatches, 0);
  }
}

TEST_CASE("cycles base(pixel) is SPEC §4's formula for the row, lane and image chains")
{
  std::mt19937_64 rng(BOUNCE_TEST_SEED);
  std::uniform_int_distribution<int> pass_dist(0, CYCLES_TEST_PASSES - 1);
  std::uniform_int_distribution<int> row_dist(0, CYCLES_TEST_ROWS - 1);
  std::uniform_int_distribution<int> col_dist(0, CYCLES_TEST_WIDTH - 1);

  KernelPainterlyIntegrator p{};
  p.seed = CYCLES_TEST_SEED;
  p.max_depth = CYCLES_TEST_MAX_DEPTH;
  p.lane_length = CYCLES_TEST_LANE_LENGTH;

  int mismatches = 0;
  for (int draw = 0; draw < CYCLES_TEST_CASES; draw++) {
    const int pass = pass_dist(rng);
    const int row = row_dist(rng);
    const int col = col_dist(rng);

    // Row chain: K0 + col * max_depth.
    p.chain = CHAIN_ROW;
    const std::uint64_t row_expected = test_row_base(row, col, pass);
    mismatches += painterly_bounce_base(
                      p, CYCLES_TEST_WIDTH, CYCLES_TEST_HEIGHT, row, col, pass) != row_expected;

    // Lane chain: K0 of the lane + (col - j0) * max_depth, with j0 = lane_length * lane index.
    p.chain = CHAIN_LANE;
    const int lane_in_row = col / CYCLES_TEST_LANE_LENGTH;
    const int j0 = CYCLES_TEST_LANE_LENGTH * lane_in_row;
    const std::uint64_t lane_expected = test_chain_k0(row, lane_in_row, pass) +
                                        std::uint64_t(col - j0) *
                                            std::uint64_t(CYCLES_TEST_MAX_DEPTH);
    mismatches += painterly_bounce_base(
                      p, CYCLES_TEST_WIDTH, CYCLES_TEST_HEIGHT, row, col, pass) != lane_expected;

    // Image chain: ((pass * H + row) * W + col) * max_depth, with K0 = 0 (SPEC §3, §4).
    p.chain = CHAIN_IMAGE;
    const std::uint64_t image_expected =
        ((std::uint64_t(pass) * CYCLES_TEST_HEIGHT + std::uint64_t(row)) * CYCLES_TEST_WIDTH +
         std::uint64_t(col)) *
        std::uint64_t(CYCLES_TEST_MAX_DEPTH);
    mismatches += painterly_bounce_base(
                      p, CYCLES_TEST_WIDTH, CYCLES_TEST_HEIGHT, row, col, pass) != image_expected;
  }
  CHECK_EQ(mismatches, 0);
}

TEST_CASE(
    "cycles draw index ignores K: any *K gives the same direction and cost, and K advances by one")
{
  std::mt19937_64 rng(BOUNCE_TEST_SEED);
  KernelPainterlyIntegrator p{};
  p.bounce = BOUNCE_CYCLES;
  p.chain = CHAIN_ROW;
  p.seed = CYCLES_TEST_SEED;
  p.max_depth = CYCLES_TEST_MAX_DEPTH;
  set_identity_frame(p);

  int mismatches = 0;
  for (int draw = 0; draw < CYCLES_TEST_CASES; draw++) {
    const BounceCase c = draw_case(rng);
    const double3 N = to_double3(c.normal);
    const std::uint64_t base = test_row_base(c.row, c.col, c.pass);

    PainterlyRay reference_ray = make_ray(c.origin, c.incoming);
    std::uint64_t K_reference = c.K0;
    const double cost_reference = painterly_cycles_bounce(
        p, N, &K_reference, base, c.pass, c.depth, &reference_ray);

    for (const std::uint64_t offset : CYCLES_K_OFFSETS) {
      PainterlyRay ray = make_ray(c.origin, c.incoming);
      std::uint64_t K = c.K0 + offset;
      const double cost = painterly_cycles_bounce(p, N, &K, base, c.pass, c.depth, &ray);
      const bool same = K == c.K0 + offset + 1 && cost == cost_reference &&
                        same_vec(ray.d, reference_ray.d) && same_vec(ray.o, reference_ray.o);
      mismatches += !same;
    }
  }
  CHECK_EQ(mismatches, 0);
}

TEST_CASE("cycles zero-length d: the direction is N and the cost is +0.0 (SPEC §4)")
{
  KernelPainterlyIntegrator p{};
  p.bounce = BOUNCE_CYCLES;
  p.seed = CYCLES_TEST_SEED;
  p.max_depth = CYCLES_TEST_MAX_DEPTH;
  set_identity_frame(p);

  // With F = I, d = N + s is exactly 0 when N = -s, because x + (-x) = +0 in IEEE arithmetic. The
  // s of the draw is computed from SPEC §4 in the test, with the kernel's own operations, so it is
  // the same bits as the kernel's s.
  const std::uint64_t base = test_row_base(3, 4, 2);
  const std::uint64_t K0 = 0;
  const double3 s_zero_check = expected_cycles_direction(
      p, make_double3(0.0, 0.0, 0.0), base, 2, 0);
  const double3 N = make_double3(-s_zero_check.x, -s_zero_check.y, -s_zero_check.z);
  std::uint64_t K = K0;
  PainterlyRay ray{make_double3(0.5, 0.25, -1.0), make_double3(1.0, 0.0, 0.0)};
  const double cost = painterly_cycles_bounce(p, N, &K, base, 2, 0, &ray);

  CHECK_EQ(K, K0 + 1);
  CHECK(same_bits(cost, 0.0));
  CHECK(same_vec(ray.d, N));
}

CCL_NAMESPACE_END
