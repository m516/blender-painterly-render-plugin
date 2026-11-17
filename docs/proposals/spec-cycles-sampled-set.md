# Proposed SPEC amendment: the cycles-sampled set keeps rough translucent (for Opus)

Drafted 2026-11-17 by Haiku 5.5 (task roughtranslucent, step 3), base `5e56fe6`. Status: **proposed**. `docs/spec.md` is not
edited here. The code needs no change: it already matches the text proposed below.

## Problem

`docs/spec.md` §4 "Cycles-sampled lobes" (about lines 181-184, steward commit `78d056b`) says the cycles-sampled set is
every BSDF closure the vendored SVM can write except plain Lambert, and that rough translucent, Burley and the diffuse
ramp were dropped on 2026-11-17 because "the vendored SVM never writes those closures". That is true for Burley and the
diffuse ramp, but false for rough translucent. The SVM does write it:

- `third_party/cycles/kernel/closure/bsdf_oren_nayar.h:211` sets `bsdf->type = CLOSURE_BSDF_ROUGH_TRANSLUCENT_ID` in the
  transmission branch of `bsdf_thin_subsurface_setup` (defined at `:169`). This function is not under `__OSL__`.
- `third_party/cycles/kernel/svm/closure.h:475-484` calls it from the Principled BSDF's subsurface component, under
  `#ifdef __SUBSURFACE__` and `if (thin_wall)`.
- `third_party/cycles/kernel/features.h:134` defines `__SUBSURFACE__`. The undef at `:189-190` runs only when
  `__KERNEL_FEATURES__` is defined. `src/cycles/CMakeLists.txt:10` says painterly leaves `__KERNEL_FEATURES__` undefined,
  so `__SUBSURFACE__` stays defined.
- `third_party/cycles/kernel/closure/bsdf.h:197` guards the sample and eval with `#if defined(__SVM__) || defined(__OSL__)`,
  not with `__OSL__` alone, so the closure is reachable in the SVM build.

So a Principled BSDF with Thin Wall on, Subsurface Weight above zero and Diffuse Roughness set writes rough translucent.
Dropping it would turn a reachable closure into a non-Cycles-sampled one.

## Proposed text

Replace the cycles-sampled set sentence in §4 with:

> The cycles-sampled set is every BSDF closure the vendored SVM can write except plain Lambert and except glass and
> refraction, which keep their own card. The set is: the microfacet family (GGX, Beckmann, multiscatter GGX, reflection),
> Ashikhmin-Shirley, rough translucent (written by the Principled BSDF's thin-walled subsurface, Thin Wall on), and the
> shaped closures of the next paragraph. Burley and the diffuse ramp are not in the set: their samplers sit inside the
> `__OSL__` block of `kernel/closure/bsdf.h` and the vendored SVM never writes them.

## Second mismatch: glass and refraction

The current §4 sentence lists glass and refraction in the cycles-sampled microfacet family. The code excludes them:
`src/painterly/kernel/closure/cycles_sampled.h:34` says "Glass and refraction keep their own card", and
`src/test/test_cycles_sampled.cpp:201` checks that `CLOSURE_BSDF_MICROFACET_GGX_GLASS_ID` is not in the set. The proposed
text above follows the code. Opus should decide whether the SPEC should instead name the glass card as the owner of
these closures, or whether the exclusion should move into the set.

## No code change

The code currently matches the proposed text:

- `src/painterly/kernel/closure/cycles_sampled.h` (`painterly_cycles_sampled`, `painterly_sample_cycles_closure` and
  `painterly_closure_pdf`) keeps `CLOSURE_BSDF_ROUGH_TRANSLUCENT_ID` and has no Burley or diffuse-ramp case.
- `src/test/test_cycles_sampled.cpp` pins glass as out of the set (`:201`). It has no rough-translucent check.
- The false comments were corrected in the branch (`df26df7`, no behaviour change).

Opus should apply the SPEC text above or reject it. This file is the only change in this step.
