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

### 19. Ctrl-C can kill a same-terminal reader before it has finished exiting

`launch_reader` in `src/starling/launch.py` runs the reader with `subprocess.run` off Windows.
Ctrl-C reaches both processes; the standard library gives the child about 0.25 s to exit, then
kills it. A reader still unwinding (spinner thread, client shutdown) is cut off. Found by reading
the code on 2026-12-10, not reproduced; Windows is unaffected. Likely fix: use `Popen` and keep
waiting after the `KeyboardInterrupt`.

### 5. `normalize_version` is byte-identical to MeadowLark's

`src/starling/update_check.py:55` and MeadowLark `src/version_utils.py:51` are the same
function. Recorded in `genekit/ledger/CANDIDATES.md` under `release-update-check` (2 sightings,
one short of ripe). Nothing to do here until a third repo appears, except not to let the two
copies diverge.

### 6. Release tooling forked from MeadowLark and drifting

`scripts/release.ps1` (136 lines vs MeadowLark's 78), `scripts/make_icon.py`,
`scripts/make_social_preview.py` and `.github/workflows/release.yml` (80 vs 55 lines) began as
copies of MeadowLark's and have diverged in both directions. Each release-process fix now lands
in one repo. The 2026-11 public-repo hardening converged the two `release.yml` files on one shape;
`release.ps1`, `make_icon.py` and `make_social_preview.py` still differ. Which copy is newer is
recorded in `docs/RELEASING.md` (Starling's, 2026-09-24), so the next fix starts from it.

### 20. `FUTURE-IDEAS.md` item 5 points at a file git ignores

It sends the reader to `plans/macos-linux-capture-support.md` § Verification for the
real-desktop checklist, but `.gitignore` excludes `/plans`, so no clone has it. Fix: copy the
five checks into item 5 and drop the reference.

### 21. `CLAUDE.md` cites a seam that no longer exists

`.claude/CLAUDE.md`, "Injectable seams", gives `CaptureWindow(clipboard_read=pyperclip.paste,
on_close=…)` as an example. `on_close` was removed on 2026-12-10; the launch seam is now
`run_capture(launch=launch_reader, notify=show_message)`.

## Closed

Closed items live in [`archive/BACKLOG-2026.md`](archive/BACKLOG-2026.md) (one file per year of closing,
newest first). On closing an item, move its section there and leave nothing here.
