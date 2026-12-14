# Starling

[![Latest release](https://img.shields.io/github/v/release/TheGeneCode/Starling)](https://github.com/TheGeneCode/Starling/releases)
[![CI](https://github.com/TheGeneCode/Starling/actions/workflows/ci.yml/badge.svg)](https://github.com/TheGeneCode/Starling/actions/workflows/ci.yml)
[![License: GPL v3](https://img.shields.io/github/license/TheGeneCode/Starling)](LICENSE)

Read saved articles aloud. Starling turns `.txt` articles into narrated `.wav` files using Google Cloud Text-to-Speech, so a backlog of long reads becomes something you can listen to on a walk.

![starling read --dry-run in a terminal](docs/screenshot.png)

> Starling is a personal-use command-line tool. It calls **your own** Google Cloud account and **you are billed for what you synthesize** — read [What It Costs](#what-it-costs) before your first run. Not affiliated with Google.

💛 [Sponsor the dev](https://github.com/sponsors/TheGeneCode)

---

## Table of Contents

- [What Starling Does](#what-starling-does)
- [Requirements](#requirements)
- [Installation](#installation)
- [macOS and Linux](#macos-and-linux)
- [Set Up Google Cloud Credentials](#set-up-google-cloud-credentials)
- [Quick Start](#quick-start)
- [How to Use](#how-to-use)
- [Choosing a Voice](#choosing-a-voice)
- [Pronunciation Guide](#pronunciation-guide)
- [What It Costs](#what-it-costs)
- [Staying on the Free Tier](#staying-on-the-free-tier)
- [Command Reference](#command-reference)
- [Configuration Reference](#configuration-reference)
- [Updates](#updates)
- [Troubleshooting](#troubleshooting)
- [Developer Setup](#developer-setup)
- [Credits](#credits)
- [License](#license)

---

## What Starling Does

Starling narrates each article into one `.wav` file with Google Cloud's neural voices, then archives the input. It is for people who save more long-form reading than they get through, and who are willing to run their own Google Cloud project for voices better than a phone's built-in reader.

| Feature | What it does |
|---|---|
| **Clipboard capture** | `starling capture` watches your clipboard and saves copied article text and title straight into the input directory |
| **Text cleanup** | Strips footnote markers, citations and boilerplate, and turns numbers into words so they are spoken naturally |
| **Pronunciation guide** | A TOML file of words the voice gets wrong and how to say them (e.g. SCOTUS → Scotus) |
| **Random voice per article** | A different voice from a pool for each article, so a batch doesn't sound the same file after file |
| **Cost preview** | `--dry-run` reports what a run would bill without calling Google; `--confirm` shows the same report and asks before synthesizing |
| **Free voice validation** | Every configured voice name is checked against Google's catalog before anything is billed |
| **Usage log** | Each article's character count and the month's running total, so you always know where you stand |
| **Safe re-runs** | Only successfully synthesized inputs are archived; a failed article stays put and is retried next run |

---

## Requirements

- Python **3.12 or newer**.
- **[uv](https://docs.astral.sh/uv/getting-started/installation/)**.
- A **Google Cloud account with billing enabled** — required even to stay inside the free tier.
- For `starling capture`: a clipboard tool on Linux; **tkinter** and a graphical desktop too, but only for `--window`. See [macOS and Linux](#macos-and-linux).

`read`, `voices` and `usage` work on any platform.

---

## Installation

Starling is not on PyPI, and the `starling` package there is an unrelated project — never run `uv tool install starling`. Install from a release tag instead, replacing `vX.Y.Z` with the current tag from the [Releases page](https://github.com/TheGeneCode/Starling/releases):

```
uv tool install "starling @ git+https://github.com/TheGeneCode/Starling@vX.Y.Z"
starling --version
```

To upgrade later, see [Updates](#updates).

Alternatives:

- **Try it without installing:**
  `uvx --from "git+https://github.com/TheGeneCode/Starling@vX.Y.Z" starling --help`
- **From a release wheel:** download `starling-X.Y.Z-py3-none-any.whl` from the Releases page, then
  `uv tool install ./starling-X.Y.Z-py3-none-any.whl`. Each release carries a `SHA256SUMS` file and a build-provenance attestation, so you can verify the download with `sha256sum -c SHA256SUMS --ignore-missing` or `gh attestation verify starling-X.Y.Z-py3-none-any.whl --repo TheGeneCode/Starling`.

If `starling` is not found after installing, run `uv tool update-shell` and open a new shell.

---

## macOS and Linux

> **Starling is developed and used on Windows.** On macOS and Linux the full test suite runs in CI on GitHub's runners, but `starling capture` has not yet been tried on a real Mac or Linux desktop. `read`, `voices` and `usage` are plain terminal commands and should work anywhere. If something misbehaves, please [open an issue](https://github.com/TheGeneCode/Starling/issues).

**Installing**

- **macOS:** the built-in `python3` is too old, and uv downloads a suitable Python automatically. If you installed Python 3.12+ with Homebrew, uv uses that instead, and Homebrew's Python has no tkinter, so `starling capture` reports it missing. Fix it with `brew install python-tk@3.13` (matching your Python's version), or reinstall Starling on uv's own Python by adding `--managed-python` to the install command.
- **Linux:** install your distribution's Tk package for Python (e.g. `python3-tk` on Debian/Ubuntu) and a clipboard tool: `xclip` or `xsel` on X11, or `wl-clipboard` on Wayland.
- **Verifying a download on macOS:** there is no `sha256sum`; run `shasum -a 256 starling-X.Y.Z-py3-none-any.whl` and compare the result with the wheel's line in `SHA256SUMS`.

**When you close the capture window** (`starling capture --window`; plain `starling capture` reads in its own terminal when you press Enter)

- **Started from a terminal:** the reader runs in that same terminal and `capture` waits for it, so prompts work as normal. Started in the background (`starling capture &`), it gets a new window instead.
- **Started without a terminal** (Finder, the Dock, a desktop launcher):
  - **macOS** opens a new Terminal.app window. The first time, macOS asks for permission to control Terminal. Allow it; if you denied it, turn it back on under **System Settings → Privacy & Security → Automation**.
  - **Linux** opens the first of `x-terminal-emulator`, `gnome-terminal`, `konsole`, `xfce4-terminal` or `xterm` it finds. Other emulators (kitty, Alacritty, foot, WezTerm…) are not detected: start `capture` from a terminal, or on Debian/Ubuntu register yours as `x-terminal-emulator` with `update-alternatives`.
  - That new window runs your login shell, so a variable you `export`ed only in the shell that started `capture` is not seen. Put settings in `~/.config/starling/.env` or your shell profile.
- **Wayland:** Tk has no native Wayland support and runs through XWayland. The window checks the clipboard with `wl-paste` ten times a second; if it flickers or steals focus, please report it.

**Machine-local files:** the update check keeps its state in `~/Library/Application Support/starling` (macOS) or `$XDG_STATE_HOME/starling`, by default `~/.local/state/starling` (Linux). Everything else lives under `~/Starling` on every platform.

---

## Set Up Google Cloud Credentials

### Create a Google Cloud Project

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Click the **Project** dropdown at the top
3. Click **NEW PROJECT**
4. Enter a project name (e.g., "starling-tts")
5. Click **CREATE**
6. Wait for the project to be created, then select it from the dropdown

Keep this project for Starling alone — see [Staying on the Free Tier](#staying-on-the-free-tier) for why.

### Enable Billing

In the Cloud Console, go to **Billing** and link the project to a billing account. The Text-to-Speech API refuses requests without billing, even inside the free tier. Enabling billing is a verification step, not a subscription: Google charges nothing until a month's free allowance is used up.

### Enable the Text-to-Speech API

1. Go to **APIs & Services** > **Library**
2. Search for "Text-to-Speech"
3. Click on **Cloud Text-to-Speech API**
4. Click **ENABLE**

### Create a Service Account

1. Go to **APIs & Services** > **Credentials**
2. Click **+ CREATE CREDENTIALS** > **Service Account**
3. Fill in the details:
   - Service account name: `starling-service-account` (or any name)
   - Service account ID: auto-fills
   - Description: `Service account for article TTS conversion`
4. Click **CREATE AND CONTINUE**
5. Click **CONTINUE** (skip the optional steps — the account needs no roles)
6. Click **DONE**

### Generate and Download the JSON Key File

1. In **Credentials**, find your new service account and click on it
2. Go to the **KEYS** tab
3. Click **ADD KEY** > **Create new key**
4. Select **JSON**
5. Click **CREATE** — the JSON file will automatically download

### Store the Key and Point Starling at It

Move the downloaded JSON somewhere **outside any git repository**, such as `~/.config/starling/service-account.json`. Then create Starling's settings file, `~/.config/starling/.env`, next to it, containing:

```
STARLING_GOOGLE_CREDENTIALS=~/.config/starling/service-account.json
```

A real environment variable of the same name works too. See [Configuration Reference](#configuration-reference) for every setting.

`~` is expanded. If `STARLING_GOOGLE_CREDENTIALS` is unset, Starling falls back to Google's own `GOOGLE_APPLICATION_CREDENTIALS`.

> ### ⚠ The JSON key is a credential
>
> Anyone holding this file can spend money on your Google Cloud account. Treat it like a password:
>
> - **Never commit it.** Never paste it into an issue, a chat, a screenshot, or a gist.
> - Keep it outside any directory you might `git add -A` in.
> - Grant the service account **no IAM roles**. Text-to-Speech does not need one, and a role-less key is the smallest possible blast radius.
> - If the key ever leaks, follow the runbook in [SECURITY.md](SECURITY.md). Deleting the commit is **not** enough; the key must be revoked and replaced.

---

## Quick Start

```
starling read --dry-run     # costs nothing, needs no key: see what would be billed
starling read               # synthesize; prompts before overwriting an existing .wav
starling usage              # this month's character total
```

`starling read` picks up every `.txt` file in the input directory (`~/Starling/input` by default, created on first run). Put an article there by hand, or use `starling capture`.

---

## How to Use

### Capturing articles

1. Run **`starling capture`** in a terminal. It lists every article already waiting in the input directory, with its character count and this month's usage, then watches the clipboard.
2. For each article, copy the **body text** and the **title**, in either order. Starling keeps the longer as the body and turns the shorter into a filename, saves `<title>.txt` into the input directory, and starts a fresh pair for the next article. Each copy rings the terminal bell and shows in the window title; after the pair it prints the saved file, its character count and the new totals. Type `u` Enter to discard a stray first copy.
3. Press **Enter** to read them now, in the same terminal. `q` Enter quits and leaves them queued; Ctrl-C stops without reading.

Prefer a window? `starling capture --window` opens the always-on-top capture window, which shows the same information. It is used automatically when Starling has no terminal (a desktop shortcut on macOS/Linux). Closing it starts the reader: on Windows in a new console window; on macOS and Linux in the terminal you started `capture` from, or a new one if there is none ([details](#macos-and-linux)).

Set `STARLING_CAPTURE_CONFIRM=true` to have the reader show the cost report and ask before synthesizing, in either mode.

### What the cleanup does

| Stage | When | What happens |
|---|---|---|
| Footnote markers | `capture`, on save | `[1]`, `[2]` … removed |
| Boilerplate truncation | `capture`, on save | Everything from the first `Related:` onward is dropped, as is everything from a line reading exactly `For more` or `THE LATEST NEWS` |
| Citation removal | `read`, per file | Parenthetical academic citations such as `(Author, 2020, p. 14)` and any remaining `[n]` markers |
| Pronunciation guide | `read`, per file | Your [pronunciation](#pronunciation-guide) rewrites |
| **Numbers to words** | `read`, per file | `1,234` → `one thousand two hundred and thirty-four`; `$1,300 million` → `1.3 billion dollars` |
| Chunking | `read`, per file | Long articles are split at sentence boundaries to fit Google's 5,000-byte request limit, then joined back into one `.wav` |

You are billed for the text *after* cleanup, so stripped citations cost nothing.

### Where things land

| Directory | Default | What it holds |
|---|---|---|
| Input | `~/Starling/input` | `.txt` files waiting to be read |
| Output | `~/Starling/output` | Generated `.wav` files (mono, 16-bit, 24 kHz) |
| Archive | `~/Starling/archive` | Inputs that were successfully synthesized |
| Logs | `~/Starling/logs/` | `usage.log` and `errors.log` (rolls to `errors.log.1` at 1 MB) |

`read` writes `<input name>.wav` to the output directory. Only once a file is synthesized **and** logged does its input move to the archive, so a failed article stays in the input directory and is retried on the next run.

---

## Choosing a Voice

### Voice families

Google groups its voices into families that differ in quality and price. Starling reads the family from the voice name: `en-US-Chirp3-HD-Aoede` is `Chirp3-HD`, `en-US-Neural2-C` is `Neural2`.

| Family | Sounds like |
|---|---|
| **Chirp 3: HD** | Google's newest generation. Natural prosody and pacing; the closest to a person reading. **Starling's default.** |
| **Neural2** | Previous-generation neural. Clearly synthetic on long passages but perfectly listenable, at about half the price. |
| **Standard** | Older parametric synthesis. Noticeably robotic, flat prosody — but the cheapest, with the largest free allowance. |
| Studio | Tuned for long-form narration; by far the most expensive. |
| WaveNet | Legacy neural, priced like Standard. |

Prices and free allowances are in [What It Costs](#what-it-costs). Stay on Chirp 3: HD unless you read more than about 165 articles a month; past that, Standard's overage rate is about a seventh of Chirp 3: HD's and its free allowance is four times larger.

### Listing the voices Google offers

```
starling voices          # uses STARLING_LANGUAGE_CODE, default en-US
starling voices en-GB
```

Prints each voice's name, gender and family from Google's live catalog. This call is **not billed**.

### Fixed voice or a random pool

By default Starling picks a different voice for **each article** from a pool of the 22 `en-US-Chirp3-HD-*` voices. One voice narrates a whole article.

```dotenv
# Always the same voice
STARLING_VOICE_MODE=fixed
STARLING_VOICE_NAME=en-US-Chirp3-HD-Enceladus

# Or draw at random from a pool you choose
STARLING_VOICE_MODE=random
STARLING_VOICE_POOL=en-US-Chirp3-HD-Aoede,en-US-Chirp3-HD-Puck,en-US-Chirp3-HD-Charon
```

Names are case-insensitive and duplicates are dropped. Every name is checked against Google's catalog **before** anything is synthesized, so a typo costs nothing and gets a `Did you mean:` suggestion. A pool may mix families; each article is billed at its own voice's family rate.

---

## Pronunciation Guide

Google's voices misread some words. "SCOTUS" is spelled out letter by letter, but people say it as one word. The pronunciation guide is a small TOML file of `written = "spoken"` pairs. `starling read` rewrites the article text with it before synthesis, so it works for every voice family and needs no SSML.

Starling reads the guide from `<STARLING_HOME>/pronunciations.toml`, or from the path in `STARLING_PRONUNCIATIONS`. Example:

```toml
SCOTUS = "Scotus"
"C++" = "C plus plus"
NAACP = "N double-A C P"
```

How matching works:

- **Case-sensitive.** A rule for `US` does not rewrite the word "us".
- **Whole word.** `SCOTUS` matches in `SCOTUS's` and `(SCOTUS)`, but not in `SCOTUSblog`.
- **Longest key first, applied once.** With both `NASA` and `NASA JPL` listed, `NASA JPL` wins. A replacement is never matched again by another key.
- **Before numbers are converted**, so keys match the article as written.
- An empty value (`"™" = ""`) removes the word.
- A key with several words matches only the exact spacing: a single space will not match across a line break or a double space.

The replacement text is what gets billed, and what `--dry-run` counts.

A missing file at the default path is fine: there is simply no guide. A missing file at a path you set with `STARLING_PRONUNCIATIONS` is an error, as is a file that is not valid TOML. A bad guide stops `read` (and `--dry-run`) before any Google call.

Tips for the spoken form:

- Mixed case reads as a word: `Scotus`, not `SCOTUS`.
- Hyphens or spaces split syllables: `N double-A C P`.
- Letters separated by spaces are spelled out: `F B I`.

---

## What It Costs

Starling calls Google Cloud Text-to-Speech with **your** key, so **you** are billed on **your own** Google Cloud account once a month's free allowance is used up. Starling never sees or handles a payment.

> All figures below are from Google's pricing page, checked on **10 December 2026**: <https://cloud.google.com/text-to-speech/pricing>. Google can change them; check the page before a large run.

**How Google counts.** Billing is per **character** of text sent, including spaces and newlines. (SSML tags would count too, but Starling sends plain text.) The count is taken after Starling's cleanup, so stripped citations are not billed.

| Voice family | Free per month | After the free tier |
|---|---|---|
| **Chirp 3: HD** *(Starling's default)* | 1,000,000 characters | US$0.00003/char — **US$30 per 1M** |
| Neural2 | 1,000,000 characters | US$0.000016/char — US$16 per 1M |
| Polyglot (Preview) | 1,000,000 characters | US$0.000016/char — US$16 per 1M |
| Studio | 1,000,000 characters | US$0.00016/char — US$160 per 1M |
| WaveNet | 4,000,000 characters | US$0.000004/char — US$4 per 1M |
| Standard | 4,000,000 characters | US$0.000004/char — US$4 per 1M |
| Instant custom voice | none | US$0.00006/char — US$60 per 1M |
| Gemini-TTS models | none | Priced per token, not per character |

Google lists Standard and WaveNet under one SKU, and Neural2 and Polyglot under another, so mixing families within one SKU does not give you two allowances.

**A typical article** is about **6,000 characters** (most fall between about 3,200 and 9,800). On the default Chirp 3: HD:

| If you read | Characters | Cost |
|---|---|---|
| ~165 articles in a month | ~1,000,000 | **US$0.00** — inside the free tier |
| One more article past that | +6,000 | **US$0.18** |
| 300 articles in a month | 1,800,000 | **US$24.00** (800,000 billable × US$30/1M) |

**Most personal use costs nothing.** A hundred articles a month is about 600,000 characters. Past the free tier, Neural2 costs about US$0.10 an article and Standard about US$0.02 — see [Choosing a Voice](#choosing-a-voice).

### Keeping Track

- **`starling read --dry-run`** reports each file's character count and what the month would total afterwards. It makes no API calls and needs no credentials. Run it before any large batch.
- **`starling usage`** prints this month's total. `read` prints the same line before every file, so you watch it climb during a batch.
- **The usage log**, `<STARLING_HOME>/logs/usage.log`, gets one line per article:
  ```
  2026-09-02 14:32:15 | how-to-read-a-book | voice: en-US-Chirp3-HD-Aoede | characters: 5,966 | monthly total: 125,432
  ```
- **The `Billing:` line** printed by `read` and `voices` names the voice families in play and links to the pricing page.

> **The percentage Starling prints assumes a 1,000,000-character allowance.** That is right for the default Chirp 3: HD voices, but overstates your usage on Standard or WaveNet, whose allowance is 4,000,000.
>
> **The log is a record, not a limit.** It cannot stop a charge; only controls on Google's side can. See [Staying on the Free Tier](#staying-on-the-free-tier).

---

## Staying on the Free Tier

The realistic risk is not a subscription. It is a single oversized batch — a folder you forgot was full, a re-run of an archive — quietly spending past the allowance. The steps below make that hard to do by accident, and impossible to do without hearing about it.

| Protection | Does it stop spending? | Setup |
|---|---|---|
| A project used by nothing but Starling | No — but it keeps every control below scoped to Starling alone | 2 min, once |
| `starling read --dry-run` before a batch | Prevents the mistake before an API call exists | 5 sec, every batch |
| A Cloud Billing budget alert | **No.** Email only — Google is explicit that a budget does not cap usage | 3 min, once |
| A quota cap on the Text-to-Speech API | Partly — it caps the *rate*, so a runaway batch crawls instead of sprinting | 3 min, once |
| Disabling the Text-to-Speech API between batches | **Yes.** Nothing can be synthesized on the project at all | 30 sec, each way |
| Choosing a Standard or WaveNet voice | No — but it quadruples the free allowance and cuts the overage rate | 1 min, once |

Do the first three. Add the fourth if you want a ceiling, and the fifth if you want a true off-switch between batches.

### 1. Give Starling its own project

Everything below is set *per project*. If Starling shares a project with anything else, a quota cap or a disabled API takes that other thing down too, and a budget alert reports their combined spend. Keep the project from [Set Up Google Cloud Credentials](#set-up-google-cloud-credentials) for Starling alone, with Text-to-Speech the only API enabled.

### 2. Preview every batch with `--dry-run`

`starling read --dry-run` is the only control here that catches the mistake *before* it happens, and it costs nothing. To get the same preview from `capture`, set `STARLING_CAPTURE_CONFIRM=true`; to get it on demand, use `starling read --confirm`.

### 3. Set a budget alert so you hear about it fast

A budget does not cap anything. Google says so plainly: an alerts-only budget "doesn't automatically cap Google Cloud or Google Maps Platform usage or spending". What it buys you is speed — you find out in hours instead of at the end of the month.

1. In the Cloud Console, go to **Billing → Budgets & alerts**.
2. Click **CREATE BUDGET**.
3. Name it (e.g. `starling`), and under **Scope** set **Projects** to your Starling project
   only. Optionally narrow **Services** to *Cloud Text-to-Speech API*.
4. Set the **Target amount** to a small absolute figure — US$1 is a good choice, because at
   these prices US$1 of overage is already far more than a normal month.
5. Under **Actions**, keep the percent-of-budget threshold rules and add ones you will notice:
   50% and 100% of **actual** spend, plus 100% of **forecasted** spend, which fires while the
   month is still running.
6. Leave **Email alerts to billing admins and users** checked, and confirm the address that
   receives them is one you read.

Full options: [Cloud Billing budget alerts](https://cloud.google.com/billing/docs/how-to/budgets).

### 4. Cap the API quota to put a ceiling on the rate

Google offers no characters-per-month quota for Text-to-Speech, but you can lower **requests per minute**. Each request carries at most 5,000 bytes, so a low request rate puts a hard ceiling on how fast a runaway batch can spend.

1. Go to **IAM & Admin → Quotas & System Limits**.
2. Filter on **Service: Cloud Text-to-Speech API**.
3. Select the quota that matches the voices you use, and click **EDIT**:
   - `Chirp3RequestsPerMinutePerProject` — default 200 — Starling's default voices
   - `Neural2RequestsPerMinutePerProject` — default 1,000
   - `StudioRequestsPerMinutePerProject` — default 500
   - `RequestsPerMinutePerProject` — default 1,000 — everything else, Standard and WaveNet included
4. Enter a low value. A typical article is a handful of requests, so **5 requests per minute**
   is ample for personal batches — a large batch just takes longer.
5. Save, then reload the page and confirm the console shows the new value. Google does not
   promise quota changes apply instantly.

Reference: [Text-to-Speech quotas and limits](https://cloud.google.com/text-to-speech/quotas).

### 5. Turn the API off between batches

The only setting here that makes spending impossible, and it takes seconds.

- **Off:** **APIs & Services → Enabled APIs & services → Cloud Text-to-Speech API →
  DISABLE API**. Nothing on the project can synthesize anything — not a runaway batch, and
  not a leaked key.
- **On:** the same page, **ENABLE**, just before a batch.

While it is off, `starling read` and `starling voices` fail with a `403` naming the disabled API. `starling read --dry-run` and `starling usage` still work.

### 6. Pick a voice family with more headroom

If the default allowance is a real constraint, switching to Standard or WaveNet is the biggest change you can make — see [Choosing a Voice](#choosing-a-voice).

### If you want an automatic shut-off (advanced)

Google documents a budget that unlinks billing from the project when it fires: [Disable billing with notifications](https://cloud.google.com/billing/docs/how-to/disable-billing-with-notifications). Google warns it can irretrievably delete resources, can still overshoot, and needs Billing Account Administrator rights. For Starling, disabling the API between batches is a harder stop with none of that risk.

### If a charge does appear

1. Disable the Text-to-Speech API (step 5) — that stops anything further immediately.
2. Run `starling usage` and open `<STARLING_HOME>/logs/usage.log`. Every synthesized file is
   there with its character count, so you can see exactly which batch did it.
3. Check **Billing → Reports**, filtered to the project, for what Google actually billed.
4. The free allowance is monthly, so the meter starts again next month. Before your next
   batch, set the budget alert and the quota cap if you have not.

---

## Command Reference

Bare `starling` (no subcommand) runs `starling read`.

| Command | What it does |
|---|---|
| `starling read [--input-dir PATH] [-y\|--yes\|--overwrite] [--dry-run\|--confirm] [--pause-on-error]` | Synthesize every `.txt` in the input directory. |
| `starling capture [--window]` | Watch the clipboard and save articles into the input directory: in this terminal, or in a window with `--window`. |
| `starling voices [LANGUAGE_CODE]` | List the Google voices available for a language (defaults to `STARLING_LANGUAGE_CODE`). |
| `starling usage` | Print this month's character total from the usage log. |

`read` flags:
- `--input-dir PATH` — read `.txt` files from `PATH` for this run instead of `STARLING_INPUT_DIR`.
- `-y`, `--yes`, `--overwrite` — overwrite an existing `.wav` without prompting.
- `--dry-run` — report what would be synthesized and billed, without calling Google or needing credentials.
- `--confirm` — print the dry-run report, then ask before synthesizing. Cannot be combined with `--dry-run`.
- `--pause-on-error` — if any file failed, wait for Enter before exiting. `capture --window` passes this to the reader window it opens, so that window stays open when something went wrong.

`read` ends by listing every file that failed and why, and exits with status 1 if any did. `Ctrl-C` exits with status 130.

---

## Configuration Reference

Settings go in **`~/.config/starling/.env`** on every platform (`$XDG_CONFIG_HOME/starling/.env` if you set `XDG_CONFIG_HOME`), so Starling finds them whatever directory you run it from. A value in the file does **not** override a variable already set in the real environment. [`.env.example`](.env.example) is an annotated template: copy it there and edit.

Starling 0.3 and earlier read a `.env` from your home directory instead. A home-directory `.env` that sets `STARLING_` variables is still read, with a note asking you to move those settings, until you create the new file.

| Variable | Default | What it does |
|---|---|---|
| `STARLING_GOOGLE_CREDENTIALS` | *(falls back to `GOOGLE_APPLICATION_CREDENTIALS`)* | Path to the service-account JSON key. `~` is expanded. |
| `STARLING_HOME` | `~/Starling` | Root directory. Setting this alone relocates everything below it. |
| `STARLING_INPUT_DIR` | `<STARLING_HOME>/input` | Where `read` looks for `.txt` files. `read --input-dir PATH` overrides it for one run. |
| `STARLING_OUTPUT_DIR` | `<STARLING_HOME>/output` | Where `.wav` files are written. |
| `STARLING_ARCHIVE_DIR` | `<STARLING_HOME>/archive` | Where inputs move after a successful read. |
| `STARLING_USAGE_LOG` | `<STARLING_HOME>/logs/usage.log` | The character-usage log. |
| `STARLING_ERROR_LOG` | `<STARLING_HOME>/logs/errors.log` | The error log. |
| `STARLING_LANGUAGE_CODE` | `en-US` | BCP-47 language tag to synthesize in. |
| `STARLING_VOICE_MODE` | `random` | `random` (draw from the pool per article) or `fixed`. |
| `STARLING_VOICE_NAME` | `en-US-Chirp3-HD-Enceladus` | The voice used when `STARLING_VOICE_MODE=fixed`. |
| `STARLING_VOICE_POOL` | the 22 built-in `en-US-Chirp3-HD-*` voices | Comma-separated pool for `random` mode. A value with no names is an error; unset it instead. |
| `STARLING_PRONUNCIATIONS` | `<STARLING_HOME>/pronunciations.toml` | Your pronunciation guide. Optional at the default path; an error if set here and missing. |
| `STARLING_CAPTURE_CONFIRM` | off | `true` makes `capture` launch the reader with `--confirm`: it prints the `--dry-run` report and asks before synthesizing. |
| `STARLING_UPDATE_CHECK` | enabled | Set to `false`, `0`, `no` or `off` to disable the weekly release check. |

Starling also *sets* `GOOGLE_APPLICATION_CREDENTIALS` at runtime so the Google client library can find the key.

---

## Updates

At most once every 7 days, Starling checks GitHub for a newer release on a background thread. It never blocks or prompts; if there is one, a later run prints:

```
A new Starling release is available: v0.2.0 (you have 0.1.0)
https://github.com/TheGeneCode/Starling/releases
```

Any failure (no network, rate limit, bad response) is silently ignored. The request is a plain GET of the public releases API and sends no identifiers; GitHub sees only what any web request carries (your IP address and a generic `python-requests` user agent). The check is skipped when Starling runs from a source checkout. Its throttle state lives in your platform's local app-data directory. To turn it off, set `STARLING_UPDATE_CHECK=false`.

There is no auto-updater. To upgrade, re-run the install command with the new tag and `--force`:

```
uv tool install --force "starling @ git+https://github.com/TheGeneCode/Starling@vX.Y.Z"
```

---

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `No Google Cloud credentials configured.` | Neither `STARLING_GOOGLE_CREDENTIALS` nor `GOOGLE_APPLICATION_CREDENTIALS` is set. See [Set Up Google Cloud Credentials](#set-up-google-cloud-credentials). |
| `Google Cloud credentials file not found: <path>` | The path is wrong. Check for a stray quote and remember `.env` values do not override a real environment variable of the same name. |
| Settings in a `.env` file are ignored | Starling reads only `~/.config/starling/.env`, never a `.env` in the current directory. See [Configuration Reference](#configuration-reference). |
| `Google Cloud credentials path is not a file` | The variable points at the folder rather than the `.json` key inside it. |
| A `403` mentioning the API has not been used in the project or is disabled | The Text-to-Speech API or billing is not enabled on that project. Both are in the setup section. |
| `Unknown voice name: X  Did you mean: …?` | A typo in `STARLING_VOICE_NAME` or `STARLING_VOICE_POOL`. Run `starling voices`. Nothing was billed. |
| `Google's voice catalog came back empty` | `STARLING_LANGUAGE_CODE` is not a language Google serves. Try `en-US`. |
| `STARLING_VOICE_MODE=… is not valid.` | Use `fixed` or `random`. |
| `STARLING_VOICE_POOL is set but lists no voice names.` | Remove the variable to fall back to the default pool. |
| `No text files found.` | The input directory is empty or is not the one you think. Check `STARLING_INPUT_DIR`, or pass `starling read --input-dir PATH`. |
| `Starling's capture UI needs tkinter, which is not installed…` | The interpreter has no tkinter. `read`, `voices` and `usage` still work. |
| `Starling's capture UI needs a graphical display` | Running headless or over SSH without a display. |
| `could not read the clipboard` | Linux has no clipboard tool. Install `xclip` or `xsel` (X11), or `wl-clipboard` (Wayland). |
| A dialog saying `no terminal window could be opened` | `capture` was started without a terminal and could not open one. Your articles are saved; run `starling read`. Linux: install a terminal emulator such as `xterm`, or start `capture` from a terminal. macOS: allow Automation → Terminal under System Settings → Privacy & Security, or start from Terminal. |
| A reader opened in a new Terminal.app window ignores a setting you `export`ed | That window runs your login shell, not the shell that started `capture`. Put the setting in `~/.config/starling/.env` or your shell profile. |
| `starling` not found after installing | uv's tool directory is not on `PATH`. Run `uv tool update-shell`, then open a new shell. |
| An unexpected error, with a pointer to the error log | Full traceback is in `<STARLING_HOME>/logs/errors.log`. Include it in a bug report. |
| A surprise Google Cloud bill | See [If a charge does appear](#if-a-charge-does-appear). |

---

## Developer Setup

```sh
git clone https://github.com/TheGeneCode/Starling
cd Starling
uv sync --group dev
cp .env.example .env
git config core.hooksPath .githooks
uv run starling --version
```

Run from the checkout, Starling reads the repository's own `.env` in place of `~/.config/starling/.env`. [CONTRIBUTING.md](CONTRIBUTING.md) lists the checks a change must pass, [docs/RELEASING.md](docs/RELEASING.md) covers cutting a release, and [GLOSSARY.md](GLOSSARY.md) defines project vocabulary. Tests never touch the network or real credentials.

---

## Credits

The Starling icon and artwork are by **[Sidney Goulet](https://danedear.com)**. Want art for your own project? See more of her work at [danedear.com](https://danedear.com).

## License

The code is GPL-3.0-or-later, see [LICENSE](LICENSE).

The icon artwork (`resources/icons/starling.png`, `src/starling/resources/starling.ico` and `starling.png`, and the images derived from them in `docs/`) is © Sidney Goulet, used with permission. It is **not** covered by the GPL. See [NOTICE](NOTICE). If you fork or redistribute Starling under your own name, replace the icons.
