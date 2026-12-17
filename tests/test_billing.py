"""
Behavioral tests for starling.billing: what `read` would bill, computed without Google.

Text preparation, chunking and the usage-log total. `read` and capture's queue summary both
count with these, so a count here is the bill.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from num2words import num2words

from starling import billing
from starling.pronunciations import PronunciationGuide

if TYPE_CHECKING:
    from pathlib import Path

    from starling.config import StarlingConfig

_SCOTUS_GUIDE = PronunciationGuide.from_mapping({"SCOTUS": "Scotus"})


# ---------------------------------------------------------------------------
# remove_citations
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param(
            "A claim (Smith, 2020) and another (Jones, 2019, p. 12).",
            "A claim  and another .",
            id="traditional_and_page_number_citations",
        ),
        pytest.param(
            "(Smith & Jones, 2020a) test",
            " test",
            id="letter_suffixed_year",
        ),
        pytest.param(
            "Footnote here[1] and [22] more.",
            "Footnote here and  more.",
            id="footnote_markers",
        ),
        pytest.param(
            "(see figure 1) shows results.",
            "(see figure 1) shows results.",
            id="non_citation_parens_preserved",
        ),
        pytest.param(
            "(2020) alone.",
            "(2020) alone.",
            id="year_only_parens_not_removed",
        ),
        pytest.param("", "", id="empty_string"),
        pytest.param("No citations here at all.", "No citations here at all.", id="no_match_noop"),
    ],
)
def test_remove_citations(text: str, expected: str) -> None:
    """Test remove_citations against traditional citations, footnotes, and near-misses."""
    assert billing.remove_citations(text) == expected


# ---------------------------------------------------------------------------
# convert_numbers_to_words
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param("$1,300 million", "1.3 billion dollars", id="million_rescaled_to_billion"),
        pytest.param(
            "$1,300 MILLION",
            "1.3 billion dollars",
            id="unit_matching_is_case_insensitive",
        ),
        pytest.param(
            "$1 million",
            "1 million dollars",
            id="boundary_exactly_one_million_no_comma",
        ),
        pytest.param(
            "$1,234.56",
            "one thousand two hundred and thirty-four dollars fifty-six cents",
            id="currency_with_cents",
        ),
        pytest.param("$1,000,000", "one million dollars", id="plain_currency_with_commas"),
        pytest.param(
            "1,234",
            "one thousand two hundred and thirty-four",
            id="plain_number_with_comma_no_dollar_sign",
        ),
        pytest.param("42", "42", id="number_without_comma_is_untouched"),
        pytest.param("$0.99", "$0.99", id="currency_without_comma_group_is_untouched"),
        pytest.param(
            "-1,234",
            "-one thousand two hundred and thirty-four",
            id="minus_sign_preserved_outside_the_match",
        ),
    ],
)
def test_convert_numbers_to_words(text: str, expected: str) -> None:
    """Test convert_numbers_to_words across currency scaling, plain numbers, and no-ops."""
    assert billing.convert_numbers_to_words(text) == expected


def test_convert_numbers_to_words_decimal_value_stays_in_million_branch() -> None:
    """Test a non-integer scaled value that stays under 1e9 (nominal million branch)."""
    result = billing.convert_numbers_to_words("$2.5 million")
    assert result == "2.5 million dollars"


def test_convert_numbers_to_words_million_scaled_just_under_billion_threshold() -> None:
    """Test a large-but-still-billion-range scaled value, just below the trillion defect."""
    result = billing.convert_numbers_to_words("$500,000 million")
    assert result == "500 billion dollars"


def test_convert_numbers_to_words_sub_one_million_value_has_no_scale_word() -> None:
    """A "million" amount scaled below 1e6 drops the scale word without leaving a double space."""
    assert billing.convert_numbers_to_words("$0.5 million") == "500000 dollars"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param("$3 trillion", "3 trillion dollars", id="trillion_stays_trillion"),
        pytest.param("$1,300,000 million", "1.3 trillion dollars", id="million_up_to_trillion"),
        pytest.param(
            "$999,999 million",
            "1 trillion dollars",
            id="rounding_carry_to_1000_moves_up_a_word",
        ),
        pytest.param("$999.94 billion", "999.9 billion dollars", id="just_below_carry_stays"),
        pytest.param("$2.5 quadrillion", "2.5 quadrillion dollars", id="quadrillion"),
        pytest.param("$1,000 quadrillion", "1 quintillion dollars", id="up_to_quintillion"),
        pytest.param("$7 sextillion", "7 sextillion dollars", id="sextillion"),
        pytest.param("$1,000 sextillion", "1 septillion dollars", id="up_to_septillion"),
        pytest.param("$4 octillion", "4 octillion dollars", id="octillion"),
        pytest.param("$1,000 octillion", "1 nonillion dollars", id="up_to_nonillion"),
        pytest.param("$1,000 nonillion", "1 decillion dollars", id="up_to_decillion"),
        pytest.param(
            "$1,000 decillion",
            "1000 decillion dollars",
            id="past_largest_word_stays_in_decillion",
        ),
    ],
)
def test_convert_numbers_to_words_uses_largest_fitting_scale_word(
    text: str,
    expected: str,
) -> None:
    """Currency is re-expressed in the largest scale word that fits, never "thousand billion"."""
    assert billing.convert_numbers_to_words(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param("$1.25 million", "1.2 million dollars", id="tie_rounds_to_even_down"),
        pytest.param("$1.35 million", "1.4 million dollars", id="tie_rounds_to_even_up"),
        pytest.param("$999.95 billion", "1 trillion dollars", id="tie_carry_moves_up_a_word"),
    ],
)
def test_convert_numbers_to_words_exact_tie_rounds_half_even_before_carry_check(
    text: str,
    expected: str,
) -> None:
    """An exact x.x5 tie quantizes half-even, and a tie that reaches 1000.0 still carries up."""
    assert billing.convert_numbers_to_words(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param(
            "$0.0000001 decillion",
            "100 septillion dollars",
            id="tiny_fraction_of_top_word_drops_to_lower_word",
        ),
        pytest.param(
            "$1.23456789 trillion",
            "1.2 trillion dollars",
            id="many_fractional_digits_round_to_tenths",
        ),
        pytest.param(
            "$1." + "9" * 200 + " billion",
            "2 billion dollars",
            id="two_hundred_fractional_digits_do_not_raise",
        ),
    ],
)
def test_convert_numbers_to_words_long_fractional_amounts_stay_exact(
    text: str,
    expected: str,
) -> None:
    """Fractional digits never trip a Decimal precision error or float noise in the output."""
    assert billing.convert_numbers_to_words(text) == expected


def test_convert_numbers_to_words_multiple_scaled_amounts_each_pick_their_own_word() -> None:
    """Every scaled amount in a sentence is rescaled independently, in any letter case."""
    text = "Aid of $1,300 MILLION and $2 Trillion, not $0.5 million."
    assert billing.convert_numbers_to_words(text) == (
        "Aid of 1.3 billion dollars and 2 trillion dollars, not 500000 dollars."
    )


def test_convert_numbers_to_words_reported_trillion_sentence() -> None:
    """The sentence from the reported article reads "3 trillion", not "3000 billion"."""
    text = "increase the federal deficit by more than $3 trillion in its first decade."
    assert billing.convert_numbers_to_words(text) == (
        "increase the federal deficit by more than 3 trillion dollars in its first decade."
    )


def test_convert_numbers_to_words_scale_word_must_be_whole_word() -> None:
    """A scale word that is only a prefix of a longer word is not a currency scale."""
    text = "$3 millionaires"
    assert billing.convert_numbers_to_words(text) == text


def test_convert_numbers_to_words_malformed_value_falls_back_to_original() -> None:
    """Test that text with no comma-grouped numbers passes through unmodified."""
    text = "The year 2020 had 42 events."
    assert billing.convert_numbers_to_words(text) == text


def test_convert_numbers_to_words_bare_dollar_sign_with_no_digits() -> None:
    """Test that a bare '$' with no digit group is left untouched by every regex branch."""
    text = "Costs $ and more $ signs."
    assert billing.convert_numbers_to_words(text) == text


def test_convert_numbers_to_words_text_with_no_numbers_at_all() -> None:
    """Test that text with no numerals passes through unchanged."""
    text = "No numerals here whatsoever."
    assert billing.convert_numbers_to_words(text) == text


def test_convert_numbers_to_words_decimal_currency_with_commas() -> None:
    """Test decimal currency against num2words directly, not a hard-coded locale string."""
    expected = num2words(1234.56, to="currency", currency="USD")
    expected = expected.removesuffix(", zero cents").replace(",", "")
    assert billing.convert_numbers_to_words("$1,234.56") == expected


def test_currency_to_words_falls_back_when_num2words_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test that currency_to_words returns the original match when num2words raises."""

    def raiser(*args: Any, **kwargs: Any) -> None:
        raise ValueError("boom")

    monkeypatch.setattr(billing, "num2words", raiser)
    assert billing.convert_numbers_to_words("$1,000") == "$1,000"


