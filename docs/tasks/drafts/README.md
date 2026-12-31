# Draft cards

Cards that are written but not yet moved into their milestone folder `docs/tasks/M<n>/`. A BACKLOG item may still
name a draft here as its `Card:`, and several of these drafts have already been implemented. A card's status is its
BACKLOG item and `git log`, not this folder.

| Folder | Cards |
|---|---|
| `M3-fixups/` | T3.19-T3.28: fixes from the M3 run-3a review panel (`docs/reviews/M3-run3a-panel-confirmed.json`), the TQ.1 audit and decisions D33-D38. T3.29 was withdrawn (D39). |
| `M6a/` | T6.1-T6.8: Cycles' SVM vendored as a standalone library. |
| `M6b/` | Node materials inside the painterly kernel: B1-B11, the node batches N1, N5, N6, N10-N12, plus `BRIEF.md` (drafting rules) and `FACTS.md` (fact sheet). |
| `M7-M9/` | T7.1-T7.5 (artist UX, presets) and T9.1-T9.3 (research). T8.1 and T8.2 are approved and live in `docs/tasks/M8/`. |

## How a draft becomes a card

1. Review: findings go to `docs/reviews/<group>-*.json`. A panel item checks each finding.
2. Revision: a BACKLOG item applies the checked findings to the draft.
3. Cross-check of the whole group, then approval by a Claude steward. Approval moves the card to `docs/tasks/M<n>/`
   and formats its Python code blocks. This folder is excluded from ruff (`pyproject.toml`); `docs/tasks/M<n>/` is not.

Rules for every draft:
- A card that runs an experiment takes the next free experiment number at run time. It never hard-codes one.
- Decisions it relies on are cited by number from `docs/decisions.md`.

## M7-M9

The M7-M9 revision and cross-check items cite this section.
- Reviews: `docs/reviews/M7-M9-reviews.json` (T7.1, T7.2) and `docs/reviews/M7-M9-review-2.json` (all ten cards).
  Panel checks: `docs/reviews/M7-M9-panel-*.json`. Opus's rulings on those panels, which the REVISE-M7/M8/M9 items
  apply: `docs/reviews/M7-M9-rulings.md`.
- The experiments inside these cards (T7.3, T7.4, T9.2, T9.3) take the next free number at run time.
- D39 (macOS is low priority) applies: keep the existing macOS wheel and add nothing macOS-specific.
