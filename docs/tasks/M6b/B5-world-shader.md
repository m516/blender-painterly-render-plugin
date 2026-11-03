

### Opus rulings (2026-11-03, at approval)
- CONTRACT: `KernelPainterlyBackground` (`src/painterly/kernel/types.h`) gains `int cycles_shader` with the comment
  `## Interface` gives (-1: constant radiance). It arrives as a steward commit at the start of this card's branch and
  lands with the worker's commit. Do not edit `types.h`.
- 1-7: as the card takes each: cite `:387-428`; set `sd->shader` and `sd->flag`; leave `ray_P` zero; derive the manager's
  `background_shader` in `device_update`; add the suns' radiance to the world graph's as today; a BSDF world allocates
  nothing; `set_background_shader(-1)` unbinds.
