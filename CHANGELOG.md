# Changelog

All notable changes to Starling are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Python 3.15 support. CI now tests 3.12 and 3.15.

### Changed

- Updated `genekit` to 0.6.0, and `grpcio` to 1.86.1, the latter because the previously locked
  version has no Python 3.15 wheel.

### Fixed

- `starling capture` watches the clipboard from the moment it starts. Its queue summary
  loaded the Google Text-to-Speech libraries, so for the first 1–2 seconds the terminal did
  not see copies and the capture window froze.
- The weekly update check is skipped in a source checkout, as the README says. A checkout set
  up with `uv sync` reports a release version, so the check ran there too.

## [0.4.0] - 2026-12-14

### Added

- On macOS and Linux, `capture` started without a terminal opens one for the reader, or shows
  a dialog when none can be opened.
- CI runs on macOS, and runs the capture-window tests on Linux under a virtual display.
- The capture window has the Starling icon on macOS and Linux, not only on Windows.

### Changed

- `starling capture` now runs in the terminal it was started from. It shows the queue,
  character counts and usage, rings the bell and updates the console title on each copy, and
  reads in the same terminal when you press Enter. The capture window is still available with
  `--window`, and opens automatically when there is no terminal.
- The README is reorganized so setup leads straight to a Quick Start, with costs and the
  free-tier safeguards after the usage sections and repeated explanations removed. Pricing
  re-checked against Google's pricing page on 10 December 2026; no figures changed.
- New README section **macOS and Linux**: what has and has not been tested there, the
  Homebrew tkinter fix, verifying a download with `shasum`, and how `capture` finds a
  terminal for the reader.
- The capture window now shows whether a copy registered and what it is waiting for, every
  article queued in the input directory with its character count, and this month's usage
  before and after reading the queue. A Discard button drops a stray first copy.

### Fixed

- A capture save that fails (for example, the input directory was removed) is reported in
  the window instead of silently stopping clipboard watching. A title with no filename-safe
  characters is saved as `untitled.txt` instead of `.txt`.

- Settings now live in one place, `~/.config/starling/.env` (`$XDG_CONFIG_HOME/starling/.env`
  if set), whatever directory you run Starling from. The README said a `.env` was read from
  the current directory, but an installed Starling only ever found one in your home
  directory. A home-directory `.env` that sets `STARLING_` variables is still read, with a
  note asking you to move it, until the new file exists.
- On macOS and Linux the reader now runs in the terminal `capture` was started from, and
  `capture` waits for it, so the `--confirm` and overwrite prompts work. Ctrl-C lets the reader
  finish exiting; a second Ctrl-C stops it at once.
- A missing Linux clipboard tool gives an install hint instead of a traceback.

## [0.3.0] - 2026-12-08

### Added

