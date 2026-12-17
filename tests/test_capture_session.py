"""Tests for the front-end-neutral capture state: session, queue summary, formatters."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest

from starling import billing
from starling.capture_session import (
    FILENAME_MAX_LENGTH,
    PREVIEW_MAX_LENGTH,
    CaptureMode,
    CaptureSession,
    CaptureStep,
    QueuedArticle,
    QueueSummary,
    StepKind,
    article_stem,
    choose_capture_mode,
    describe_status,
    preview,
    queue_lines,
    refine_text,
    status_kind,
    summarize_queue,
    title_text,
    totals_line,
    usage_line,
)
from starling.pronunciations import EMPTY_GUIDE

if TYPE_CHECKING:
    from pathlib import Path

    from starling.config import StarlingConfig

BODY = "This is a long article body with plenty of characters in it."
TITLE = "Short Title"


def _month() -> str:
    return datetime.now(tz=UTC).strftime("%Y-%m")


def _summary(*, month_chars: int = 0, sizes: tuple[int, ...] = ()) -> QueueSummary:
    return QueueSummary(
        articles=tuple(QueuedArticle(f"a{i}", n) for i, n in enumerate(sizes)),
        month="2026-12",
        month_chars=month_chars,
        allowance=1_000_000,
    )


# ---------------------------------------------------------------------------
# CaptureSession
# ---------------------------------------------------------------------------


def test_offer_first_text_is_pending(tmp_config: StarlingConfig) -> None:
    """Test that the first copy is held and nothing is written."""
    session = CaptureSession(tmp_config.input_dir, seed="")

    step = session.offer("Body text")

    assert step.kind is StepKind.PENDING
    assert session.pending == "Body text"
    assert list(tmp_config.input_dir.iterdir()) == []


@pytest.mark.parametrize("body_first", [True, False], ids=["body_first", "title_first"])
def test_offer_pair_saves_longer_as_body(tmp_config: StarlingConfig, *, body_first: bool) -> None:
    """Test that the longer copy is the body whichever order the pair arrives in."""
    session = CaptureSession(tmp_config.input_dir, seed="")
    first, second = (BODY, TITLE) if body_first else (TITLE, BODY)

    session.offer(first)
    step = session.offer(second)

    assert step.kind is StepKind.SAVED
    assert step.path == tmp_config.input_dir / f"{TITLE}.txt"
    assert step.path.read_text(encoding="utf-8") == BODY
    assert session.pending == ""


def test_offer_ignores_seed_unchanged_and_empty(tmp_config: StarlingConfig) -> None:
    """Test that the startup clipboard and empty reads are no-ops."""
    session = CaptureSession(tmp_config.input_dir, seed="x")

    assert session.offer("x").kind is StepKind.IGNORED
    assert session.offer("").kind is StepKind.IGNORED
    assert session.last_step is None
    assert session.previous_clipboard == "x"


def test_offer_text_refining_to_empty_is_consumed_not_pending(tmp_config: StarlingConfig) -> None:
    """Test that a footnote-only copy is consumed without filling the pending slot."""
    session = CaptureSession(tmp_config.input_dir, seed="")
    assert refine_text("[1]") == ""

    step = session.offer("[1]")

    assert step.kind is StepKind.IGNORED
    assert session.previous_clipboard == "[1]"
    assert session.pending == ""


def test_offer_reports_replaced_file(tmp_config: StarlingConfig) -> None:
    """Test that overwriting an existing article is flagged."""
    (tmp_config.input_dir / "Title.txt").write_text("old", encoding="utf-8")
    session = CaptureSession(tmp_config.input_dir, seed="")

    session.offer(BODY)
    step = session.offer("Title")

    assert step.kind is StepKind.SAVED
    assert step.replaced is True
    assert (tmp_config.input_dir / "Title.txt").read_text(encoding="utf-8") == BODY


def test_offer_failed_save_returns_failed_and_clears_pending(tmp_path: Path) -> None:
    """Test that an OSError on save becomes a FAILED step, not an exception."""
    session = CaptureSession(tmp_path / "missing", seed="")

    session.offer(BODY)
    step = session.offer(TITLE)

    assert step.kind is StepKind.FAILED
    assert step.error
    assert step.path == tmp_path / "missing" / f"{TITLE}.txt"
    assert session.pending == ""
    assert session.last_step is step


def test_discard_pending(tmp_config: StarlingConfig) -> None:
    """Test that discard drops a held copy once, then reports nothing to drop."""
    session = CaptureSession(tmp_config.input_dir, seed="")
    session.offer("Body text")

    assert session.discard_pending() is True
    assert session.discard_pending() is False
    assert session.last_step == CaptureStep(StepKind.DISCARDED)
    assert session.pending == ""


def test_article_stem_falls_back_to_untitled() -> None:
    """Test that a title with no filename-safe characters is not an empty stem."""
    assert article_stem("日本語") == "untitled"
    assert article_stem("  ") == "untitled"


def test_article_stem_caps_length() -> None:
    """Test that a very long title is truncated."""
    assert len(article_stem("a" * 300)) == FILENAME_MAX_LENGTH


# ---------------------------------------------------------------------------
# summarize_queue
# ---------------------------------------------------------------------------


def test_summarize_queue_counts_like_dry_run(tmp_config: StarlingConfig) -> None:
    """Test that the counts are the ones `read --dry-run` bills."""
    (tmp_config.input_dir / "b.txt").write_text("Second [1] article, 1,300 million.", "utf-8")
    (tmp_config.input_dir / "a.txt").write_text("First article about $5 billion.", "utf-8")

    summary = summarize_queue(tmp_config)
    entries = billing.plan_dry_run(
        sorted(tmp_config.input_dir.glob("*.txt")), tmp_config, guide=EMPTY_GUIDE
    )

    assert [a.name for a in summary.articles] == ["a", "b"]
    assert [a.char_count for a in summary.articles] == [e.char_count for e in entries]


def test_summarize_queue_reads_month_total(tmp_config: StarlingConfig) -> None:
    """Test that this month's logged characters feed the projection."""
    (tmp_config.input_dir / "a.txt").write_text("x" * 1000, encoding="utf-8")
    tmp_config.usage_log_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_config.usage_log_path.write_text(
        f"{_month()}-01 | a | voice: v | characters: 250,000 | monthly total: 250,000\n",
        encoding="utf-8",
    )

    summary = summarize_queue(tmp_config)

    assert summary.month_chars == 250_000
    assert summary.projected_chars == 250_000 + summary.total_chars
    assert summary.total_chars > 0