def test_number_to_words_falls_back_when_num2words_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test that number_to_words returns the original match when num2words raises."""

    def raiser(*args: Any, **kwargs: Any) -> None:
        raise ValueError("boom")

    monkeypatch.setattr(billing, "num2words", raiser)
    assert billing.convert_numbers_to_words("1,000 people") == "1,000 people"


def test_convert_numbers_to_words_astronomical_amount_does_not_overflow_to_inf() -> None:
    """An amount far past decillion stays a finite digit string in decillions, never "inf"."""
    result = billing.convert_numbers_to_words("$" + "9" * 320 + " decillion")
    assert result == "9" * 320 + " decillion dollars"


def test_convert_numbers_to_words_unicode_digits_are_converted_without_raising() -> None:
    r"""
    Test that non-ASCII Unicode decimal digits (regex ``\d``) do not crash conversion.

    Python's ``\\d`` matches every Unicode ``Nd``-category digit, not just ASCII
    0-9, and both ``int()`` and ``float()`` parse them. A plain-number match built
    entirely from Arabic-Indic digits must still convert cleanly instead of hitting
    an unhandled exception in ``number_to_words``.
    """
    result = billing.convert_numbers_to_words("٢٣٤,٥٦٧")
    assert result == "two hundred and thirty-four thousand five hundred and sixty-seven"


def test_convert_numbers_to_words_then_chunking_crosses_byte_boundary_after_expansion() -> None:
    """
    Test the byte-vs-character combination boundary the handoff calls out.

    Two short sentences whose *raw* digit form fits in a single 60-byte chunk
    expand, once spelled out as words, to a byte length that no longer fits —
    ``split_text_into_chunks`` must see 2 chunks for the converted text even
    though the untouched raw text would only ever need 1. This pins the
    invariant that chunk counting always runs on the post-conversion text
    (matching how ``plan_dry_run`` and ``process_file`` compose the two calls),
    not on the original digits.
    """
    raw = "There are 1,234 reasons. There are 5,678 more reasons."
    converted = billing.convert_numbers_to_words(billing.remove_citations(raw))

    raw_chunks = billing.split_text_into_chunks(raw, max_bytes=60)
    converted_chunks = billing.split_text_into_chunks(converted, max_bytes=60)

    assert len(raw_chunks) == 1
    assert len(converted_chunks) == 2


# ---------------------------------------------------------------------------
# split_text_into_chunks
# ---------------------------------------------------------------------------


def test_split_text_into_chunks_single_short_sentence_stays_one_chunk() -> None:
    """Test that text under the byte budget produces a single chunk."""
    assert billing.split_text_into_chunks("Short sentence.") == ["Short sentence."]


def test_split_text_into_chunks_empty_string_returns_single_empty_chunk() -> None:
    """
    Pin the current (surprising) behavior for empty input.

    ``re.split`` on an empty string yields ``['']``, and the trailing-chunk
    flush appends ``"".strip()`` unconditionally, so the function returns
    ``['']`` rather than ``[]``. A caller that naively iterates chunks and
    calls the TTS API per chunk would send one empty-string request.
    """
    assert billing.split_text_into_chunks("") == [""]


def test_split_text_into_chunks_splits_at_sentence_boundaries() -> None:
    """Test that chunks are grouped by whole sentences up to the byte budget."""
    result = billing.split_text_into_chunks("One. Two. Three. Four.", max_bytes=10)
    assert result == ["One. Two.", "Three.", "Four."]
    for chunk in result:
        assert len(chunk.encode("utf-8")) <= 10


def test_split_text_into_chunks_oversized_single_sentence_exceeds_max_bytes() -> None:
    """
    Document a boundary defect: a lone sentence larger than max_bytes is never split.

    The function only ever appends a *complete* sentence to ``current_chunk``
    and never checks that append against ``max_bytes`` before accepting it as
    the new current chunk when the existing chunk was empty. A single run-on
    sentence therefore produces a chunk far in excess of the configured byte
    budget instead of being sub-split.
    """
    oversized_sentence = "A" * 5000 + "."
    result = billing.split_text_into_chunks(oversized_sentence, max_bytes=100)
    assert len(result) == 1
    assert len(result[0].encode("utf-8")) == 5001
    assert len(result[0].encode("utf-8")) > 100


def test_split_text_into_chunks_unicode_byte_length_not_char_length() -> None:
    """
    Test that the byte budget is enforced on UTF-8 bytes, not code points.

    A 251-character string of multi-byte "café " repeats encodes to 301
    bytes, so a char-length-based implementation would wrongly consider it
    within a 100-byte budget while the byte-based one (correctly) does not
    split it, since it's a single "sentence" — same oversized-sentence
    limitation as above, surfaced through unicode.
    """
    text = ("café " * 50) + "."
    result = billing.split_text_into_chunks(text, max_bytes=100)
    assert len(result) == 1
    assert len(result[0].encode("utf-8")) == 301


def test_split_text_into_chunks_default_max_bytes() -> None:
    """Test the default max_bytes=4500 boundary is honored when not overridden."""
    result = billing.split_text_into_chunks("Short sentence.")
    assert len(result[0].encode("utf-8")) <= 4500


def test_split_text_into_chunks_never_ends_a_chunk_inside_a_quotation() -> None:
    """
    A chunk boundary must not fall between a quotation's “ and ”.

    Chirp 3 HD, given a chunk ending in an unclosed “, reliably reads a nearby quoted
    phrase as "quote quote quote..." (backlog #10). The size-only split put the
    boundary after "chance." here, inside the quotation.
    """
    quotation = "The work is a “rare chance. If lost, it may not return,” the report says."
    text = f"Lead. {quotation} Tail."
    # Exactly room for the quotation plus the packer's trailing space.
    result = billing.split_text_into_chunks(text, max_bytes=len(quotation.encode("utf-8")) + 1)
    assert result == ["Lead.", quotation, "Tail."]


def test_split_text_into_chunks_keeps_a_continued_quotation_together() -> None:
    """
    A quotation continued into the next paragraph (no ” before the new “) is one passage.

    News style leaves the first paragraph unclosed and reopens the next with “; the
    passage only ends at the ”.
    """
    passage = "“It was rejected. The vote was clear. “No one backed it,” she said."
    text = "Lead. " + passage.replace("clear. ", "clear.\n\n") + " Done."
    result = billing.split_text_into_chunks(text, max_bytes=len(passage.encode("utf-8")) + 1)
    assert result == ["Lead.", passage, "Done."]


def test_split_text_into_chunks_splits_an_oversized_quotation_at_sentences() -> None:
    """A quotation larger than max_bytes still splits at sentence boundaries, never whole."""
    text = "“One. Two. Three.” Four."
    result = billing.split_text_into_chunks(text, max_bytes=20)
    assert result == ["“One. Two.", "Three.” Four."]


@pytest.mark.parametrize(
    ("headroom", "expected"),
    [
        (1, ["“Aa. Bb.”"]),  # joined + trailing space == max_bytes: fits
        (0, ["“Aa.", "Bb.”"]),  # joined == max_bytes: trailing space can't fit, fall back
    ],
)
def test_split_text_into_chunks_quotation_fit_boundary_is_exclusive(
    headroom: int, expected: list[str]
) -> None:
    """A quotation of exactly max_bytes bytes falls back; one byte smaller stays whole."""
    quotation = "“Aa. Bb.”"
    result = billing.split_text_into_chunks(
        quotation, max_bytes=len(quotation.encode("utf-8")) + headroom
    )
    assert result == expected


def test_split_text_into_chunks_stray_unclosed_quote_falls_back_without_losing_text() -> None:
    """
    A “ with no ” anywhere after it must not swallow the rest of the text into one chunk.

    Everything after the stray opener forms a single group; once that group exceeds
    max_bytes it has to fall back to sentence packing, keeping every chunk in budget
    and the text intact and in order.
    """
    sentences = ["Lead.", "“Open one.", *[f"Body {i}." for i in range(30)]]
    text = " ".join(sentences)
    result = billing.split_text_into_chunks(text, max_bytes=40)
    assert len(result) > 1
    assert all(len(chunk.encode("utf-8")) <= 40 for chunk in result)
    assert " ".join(result) == text


# ---------------------------------------------------------------------------
# prepare_text
# ---------------------------------------------------------------------------


def test_prepare_text_applies_guide_before_numbers() -> None:
    """Test that the guide runs on the article as written, and citations/numbers still convert."""
    result = billing.prepare_text("SCOTUS (Smith, 2020) spent $1,300 million.", _SCOTUS_GUIDE)

    assert "Scotus" in result
    assert "1.3 billion dollars" in result
    assert "SCOTUS" not in result
    assert "Smith" not in result


def test_prepare_text_default_guide_matches_old_pipeline() -> None:
    """Test that, with no guide, prepare_text is exactly the pre-guide pipeline."""
    raw = "A claim (Smith, 2020) with a footnote[1]."

    assert billing.prepare_text(raw) == billing.convert_numbers_to_words(
        billing.remove_citations(raw)
    )


# ---------------------------------------------------------------------------
# get_monthly_total / format_monthly_total
# ---------------------------------------------------------------------------


def test_get_monthly_total_missing_file_returns_zero(tmp_path: Path, current_month: str) -> None:
    """Test that a nonexistent usage log yields a zeroed-out result, not an error."""
    result = billing.get_monthly_total(tmp_path / "does_not_exist.log")
    assert result == {
        "total_chars": 0,
        "current_month": current_month,
        "entries": [],
    }


def test_get_monthly_total_empty_file_returns_zero(tmp_path: Path) -> None:
    """Test that a zero-length usage log yields a zeroed-out result."""
    log_path = tmp_path / "usage.log"
    log_path.write_text("", encoding="utf-8")
    result = billing.get_monthly_total(log_path)
    assert result["total_chars"] == 0
    assert result["entries"] == []


def test_get_monthly_total_ignores_other_months(tmp_path: Path) -> None:
    """Test that lines from a different month are excluded from entries and total."""
    log_path = tmp_path / "usage.log"
    log_path.write_text(
        "1999-01-01 | old.txt | voice: v1 | characters: 500 | monthly total: 500\n",
        encoding="utf-8",
    )
    result = billing.get_monthly_total(log_path)
    assert result["total_chars"] == 0
    assert result["entries"] == []


def test_get_monthly_total_takes_last_matching_running_total(
    tmp_path: Path, current_month: str
) -> None:
    """Test that total_chars reflects the last current-month line's running total."""
    log_path = tmp_path / "usage.log"
    log_path.write_text(
        f"{current_month}-01 | file1.txt | voice: v1 | characters: 1,000 | monthly total: 1,000\n"
        f"{current_month}-02 | file2.txt | voice: v2 | characters: 2,000 | monthly total: 3,000\n",
        encoding="utf-8",
    )
    result = billing.get_monthly_total(log_path)
    assert result["total_chars"] == 3000
    assert len(result["entries"]) == 2


def test_get_monthly_total_malformed_total_field_is_suppressed(
    tmp_path: Path, current_month: str
) -> None:
    """Test that a non-numeric 'monthly total' field is swallowed, not raised."""
    log_path = tmp_path / "usage.log"
    log_path.write_text(
        f"{current_month}-01 | bad.txt | voice: v1 | characters: 1,000 | "
        "monthly total: not-a-number\n",
        encoding="utf-8",
    )
    result = billing.get_monthly_total(log_path)
    assert result["total_chars"] == 0
    assert len(result["entries"]) == 1


def test_format_monthly_total_zero_and_nonzero() -> None:
    """Test the rendered line for a zero total and for a nonzero total's percentage rounding."""
    zero = billing.format_monthly_total({"current_month": "2026-09", "total_chars": 0})
    nonzero = billing.format_monthly_total({"current_month": "2026-09", "total_chars": 850_000})

    assert zero == "[2026-09] Total characters logged this month: 0 | 0%"
    assert nonzero == "[2026-09] Total characters logged this month: 850,000 | 85%"


# ---------------------------------------------------------------------------
# plan_dry_run
# ---------------------------------------------------------------------------


def test_plan_dry_run_empty_file_has_one_chunk_zero_chars(
    tmp_config: StarlingConfig,
) -> None:
    """Test the zero-character boundary in plan_dry_run's measurement."""
    filepath = tmp_config.input_dir / "empty.txt"
    filepath.write_text("", encoding="utf-8")

    entries = billing.plan_dry_run([filepath], tmp_config)

    assert len(entries) == 1
    assert entries[0].char_count == 0
    assert entries[0].chunk_count == 1


def test_plan_dry_run_skips_unreadable_file_but_continues_batch(
    tmp_config: StarlingConfig,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Test that one unreadable file is skipped (printed, not raised) while the rest plan."""
    bad = tmp_config.input_dir / "bad.txt"
    bad.write_text("placeholder", encoding="utf-8")
    good = tmp_config.input_dir / "good.txt"
    good.write_text("Readable content.", encoding="utf-8")

    original_read_text = type(bad).read_text

    def _flaky_read_text(self: Path, *args: Any, **kwargs: Any) -> str:
        if self.name == "bad.txt":
            raise PermissionError("locked")
        return original_read_text(self, *args, **kwargs)

    monkeypatch.setattr(type(bad), "read_text", _flaky_read_text)

    entries = billing.plan_dry_run([bad, good], tmp_config)

    assert [entry.path.name for entry in entries] == ["good.txt"]
    assert "File error while processing" in capsys.readouterr().out


def test_plan_dry_run_number_conversion_error_is_not_caught_as_per_file_error(
    tmp_config: StarlingConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Document an asymmetry: plan_dry_run's per-file guard only catches OSError.

    process_file wraps convert_numbers_to_words in a broad ``except Exception`` so a
    conversion failure there degrades to one skipped file with a printed message
    (see test_process_file_number_conversion_error_is_caught_as_unexpected).
    plan_dry_run's read loop only catches ``OSError`` around the same
    ``convert_numbers_to_words(remove_citations(...))`` composition — a non-OSError
    raised there is *not* a per-file error, it propagates out of plan_dry_run and
    aborts the whole dry-run batch instead of being reported and skipped like every
    other per-file failure mode. This test pins today's actual behavior (propagation)
    so a future fix that closes this gap fails loudly here instead of silently.
    """

    def _raise(_text: str) -> str:
        raise ValueError("boom")

    monkeypatch.setattr(billing, "convert_numbers_to_words", _raise)
    filepath = tmp_config.input_dir / "article.txt"
    filepath.write_text("Hello world.", encoding="utf-8")

    with pytest.raises(ValueError, match="boom"):
        billing.plan_dry_run([filepath], tmp_config)


def test_plan_dry_run_char_count_reflects_number_conversion(
    tmp_config: StarlingConfig,
) -> None:
    """Test that plan_dry_run's char_count is measured after number-to-words conversion."""
    raw = "There are 1,234 reasons."
    filepath = tmp_config.input_dir / "article.txt"
    filepath.write_text(raw, encoding="utf-8")

    entries = billing.plan_dry_run([filepath], tmp_config)

    expected_text = billing.convert_numbers_to_words(billing.remove_citations(raw))
    assert entries[0].char_count == len(expected_text)
    assert entries[0].char_count != len(raw)


def test_plan_dry_run_counts_guide_expansion(tmp_config: StarlingConfig) -> None:
    """Test that the dry-run character count is the length of the guide-substituted text."""
    guide = PronunciationGuide.from_mapping({"SCOTUS": "the Supreme Court"})
    filepath = tmp_config.input_dir / "article.txt"
    filepath.write_text("SCOTUS.", encoding="utf-8")

    entries = billing.plan_dry_run([filepath], tmp_config, guide=guide)

    assert entries[0].char_count == len(billing.prepare_text("SCOTUS.", guide))
    assert entries[0].char_count == len("the Supreme Court.")