- Credit for the icon artist, Sidney Goulet ([danedear.com](https://danedear.com)), in the README, a new `NOTICE` file shipped in the wheel, and `starling --version`. The artwork is © her, used with permission, and is not covered by the GPL.
- A personal pronunciation guide: list words the voice mispronounces in `pronunciations.toml` (e.g. `SCOTUS = "Scotus"`) and `starling read` rewrites them before synthesis. Set `STARLING_PRONUNCIATIONS` to keep the file elsewhere.
- `starling read` ends with a list of every file that failed and why, and
  `read --pause-on-error` waits for Enter before closing when anything failed. The reader
  window opened by `starling capture` uses it, so failures are no longer lost when that window
  closes.
- Every release ships a `SHA256SUMS` file and a build-provenance attestation, so a downloaded
  wheel can be verified with `sha256sum -c` or `gh attestation verify`. Release notes are now
  this changelog's entry for the version.
- Bug reports and feature requests now use issue forms; the bug form asks you to remove your
  key path, home directory and article text before submitting.

### Changed

- `errors.log` no longer grows without limit: at 1 MB it rolls over to `errors.log.1`
  (one backup kept), so old tracebacks age out and the log stays under about 2 MB.
- The README now says exactly what the update check reveals: no identifiers, only what any web
  request carries (your IP address and a generic user agent).
- `starling read` exits with status 1 when any file failed (it exited 0).
- Installing Starling never picks up a `google-cloud-texttospeech` 3.x release automatically;
  the dependency is capped below 3 until Starling is tested against it.

### Fixed

- Audio no longer clicks at the start and where long articles were joined. Each synthesized
  piece arrived with its own WAV header, which was kept and played as a short burst of noise.
- Long articles are no longer split for synthesis in the middle of a quotation. A piece of
  text ending inside an open quote made the voice read a quoted phrase as "quote quote
  quote..." instead of its words.
- Captured articles are saved with normal line endings. On Windows each line ended in an
  extra carriage return, so editors showed twice the real number of lines.
- Missing or invalid Google credentials found while creating the Text-to-Speech client now
  print an error instead of a traceback.
- Dollar amounts with a scale word are read with the largest word that fits: "$3 trillion"
  is now "3 trillion dollars", not "3000 billion dollars". Quadrillion through decillion are
  recognized too; larger amounts stay in decillions ("1000 decillion dollars").
- "$999,999 million" now reads "1 trillion dollars" instead of rounding to "1000 billion",
  "$0.5 million" no longer leaves a double space, and very large amounts no longer read "inf".
- A temporary Google error (503 or a deadline) on one piece of an article is retried for up
  to a minute instead of failing the whole article. Characters already synthesized for an
  article that still fails are now counted in the monthly usage total.
- A Google API failure is reported on the console with its message, not as "Unexpected
  error ... check the log".
- The end-of-run failure summary names the directory the failed files stay in.

## [0.2.1] - 2026-09-24

### Changed

- `starling capture` opens its window much faster: it no longer imports the Google
  Text-to-Speech stack at startup, and the weekly update check now runs a second after the
  window appears instead of before it.

## [0.2.0] - 2026-09-03

### Added

- README section **Staying on the Free Tier** - what each Google Cloud protection actually
  buys you, with console steps for a budget alert, a Text-to-Speech quota cap, and disabling
  the API between batches, plus what to do if a charge appears.
- `starling read --confirm`: prints the `--dry-run` cost report, then asks before synthesizing.
- `STARLING_CAPTURE_CONFIRM`: when set, `starling capture` launches the reader with `--confirm`
  instead of synthesizing immediately. Off by default; existing behavior is unchanged.

### Changed

- Number-to-words conversion (`1,234` -> `one thousand two hundred and thirty-four`,
  `$1,300 million` -> `1.3 billion dollars`) now happens in `read` instead of `capture`,
  so a `.txt` file placed in the input directory by hand gets the same conversion as one
  `capture` saved.
- Updated `starling.png` and `starling.ico` icon files with new visuals.
- Renamed capture window title from "Clipboard Capture" to "Starling Capture".

### Removed

- `scripts/make_placeholder_png.py` - icon generation script replaced with manually crafted assets.

## [0.1.0] - 2026-09-02

First public release. Starling began as a private collection of scripts and became an
installable command-line tool.

### Added

- `starling` command-line interface with `read`, `capture`, `voices`, and `usage`
  subcommands; `read` is the default when no subcommand is given.
- `starling read --dry-run` reports what would be synthesized and how many characters it
  would bill, without calling the Google API. `--yes` skips the overwrite prompt so the
  tool is scriptable.
- `starling voices` queries Google's live voice catalog for a language code, so the list
  never goes stale, and configured voice names are validated before any synthesis is
  billed.
- Configuration through `STARLING_`-prefixed environment variables with cross-platform,
  user-relative defaults. Every variable is documented in `.env.example`.
- Weekly, non-blocking update check against the GitHub releases API, opt-out via
  `STARLING_UPDATE_CHECK=0`. Network failures are silent no-ops.
- Clipboard-capture window (`starling capture`) with a Windows title-bar and taskbar
  icon.
- Continuous integration on Windows and Linux across Python 3.12 and 3.14, and a tagged
  release workflow that publishes the wheel and sdist to GitHub Releases.
- `CONTRIBUTING.md`, `SECURITY.md` (with a runbook for a leaked service-account key),
  `CODE_OF_CONDUCT.md`, `GLOSSARY.md`, and a generated terminal-capture header image
  with the scripts to regenerate it.

### Changed

- Every hardcoded absolute path belonging to the original author was replaced with
  configuration; the tool now runs on a machine that has never seen the author's home
  directory.
- `genekit` is declared as a PEP 508 direct reference so the published wheel is
  installable outside a source checkout.
- README rewritten for a general audience: corrected install instructions (the bare
  PyPI name `starling` is an unrelated project; Starling installs from its git
  repository), verified Google Cloud pricing and free-tier figures against Google's
  pricing page, and removed the author-specific paths.
- Coding standards consolidated into `.claude/CLAUDE.md`; `AGENTS.md`,
  `.trae/rules/instructions.md` and the new `.github/instructions/instructions.md` now
  point at it.

### Removed

- The `kittentts` and `pandas` dependencies, neither of which was used by shipping code.

## [0.0.2] - 2026-09-02

- testing release script

## [0.0.1] - 2026-09-02

- test release

[Unreleased]: https://github.com/TheGeneCode/Starling/compare/v0.4.0...HEAD
[0.4.0]: https://github.com/TheGeneCode/Starling/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/TheGeneCode/Starling/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/TheGeneCode/Starling/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/TheGeneCode/Starling/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/TheGeneCode/Starling/compare/v0.0.2...v0.1.0
[0.0.2]: https://github.com/TheGeneCode/Starling/compare/v0.0.1...v0.0.2
[0.0.1]: https://github.com/TheGeneCode/Starling/releases/tag/v0.0.1
