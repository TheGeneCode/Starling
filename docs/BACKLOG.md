# Backlog — known defects

Things that are **wrong**, not things that are missing. New capability lives in
`docs/FUTURE-IDEAS.md`; engineering debt/leverage in `docs/ENGINEERING-IMPROVEMENTS.md`.

Ordered by severity, and severity here means *what it costs a read-aloud run or a release*, not
what it costs to fix. Every entry names the mechanism and the file, so the fix does not start
with a re-diagnosis.

## Issue numbering

**Next issue number: 22.**

Issue numbers are permanent IDs. Do not reuse a number when an issue is closed or removed.

Items 1-8 were filed 2026-09-18 by a cross-project tooling audit (tree at "fix: correct
formatting issues in CHANGELOG.md", 2026-09-03, plus uncommitted `.claude/` changes).

## Open

### 5. `normalize_version` duplicates MeadowLark's

`src/starling/update_check.py:55` and MeadowLark `src/version_utils.py:51` have the same logic;
only the docstrings differ (checked 2026-12-10). Recorded in `genekit/ledger/CANDIDATES.md` under
`release-update-check` (2 sightings, one short of ripe). Nothing to do here until a third repo
appears, except not to let the two copies diverge.

## Closed

Closed items live in [`archive/BACKLOG-2026.md`](archive/BACKLOG-2026.md) (one file per year of closing,
newest first). On closing an item, move its section there and leave nothing here.
