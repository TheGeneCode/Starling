"""
The capture state every front end shares: what was copied, what is queued, what it will cost.

Importing this module has no side effects and imports neither tkinter nor pyperclip;
`summarize_queue` imports `starling.billing` on first call, and never `starling.reader`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Final

from starling.config import ConfigError
from starling.pronunciations import EMPTY_GUIDE, load_pronunciations

if TYPE_CHECKING:
    from pathlib import Path

    from starling.config import StarlingConfig
    from starling.pronunciations import PronunciationGuide

ENTRY_MAX_LENGTH: Final = 92
PREVIEW_MAX_LENGTH: Final = 60
QUEUE_NAME_WIDTH: Final = 40
FILENAME_MAX_LENGTH: Final = 120
UNTITLED_STEM: Final = "untitled"
CLIPBOARD_HELP: Final = (
    "Error: could not read the clipboard. On Linux, install xclip or xsel (X11) or "
    "wl-clipboard (Wayland) with your package manager, then run `starling capture` again."
)
TITLE_PREFIX: Final = "Starling capture"


class CaptureMode(StrEnum):
    TERMINAL = "terminal"
    WINDOW = "window"


def choose_capture_mode(*, window: bool, interactive: bool) -> CaptureMode:
    """Pick the window when asked for, or when there is no terminal to draw in."""
    return CaptureMode.WINDOW if window or not interactive else CaptureMode.TERMINAL


def make_filename_ready(filename: str) -> str:
    valid_chars = "-_.() abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
    return re.sub(r"[^" + valid_chars + "]", "", filename)


def refine_text(text: str) -> str:
    # Windows clipboard text already ends lines with \r\n; text-mode write_text would turn
    # each \n into \r\n again, saving \r\r\n.
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"\[\d+\]", "", text)
    discard_after_strings = ["Related:"]
    discard_after_lines = ["For more", "THE LATEST NEWS"]
    # Find the first occurrence of any discard string in the text
    discard_index = min(
        [text.find(s) for s in discard_after_strings],
    )  # -1 if none found
    if discard_index >= 0:
        text = text[:discard_index]

    # Search for whole lines that are not wanted and discard everything after
    lines = text.splitlines(keepends=True)
    text = ""
    for line in lines:
        if line.strip() in discard_after_lines:
            break
        text += line

    return text


def shorten_text(text: str, max_length: int = ENTRY_MAX_LENGTH) -> str:
    """
    Shorten text to a maximum length, adding ellipsis if truncated.

    Args:
        text: The text to shorten.
        max_length: The maximum allowed length (default: 92).

    Returns:
        The shortened text with ellipsis if it exceeds the limit.
    """
    if len(text) <= max_length:
        return text
    return text[: max_length - 3] + "..."


def article_stem(title: str) -> str:
    """Filename stem for a title: filename-safe, at most FILENAME_MAX_LENGTH, never empty."""
    stem = make_filename_ready(title).strip()[:FILENAME_MAX_LENGTH].strip()
    return stem or UNTITLED_STEM


def preview(text: str, max_length: int = PREVIEW_MAX_LENGTH) -> str:
    """One-line excerpt: whitespace runs (including newlines) collapsed, then shortened."""
    return shorten_text(" ".join(text.split()), max_length)


class StepKind(StrEnum):
    """What a clipboard offer (or a discard) did to the capture session."""

    IGNORED = "ignored"  # empty, unchanged since last poll, or refined to nothing
    PENDING = "pending"  # first half of a pair is held
    SAVED = "saved"  # pair completed and written
    FAILED = "failed"  # pair completed but the write raised OSError
    DISCARDED = "discarded"  # user dropped the pending half


@dataclass(frozen=True, slots=True)
class CaptureStep:
    """The outcome of one session action, for a front end to react to."""

    kind: StepKind
    path: Path | None = None  # SAVED/FAILED: the target file
    replaced: bool = False  # SAVED: a file with that name already existed
    error: str = ""  # FAILED: str(exc)


class CaptureSession:
    """
    The two-copy state machine: one copy is held until its partner arrives, then both save.

    The longer of the pair is the article body; the shorter names the file. Front ends feed
    every clipboard read to `offer` and render the returned `CaptureStep`.
    """

    def __init__(self, output_dir: Path, *, seed: str) -> None:
        """Watch for copies to save in ``output_dir``; ``seed`` is the clipboard at start."""
        self.output_dir = output_dir
        # Whatever was on the clipboard at startup is not a capture.
        self.previous_clipboard = seed
        self.pending = ""
        self.last_step: CaptureStep | None = None

    def offer(self, text: str) -> CaptureStep:
        """Take one clipboard read; hold it, pair it with the held text, or ignore it."""
        if not text or text == self.previous_clipboard:
            return CaptureStep(StepKind.IGNORED)
        # Consumed before refining, so text that refines to nothing is not re-offered.
        self.previous_clipboard = text
        refined = refine_text(text)
        if not refined:
            return CaptureStep(StepKind.IGNORED)
        if not self.pending:
            self.pending = refined
            step = CaptureStep(StepKind.PENDING)
        else:
            step = self._save_pair(self.pending, refined)
        self.last_step = step
        return step

    def _save_pair(self, first: str, second: str) -> CaptureStep:
        """Write the longer text to a file named after the shorter; clear ``pending``."""
        # Ties go to the second copy as the body, as they always have.
        long, short = (first, second) if len(first) > len(second) else (second, first)
        path = self.output_dir / f"{article_stem(short)}.txt"
        replaced = path.exists()
        # Cleared whatever the outcome, so the next copy starts a fresh pair.
        self.pending = ""
        try:
            path.write_text(long, encoding="utf-8")
        except OSError as exc:
            return CaptureStep(StepKind.FAILED, path=path, error=str(exc))
        return CaptureStep(StepKind.SAVED, path=path, replaced=replaced)

    def discard_pending(self) -> bool:
        """Drop the held first copy; False if nothing was held."""
        if not self.pending:
            return False
        self.pending = ""
        self.last_step = CaptureStep(StepKind.DISCARDED)
        return True


@dataclass(frozen=True, slots=True)
class QueuedArticle:
    """One `.txt` waiting in the input directory."""

    name: str  # file stem
    char_count: int  # billed characters, exactly as `read --dry-run` counts them


@dataclass(frozen=True, slots=True)
class QueueSummary:
    """The input directory and this month's usage, as `read` would bill them."""

    articles: tuple[QueuedArticle, ...]
    month: str  # "YYYY-MM", from get_monthly_total
    month_chars: int  # already logged this month
    allowance: int  # billing.FREE_TIER_CHARACTERS
    warning: str = ""  # non-empty when counts are approximate (guide failed to load)

    @property
    def total_chars(self) -> int:
        """Billed characters across every queued article."""
        return sum(article.char_count for article in self.articles)

    @property
    def projected_chars(self) -> int:
        """Return the month's total once the queue has been read."""
        return self.month_chars + self.total_chars


