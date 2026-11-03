

### Opus rulings (2026-11-03, at approval)
- CONTRACT: the `_painterly.pyi` declarations of `## Interface` (`add_shader`, `add_node_material`, with their comments)
  arrive as a steward commit at the start of this card's branch, because `tests/core/test_api_contract.py` compares the
  pyi with the module and fails until this card binds them. They land together. Do not edit `_painterly.pyi`; the pyi
  entry of `## Modify` is that steward commit.
- 1: B6 also depends on B4 (its render test evaluates a node material through B4's `painterly_hit_material`).
- 2, 3 and 7: as the card takes them.
- 4: (a), keep Cycles' behaviour for a duplicate link.
- 5: B2's `clear()` empties `cycles_->shaders` (`B2-shader-manager.md`, Modify), so `clear` clears the shader list as
  the pyi promises. Add a test that `clear()` resets shader indices to 0.
- 6: as B2 ruling 1 and B4 ruling 8 settle it.
- 8: B6 lands before B8.
