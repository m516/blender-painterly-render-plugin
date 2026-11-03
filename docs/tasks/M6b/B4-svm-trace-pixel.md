

### Opus rulings (2026-11-03, at approval)
- No CONTRACT change; B2 owns the `cycles_shader` rename (3: as the card reads it).
- 1: the `painterly_hit_material` factoring, as the card takes.
- 2: B3's approved setup computes `P = ray.o + ray.d * isect.t` from the *incoming* ray (`B3-shader-data.md` step 5).
  Call `painterly_svm_shader_setup` with the ray as it was before the path advances `ray.o` to the hit. If `path.h`
  has already overwritten it at the call site, keep a copy of the incoming ray for the call. Do not change B3's setup.
- 4: as the card takes: the spot attenuation applies to whichever emission the hit has.
- 5 and 7: as the card states.
- 6: keep the lobe-kind cases as doctests; there is no slow split for `painterly_tests`. Report each case's wall time.
- 8: a node material's constant fields are the constant path's only. B2 sets `num_lobes` 0 and zero emission (B2
  ruling 1), and the path reads lobes and emission from the SVM whenever `cycles_shader >= 0`.