def summarize_queue(config: StarlingConfig) -> QueueSummary:
    """Measure the input directory the way `read` would bill it. Never calls Google."""
    # billing, never reader: reader pulls in google-cloud-texttospeech (1-2 s, during which
    # capture was not watching the clipboard). Still lazy, so num2words (~45 ms) loads after
    # the front end's first paint.
    from starling.billing import (  # noqa: PLC0415
        FREE_TIER_CHARACTERS,
        get_monthly_total,
        plan_dry_run,
    )

    guide, warning = _load_guide(config)
    # The same file set `reader._run_read` processes.
    entries = plan_dry_run(sorted(config.input_dir.glob("*.txt")), config, guide=guide)
    monthly = get_monthly_total(config.usage_log_path)
    return QueueSummary(
        articles=tuple(QueuedArticle(entry.path.stem, entry.char_count) for entry in entries),
        month=monthly["current_month"],
        month_chars=monthly["total_chars"],
        allowance=FREE_TIER_CHARACTERS,
        warning=warning,
    )


def _load_guide(config: StarlingConfig) -> tuple[PronunciationGuide, str]:
    """Load the pronunciation guide; on failure, return the empty one plus a warning."""
    try:
        guide = load_pronunciations(
            config.pronunciations_path,
            required=config.pronunciations_required,
        )
    except ConfigError as exc:
        return EMPTY_GUIDE, f"Counts exclude the pronunciation guide: {exc}"
    return guide, ""


def status_kind(session: CaptureSession) -> StepKind | None:
    """Return the kind front ends key colours and titles off; None before anything happened."""
    if session.pending:
        return StepKind.PENDING
    return session.last_step.kind if session.last_step is not None else None


def title_text(session: CaptureSession) -> str:
    """Console title: the state at a glance from the taskbar or tab."""
    match status_kind(session):
        case StepKind.PENDING:
            return f"{TITLE_PREFIX} — 1/2 copied"
        case StepKind.SAVED:
            return f"{TITLE_PREFIX} — saved"
        case StepKind.FAILED:
            return f"{TITLE_PREFIX} — save failed"
        case _:
            return f"{TITLE_PREFIX} — watching"


def describe_status(session: CaptureSession) -> str:
    """Return the one-line status a front end shows for the session's current state."""
    if session.pending:
        return (
            f"Got 1 of 2 ({len(session.pending):,} chars): "
            f'"{preview(session.pending)}" — copy the other half.'
        )
    step = session.last_step
    if step is None:
        return "Watching the clipboard. Copy an article's body and its title, in either order."
    name = step.path.name if step.path is not None else ""
    match step.kind:
        case StepKind.SAVED:
            replaced = " (replaced the older file)" if step.replaced else ""
            return f"Saved {name}{replaced}. Copy the next article."
        case StepKind.FAILED:
            return f"Could not save {name}: {step.error}"
        case _:
            return "Discarded the first copy. Copy an article's body and its title."


def queue_lines(summary: QueueSummary, width: int = QUEUE_NAME_WIDTH) -> list[str]:
    """One fixed-width line per queued article: name, then billed characters."""
    return [
        f"{shorten_text(article.name, width):<{width}} {article.char_count:>9,}"
        for article in summary.articles
    ]


def totals_line(summary: QueueSummary) -> str:
    """How many files are queued and what they will bill."""
    count = len(summary.articles)
    if not count:
        return "Nothing queued."
    return f"{count} file{'s' if count != 1 else ''} queued, {summary.total_chars:,} characters."


def usage_line(summary: QueueSummary) -> str:
    """Return the month's usage before and after reading the queue, against the allowance."""
    before = summary.month_chars / summary.allowance
    after = summary.projected_chars / summary.allowance
    return (
        f"This month ({summary.month}): {summary.month_chars:,} → "
        f"{summary.projected_chars:,} characters ({before:.0%} → {after:.0%})"
    )