def test_summarize_queue_empty_dir(tmp_config: StarlingConfig) -> None:
    """Test that an empty queue summarizes to nothing."""
    summary = summarize_queue(tmp_config)

    assert summary.articles == ()
    assert totals_line(summary) == "Nothing queued."


def test_summarize_queue_guide_error_is_warning(tmp_config: StarlingConfig) -> None:
    """Test that a missing required guide yields a warning, not an exception."""
    (tmp_config.input_dir / "a.txt").write_text("Some article text.", encoding="utf-8")
    config = replace(
        tmp_config,
        pronunciations_path=tmp_config.home_dir / "absent.toml",
        pronunciations_required=True,
    )

    summary = summarize_queue(config)

    assert summary.warning.startswith("Counts exclude the pronunciation guide")
    assert summary.articles[0].char_count > 0


# ---------------------------------------------------------------------------
# formatters
# ---------------------------------------------------------------------------


def _session_in(state: str, tmp_path: Path) -> CaptureSession:
    session = CaptureSession(tmp_path, seed="")
    if state == "pending":
        session.offer("Body text")
    elif state in {"saved", "replaced"}:
        if state == "replaced":
            (tmp_path / "T.txt").write_text("old", encoding="utf-8")
        session.offer(BODY)
        session.offer("T")
    elif state == "failed":
        session.output_dir = tmp_path / "missing"
        session.offer(BODY)
        session.offer("T")
    elif state == "discarded":
        session.offer("Body text")
        session.discard_pending()
    return session


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        ("idle", "Watching the clipboard. Copy an article's body and its title, in either order."),
        ("pending", 'Got 1 of 2 (9 chars): "Body text" — copy the other half.'),
        ("saved", "Saved T.txt. Copy the next article."),
        ("replaced", "Saved T.txt (replaced the older file). Copy the next article."),
        ("failed", "Could not save T.txt: "),
        ("discarded", "Discarded the first copy. Copy an article's body and its title."),
    ],
)
def test_describe_status_each_state(tmp_path: Path, state: str, expected: str) -> None:
    """Test the status line for every session state."""
    text = describe_status(_session_in(state, tmp_path))

    assert text.startswith(expected) if state == "failed" else text == expected


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        ("idle", "Starling capture — watching"),
        ("pending", "Starling capture — 1/2 copied"),
        ("saved", "Starling capture — saved"),
        ("failed", "Starling capture — save failed"),
        ("discarded", "Starling capture — watching"),
    ],
)
def test_title_text_each_state(tmp_path: Path, state: str, expected: str) -> None:
    assert title_text(_session_in(state, tmp_path)) == expected


