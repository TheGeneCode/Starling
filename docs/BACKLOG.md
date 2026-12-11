# Backlog — known defects

Things that are **wrong**, not things that are missing. New capability lives in
`docs/FUTURE-IDEAS.md`.

Ordered by severity, and severity here means *what it costs a read-aloud run or a release*, not
what it costs to fix. Every entry names the mechanism and the file, so the fix does not start
with a re-diagnosis.

## Issue numbering

**Next issue number: 23.**

Issue numbers are permanent IDs. Do not reuse a number when an issue is closed or removed.

## Open

### 22. The update check runs from a source checkout, despite the README

The README (§ Updates) says the check is skipped in a source checkout. `_maybe_notify_update`
(`src/starling/update_check.py`) skips only when `APP_VERSION == "dev"`, which needs
`PackageNotFoundError` in `starling/__init__.py`. `uv sync` installs the checkout editable with
real metadata, so `__version__` is the release number (checked 2026-12-10: `0.3.0`) and every
`uv run starling` in the checkout hits GitHub weekly. Fix: skip when running from a checkout,
reusing `config.checkout_env_file`'s `src`-layout test, or reword the README.

### 5. `normalize_version` duplicates MeadowLark's

`src/starling/update_check.py:55` and MeadowLark `src/version_utils.py:51` have the same logic;
only the docstrings differ (checked 2026-12-10). Recorded in `genekit/ledger/CANDIDATES.md` under
`release-update-check` (2 sightings, one short of ripe). Nothing to do here until a third repo
appears, except not to let the two copies diverge.

## Closed

Closed items live in [`archive/BACKLOG-2026.md`](archive/BACKLOG-2026.md) (one file per year of closing,
newest first). On closing an item, move its section there and leave nothing here.
