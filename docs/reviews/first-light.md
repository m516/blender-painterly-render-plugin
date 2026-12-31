# First light of the native core (2026-10-10)

The first images of the native C++ core, compared bit for bit with `smallpaint_oracle` before the committed parity test
existed. It is a historical record. The standing check is now T3.16's `tests/core/test_oracle_parity.py`.

**Setup.** A scratch driver, never committed, rendered the SPEC §9 reference scene through `PainterlyPathTrace` from an
export of commit `c69ee2e` (M3 T3.5-T3.12 landed). Its knobs used the oracle's own default values. Bit parity follows
SPEC §2: the reference is the oracle with `--halton exact`. A cached render made with the default incremental Halton is
a valid reference only while every chain's K stays below 2^23. That holds for row and lane chains, not for image chains.

**Results.**
- **Parity.** 18 of 18 configurations were bit-identical in `sum`, `k_consumed` and `object_id` (0 differing values).
  - They covered the image, row and lane:1/16/128 chains, ghost all/lights/none, α 0.25/0.5/1, u2 same/independent,
    emitter continuation on and off, 200, 400 and 800 px, and up to 512 passes.
  - The u2 base3 configuration was skipped: the core has no base-3 sequence.
  - A matrix of 22 option combinations at 32 px was also bit-identical.
- **Control.** For image chains, the oracle with `--halton exact` differs from the cached incremental render in exactly
  the same values as the native core does (95.7-99.7% of pixels' `k_consumed`). The whole cache mismatch is therefore
  the Halton mode.
- **Determinism.** A 200 px, 64-pass row-chain render gave one sha256 per array on 1, 2 and 4 threads (batch 64) and
  on 4 threads with batches of 8 and 1, equal to the cached oracle render's.
- **Speed.** Native/oracle median wall time on 1 thread, three interleaved runs each at 400 px and 64 passes: 0.841
  (image chain) and 0.838 (row chain), with about ±10% run-to-run spread, because the 4 cores were shared with other
  work. The row chain ran 1.71× faster on 4 threads than on 1.
- **NaN.** α > 0 gave NaN pixels (3, 7 and 5 at α 0.25, 0.5 and 1) in the core and in the exact-mode oracle alike.
  - Cause: `vdc(K) = 0` at K ≡ 0 mod 2^23, so `d = N + F·s = 0` on a surface with N = −F·(1,0,0), and the α rescale is
    0·∞. Two independent instrumented probes confirmed it.
  - Fixed in SPEC §4 (zero-length d stays 0; decision D33) and implemented by card T3.19.

Comparison sheets (oracle, native core, difference mask) were shown to the owner in the planning conversation and
were not committed.