@pytest.mark.parametrize(
    ("window", "interactive", "expected"),
    [
        (False, True, CaptureMode.TERMINAL),
        (True, True, CaptureMode.WINDOW),
        (False, False, CaptureMode.WINDOW),
        (True, False, CaptureMode.WINDOW),
    ],
)
def test_choose_capture_mode(*, window: bool, interactive: bool, expected: CaptureMode) -> None:
    assert choose_capture_mode(window=window, interactive=interactive) is expected


def test_offer_equal_length_pair_second_copy_is_body(tmp_config: StarlingConfig) -> None:
    """Test that a length tie makes the second copy the body and the first the title."""
    session = CaptureSession(tmp_config.input_dir, seed="")

    session.offer("AAAA")
    step = session.offer("BBBB")

    assert step.path == tmp_config.input_dir / "AAAA.txt"
    assert step.path.read_text(encoding="utf-8") == "BBBB"


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        ("idle", None),
        ("pending", StepKind.PENDING),
        ("saved", StepKind.SAVED),
        ("failed", StepKind.FAILED),
        ("discarded", StepKind.DISCARDED),
    ],
)
def test_status_kind_each_state(tmp_path: Path, state: str, expected: StepKind | None) -> None:
    """Test that the colour/title key follows pending first, then the last step."""
    assert status_kind(_session_in(state, tmp_path)) == expected


def test_status_kind_pending_after_a_save_wins(tmp_path: Path) -> None:
    """Test that a new held copy overrides the previous SAVED step."""
    session = _session_in("saved", tmp_path)

    session.offer("Another body")

    assert status_kind(session) is StepKind.PENDING


@pytest.mark.parametrize(
    ("sizes", "expected"),
    [((1_234,), "1 file queued, 1,234 characters."), ((1, 2), "2 files queued, 3 characters.")],
)
def test_totals_line_pluralises(sizes: tuple[int, ...], expected: str) -> None:
    """Test singular versus plural file count."""
    assert totals_line(_summary(sizes=sizes)) == expected


def test_preview_collapses_whitespace_and_shortens() -> None:
    """Test that newlines/runs collapse to single spaces before the length cap."""
    assert preview("a\n\n  b\tc") == "a b c"
    assert len(preview("word " * 50)) == PREVIEW_MAX_LENGTH


def test_usage_line_format() -> None:
    """Test the month usage line, before and after the queue."""
    line = usage_line(_summary(month_chars=125_432, sizes=(20_100,)))

    assert "125,432 → 145,532 characters (13% → 15%)" in line


def test_queue_lines_truncate_long_names() -> None:
    """Test that a long article name is shortened to the column width."""
    summary = QueueSummary((QueuedArticle("n" * 80, 5),), "2026-12", 0, 1_000_000)

    (line,) = queue_lines(summary)

    assert line.startswith("n" * 37 + "...")
    assert line[40] == " "
