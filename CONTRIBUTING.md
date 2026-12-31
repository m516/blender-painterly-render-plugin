# Contributing

Painterly turns smallpaint's painterly look into a Blender render engine (`README.md`). This page says where things are
and how work flows. The rules every contributor follows are in `CLAUDE.md` ("Golden rules").

## Where things are

| You want | Read |
|---|---|
| What the renderer must do | `docs/spec.md` (normative; cite it as `SPEC §n`) |
| The plan, milestones and experiments programme | `docs/plan.md` |
| Source layout, naming and dependency direction | `docs/architecture.md` |
| Decisions already taken, owner and engineering (D1-D39) | `docs/decisions.md` |
| The work queue | `BACKLOG.md` |
| Task cards, their template, and drafts | `docs/tasks/`, `docs/tasks/README.md`, `docs/tasks/drafts/` |
| Review findings and verification records | `docs/reviews/`; code-quality audits in `docs/audits/` |
| Background research (the Cycles SVM study) | `docs/research/` |
| Experiments, their protocol and index | `experiments/README.md`, `docs/tasks/M1/_experiment_protocol.md` |
| Reproduction of experiments 001-006 on the host | `docs/handoff/repro/` (moving to `docs/repro/`, BACKLOG item DOCS-REPRO) |

## How work flows

1. A Claude session writes a task card (template in `docs/tasks/README.md`) and records any judgment call as the next
   `D<n>` in `docs/decisions.md`.
2. The card becomes a `BACKLOG.md` item: its `Card:`, `Depends on:`, `allowedPaths:` and a machine-checkable outcome.
3. ds-autopilot runs the item. A DeepSeek worker implements it by the procedure in `AGENTS.md`, an auditor checks it,
   and the queue writes the commit. Standing rulings live in the queue's `RULINGS.md` on the host (not committed).
4. A Claude session verifies the commit and lands it.
5. After a milestone, a review panel checks it. Its confirmed findings become fix-up cards.

## Standing practices

- About one item in twelve is a code-quality audit, written as `docs/audits/TQ.<n>.md`: trivial fixes in one commit,
  the rest proposed as cards.
- Keep `experiments/README.md` (the index) in step with every experiment. An experiment is pre-registered (Background,
  Hypothesis, Method) and committed before any render.
- Never run `make oracle`. The experiments' render cache is keyed by the sha256 of the oracle binary in
  `.cache/oracle-build`, so a rebuild orphans every cached render (`experiments/README.md`, "How to run").
- Two builds in one checkout need separate build directories: `make check BUILD_DIR=build/<name>`. The Makefile passes
  it on to the tests as `PAINTERLY_BUILD_DIR`.
- macOS is low priority (D39). Keep the existing macOS jobs green; report a macOS-only failure rather than block on it.
- CI: the slowest job is the MSVC `windows` job of `ci.yml` (about 35 min in October 2026). It builds with `ninja -k 0`,
  so one run lists every failing translation unit.
