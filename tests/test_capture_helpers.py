"""Behavioral tests for capture.py's pure text-processing helpers."""

from __future__ import annotations

import pytest

from starling.capture_session import (
    make_filename_ready,
    refine_text,
    shorten_text,
)

# ---------------------------------------------------------------------------
# make_filename_ready
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param("abc DEF 123-_.() ", "abc DEF 123-_.() ", id="already_valid_unchanged"),
        pytest.param('a:b?c"d<e>f|g*h/i\\j', "abcdefghij", id="strips_windows_reserved_chars"),
        pytest.param("", "", id="empty_string"),
        pytest.param(":::???", "", id="all_invalid_chars_returns_empty"),
        pytest.param("café_文件", "caf_", id="strips_unicode_accents_and_cjk"),
    ],
)
def test_make_filename_ready(text: str, expected: str) -> None:
    """Test make_filename_ready across valid, invalid, empty, and unicode input."""
    assert make_filename_ready(text) == expected


# ---------------------------------------------------------------------------
# shorten_text
# ---------------------------------------------------------------------------


def test_shorten_text_at_exactly_max_length_is_unchanged() -> None:
    """Test the boundary where len(text) == max_length: no truncation."""
    text = "x" * 92
    assert shorten_text(text) == text


def test_shorten_text_one_over_max_length_truncates_with_ellipsis() -> None:
    """Test the boundary just above max_length: truncates to max_length total chars."""
    text = "x" * 93
    result = shorten_text(text)
    assert len(result) == 92
    assert result == "x" * 89 + "..."


def test_shorten_text_empty_string() -> None:
    """Test that an empty string is returned unchanged."""
    assert shorten_text("") == ""


def test_shorten_text_custom_max_length() -> None:
    """Test shorten_text honors a caller-supplied max_length parameter."""
    result = shorten_text("abcdefghij", max_length=5)
    assert result == "ab..."
    assert len(result) == 5


def test_shorten_text_max_length_three_is_ellipsis_only() -> None:
    """Test the smallest max_length for which the ellipsis-only output is still correct."""
    result = shorten_text("abcdefghij", max_length=3)
    assert result == "..."
    assert len(result) == 3


def test_shorten_text_max_length_below_three_produces_output_longer_than_max_length() -> None:
    """
    Document a boundary defect: max_length < 3 makes the result LONGER than max_length.

    ``text[: max_length - 3]`` goes negative once ``max_length < 3``, so instead of
    truncating harder it slices from the *end* of the string (e.g. ``max_length=2``
    gives ``text[:-1]``, i.e. "all but the last character"). The three-character
    "..." is then appended on top, so the returned string is far longer than the
    caller's requested max_length instead of being capped by it.
    """
    text = "abcdef"
    result = shorten_text(text, max_length=2)
    assert result == "abcde..."
    assert len(result) > 2


# ---------------------------------------------------------------------------
# refine_text
# ---------------------------------------------------------------------------


def test_refine_text_removes_footnote_markers() -> None:
    """Test that bracketed footnote markers are stripped."""
    result = refine_text("Hello [1] world [22].")
    assert result == "Hello  world ."


def test_refine_text_truncates_at_related_marker() -> None:
    """Test that text is cut off at the first 'Related:' occurrence."""
    result = refine_text("Keep this. Related: some other stuff here")
    assert result == "Keep this. "


def test_refine_text_stops_at_exact_discard_line() -> None:
    """Test that a line matching a discard marker exactly drops itself and all following lines."""
    result = refine_text("Line one\nFor more\nLine three\n")
    assert result == "Line one\n"


def test_refine_text_partial_match_discard_line_is_not_truncated() -> None:
    """
    Document a boundary footgun: discard-line matching requires an EXACT full-line match.

    ``line.strip() in discard_after_lines`` only matches when the entire
    stripped line equals "For more" or "THE LATEST NEWS" verbatim — a line
    like "For more info" (a very plausible real-world variant) does not
    trigger the cutoff at all, so trailing boilerplate leaks straight
    through into the narrated text.
    """
    text = "Line one\nFor more info\nLine three\n"
    assert refine_text(text) == text


def test_refine_text_stops_at_latest_news_marker_line() -> None:
    """Test the second discard-line marker, 'THE LATEST NEWS', behaves like 'For more'."""
    result = refine_text("Line one\nTHE LATEST NEWS\nLine three\n")
    assert result == "Line one\n"


def test_refine_text_normalizes_crlf_and_lone_cr_to_lf() -> None:
    """Test that clipboard CRLF and lone CR become LF, so saving cannot double them."""
    assert refine_text("One\r\nTwo\rThree\n") == "One\nTwo\nThree\n"


def test_refine_text_no_discard_markers_present() -> None:
    """Test that text without any discard marker or footnote passes through unchanged."""
    text = "Plain text with nothing special.\nSecond line.\n"
    assert refine_text(text) == text
