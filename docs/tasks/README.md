# Task cards

Every implementation step is a card `docs/tasks/M<milestone>/T<m>.<n>-<slug>.md`. Cards not yet approved live in
`docs/tasks/drafts/`. Claude sessions write the cards and the contract headers they reference. DeepSeek implements
them through ds-autopilot, one `BACKLOG.md` item per card (`AGENTS.md`). A card is the implementer's whole mandate;
anything it does not list is out of scope (`CLAUDE.md` rule 1).

## Card template

```
# Tx.y — <title>
Milestone: Mx · Depends on: <ids> · Parallel-safe: yes|no
## Goal            one paragraph: what exists after this card that did not before
## Read first      files / SPEC sections / upstream URLs (pinned revisions)
## Create          exact paths
## Modify          exact paths (and what to change)
## Do not touch    anything notable beyond CLAUDE.md rule 1
## Interface       verbatim signatures / CLI / file formats that other cards rely on
## Steps           ordered, concrete
## Acceptance      commands that must pass, with expected observable results
## Commit          `Tx.y: <title>`
```

## How a card is executed

1. A Claude session reviews the card and approves it. Approval moves it here from `docs/tasks/drafts/` and adds a
   `BACKLOG.md` item: `Card:`, `Depends on:`, `allowedPaths:` and a machine-checkable outcome.
2. ds-autopilot runs the item. A DeepSeek worker implements the card, an auditor checks it, and the queue writes the
   commit.
3. A Claude session verifies the commit and lands it. About one item in twelve is a code-quality audit
   (`docs/audits/TQ.<n>.md`).
4. Each milestone gets a review panel. Its findings go to `docs/reviews/`, and the confirmed ones become fix-up cards.
