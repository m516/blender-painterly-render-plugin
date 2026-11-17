# V1X-EXACT network

Planned 2026-11-17 by Sonnet. Proposal: `docs/proposals/exact-reference-in-blender.md`. Opus first applies the SPEC text of
proposal §3 (steward: SPEC §5, §6, §7, §8, §9); no CONTRACT file changes.

| id | title | prerequisites |
|---|---|---|
| steward-exact | Opus applies the SPEC §5/§6/§7/§8/§9 text of the proposal | none |
| EXACT-01 | decimal reading helper | none |
| EXACT-07 | material probe (read-only; report) | none |
| EXACT-02 | analytic sphere objects | EXACT-01, steward-exact |
| EXACT-04 | lamp ghost decimal + Ghost panel | EXACT-01, steward-exact |
| EXACT-05 | smallpaint camera option | steward-exact |
| EXACT-06 | preset for object scenes | steward-exact |
| EXACT-03 | analytic plane objects | EXACT-02 (same files), steward-exact |
| EXACT-08 | builder, checker, exact and ensemble tests | EXACT-02, 03, 04, 05, 06, 07 |
| EXACT-09 | artist guide | EXACT-02, 03, 04, 05, 06 |
| EXACT-10 | demo scenes as a bundled asset library (Micah, 2026-11-17) | EXACT-08 |

Ready now: EXACT-01, EXACT-07. After the steward commit: 05, 06. After 01: 02, 04. After 02: 03. Then 08, 09.
Order hint: 02 and 03 and 04 all touch `properties.py`/`ui.py`; the later rebases over the earlier. If EXACT-07 reports a
non-identical node form, stop EXACT-08 and ask Opus for a sync ruling.
