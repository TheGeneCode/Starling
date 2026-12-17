"""
What `read` would bill, computed without Google: text preparation, chunking and usage totals.

`read` synthesizes exactly the text `prepare_text` returns, so `plan_dry_run`'s counts are the
bill. Importing this module must never import `google` or `starling.reader`: capture shows the
queue's cost from here, and the Google stack costs one to two seconds of capture startup.
`tests/test_cli.py` guards that from a clean subprocess.
"""

from __future__ import annotations

import contextlib
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, localcontext
from typing import TYPE_CHECKING, Final

from num2words import num2words

from starling.pronunciations import EMPTY_GUIDE

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from starling.config import StarlingConfig
    from starling.pronunciations import PronunciationGuide

# The percentage `usage`, `read` and `capture` print assumes this monthly allowance -- right
# for the default Chirp 3: HD voices (README "What It Costs", checked 10 December 2026).
# FUTURE-IDEAS item 1 replaces it with a per-family allowance.
FREE_TIER_CHARACTERS: Final = 1_000_000

OPEN_QUOTE: Final = "“"
CLOSE_QUOTE: Final = "”"

# Short-scale words a listener knows, smallest first. Currency is re-expressed in the
# largest one that fits, so the voice never says "thousand billion".
SCALE_EXPONENTS: Final = {
    "million": 6,
    "billion": 9,
    "trillion": 12,
    "quadrillion": 15,
    "quintillion": 18,
    "sextillion": 21,
    "septillion": 24,
    "octillion": 27,
    "nonillion": 30,
    "decillion": 33,
}
SCALED_CURRENCY_RE: Final = re.compile(
    r"\$(\d+(?:,\d{3})*(?:\.\d+)?)\s+(" + "|".join(SCALE_EXPONENTS) + r")\b",
    flags=re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class DryRunEntry:
    """What `--dry-run` reports for one input file."""

    path: Path
    output_path: Path
    char_count: int
    chunk_count: int
    output_exists: bool


def remove_citations(text: str) -> str:
    # Remove traditional citations (e.g., (Author, 2020))
    citations_regex = r"\([^\)]+(?:,\s*\d{4}(?:[a-zA-Z]?)?(?:,\s*p\.\s*\d+)?)+\)"
    text = re.sub(citations_regex, "", text)
    # Remove footnote markers (e.g., [1], [2])
    footnotes_regex = r"\[\d+\]"
    return re.sub(footnotes_regex, "", text)


def scale_currency(match: re.Match[str]) -> str:
    """
    Re-express "$<amount> <scale word>" with the largest scale word that fits.

    "$1,300 million" -> "1.3 billion dollars"; "$3 trillion" -> "3 trillion dollars".
    Amounts past the largest word stay in it ("1000 decillion dollars"). Decimal, not
    float, so no amount overflows to "inf" or picks up binary rounding noise.
    """
    digits = match.group(1).replace(",", "")
    scales = [("", 0), *SCALE_EXPONENTS.items()]
    # Room for every digit, the widest shift and the tenths place: only quantize rounds.
    with localcontext(prec=len(digits) + max(SCALE_EXPONENTS.values()) + 1):
        total = Decimal(digits).scaleb(SCALE_EXPONENTS[match.group(2).lower()])
        index = max(i for i, (_, exp) in enumerate(scales) if i == 0 or total >= 10**exp)
        rounded = total.scaleb(-scales[index][1]).quantize(Decimal("0.1"))
        # Rounding can carry 999.96 billion to 1000.0; say "1 trillion" instead.
        if 0 < index < len(scales) - 1 and rounded >= 1000:
            index += 1
            rounded = total.scaleb(-scales[index][1]).quantize(Decimal("0.1"))
    val_fmt = f"{rounded:f}".removesuffix(".0")
    return " ".join(part for part in (val_fmt, scales[index][0], "dollars") if part)


def convert_numbers_to_words(text: str) -> str:
    """Convert numbers to words in the text, handling currency scaling and formatting."""
    # 1. Currency with a scale word: $1,300 million -> 1.3 billion dollars
    text = SCALED_CURRENCY_RE.sub(scale_currency, text)

    # 2. Handle simple currency ($1,234.56 -> one thousand... dollars and fifty-six cents)
    def currency_to_words(match: re.Match[str]) -> str:
        val_str = match.group(1).replace(",", "")
        try:
            val = float(val_str)
            words = num2words(val, to="currency", currency="USD")
            # Remove ", zero cents" if present
            words = words.removesuffix(", zero cents")
            return words.replace(",", "")  # Remove commas in words
        except Exception:
            return match.group(0)

    # Regex for $X (where X has at least one comma)
    text = re.sub(r"\$(\d{1,3}(?:,\d{3})+(?:\.\d+)?)", currency_to_words, text)

    # 3. Handle plain numbers with commas (1,234 -> one thousand...)
    def number_to_words(match: re.Match[str]) -> str:
        val_str = match.group(0).replace(",", "")
        try:
            val = int(val_str)  # num2words handles ints best for cardinal
            return num2words(val).replace(",", "")
        except Exception:
            try:
                val = float(val_str)
                return num2words(val).replace(",", "")
            except Exception:
                return match.group(0)

    # Regex for X,XXX... (at least one comma)
    return re.sub(
        r"(?<![\$\d])\d{1,3}(?:,\d{3})+(?:\.\d+)?(?![\d])",
        number_to_words,
        text,
    )


def prepare_text(raw: str, guide: PronunciationGuide = EMPTY_GUIDE) -> str:
    """
    Turn an article's raw text into exactly what `read` synthesizes and bills.

    The guide runs before number conversion so its keys match the article as written.
    `process_file` and `plan_dry_run` both call this, so a dry run's count is the bill.
    """
    return convert_numbers_to_words(guide.apply(remove_citations(raw)))


def get_monthly_total(usage_log_path: Path) -> dict:
    """
    Parse the usage log and return character count and details for current month.

    Args:
        usage_log_path: The usage log to read; a missing file counts as zero.

    Returns:
        dict: Contains 'total_chars', 'current_month', 'entries' (list of log entries)
    """
    current_date = datetime.now(tz=UTC)
    current_month = current_date.strftime("%Y-%m")

    total_chars = 0
    entries = []

    if usage_log_path.exists():
        with usage_log_path.open() as f:
            for line in f:
                if current_month in line:
                    entries.append(line.strip())
                    # Prefer parsing the explicit 'monthly total' field (running total)
                    m = re.search(r"monthly total:\s*([\d,]+)", line, re.IGNORECASE)
                    if m:
                        with contextlib.suppress(ValueError):
                            total_chars = int(m.group(1).replace(",", ""))

    return {
        "total_chars": total_chars,
        "current_month": current_month,
        "entries": entries,
    }


def format_monthly_total(monthly: dict) -> str:
    """
    Render the month-to-date usage line that `read` prints before every file.

    `usage` prints this exact string, so the two commands can never disagree.
    """
    return (
        f"[{monthly['current_month']}] Total characters logged this month: "
        f"{monthly['total_chars']:,} | {monthly['total_chars'] / FREE_TIER_CHARACTERS:.0%}"
    )


def ends_inside_quotation(text: str, *, inside: bool = False) -> bool:
    """
    Return whether `text` ends between a “ and its ”, given the state it started in.

    Curly quotes only: a straight " cannot say whether it opens or closes, and an inch
    mark would flip the state. A “ with no ” before the next “ (a quotation continued
    into the next paragraph, news style) stays open until a ” arrives.
    """
    last_open = text.rfind(OPEN_QUOTE)
    last_close = text.rfind(CLOSE_QUOTE)
    if last_open == last_close:  # both -1: no curly quote at all
        return inside
    return last_open > last_close


def group_sentences_by_quotation(sentences: Sequence[str]) -> list[list[str]]:
    """
    Group consecutive sentences so no group ends inside a quotation.

    Chirp 3 HD, sent a chunk that ends in an unclosed “, can read a quoted phrase as
    "quote quote quote..." instead of its words (backlog #10), so chunk boundaries
    go only between groups.
    """
    groups: list[list[str]] = []
    current: list[str] = []
    inside = False
    for sentence in sentences:
        current.append(sentence)
        inside = ends_inside_quotation(sentence, inside=inside)
        if not inside:
            groups.append(current)
            current = []
    if current:
        groups.append(current)
    return groups


def split_text_into_chunks(text: str, max_bytes: int = 4500) -> list[str]:
    """
    Split text into chunks that don't exceed max_bytes when encoded as UTF-8.

    Splits at sentence boundaries outside quotations. A quotation that alone exceeds
    max_bytes falls back to its sentence boundaries.

    Args:
        text: The text to split
        max_bytes: Maximum byte size per chunk (default 4500, safe for 5000 limit)

    Returns:
        List of text chunks
    """
    chunks = []
    current_chunk = ""

    # Split by sentences (period, exclamation, question mark)
    sentences = re.split(r"(?<=[.!?])\s+", text)
    pieces: list[str] = []
    for group in group_sentences_by_quotation(sentences):
        joined = " ".join(group)
        # Fits alone, trailing space included; otherwise fall back to its sentences.
        pieces.extend([joined] if len(joined.encode("utf-8")) < max_bytes else group)

    for sentence in pieces:
        test_chunk = current_chunk + sentence + " "
        if len(test_chunk.encode("utf-8")) <= max_bytes:
            current_chunk = test_chunk
        else:
            if current_chunk:
                chunks.append(current_chunk.strip())
            current_chunk = sentence + " "

    if current_chunk:
        chunks.append(current_chunk.strip())

    return chunks


def plan_dry_run(
    input_paths: Sequence[Path],
    config: StarlingConfig,
    *,
    guide: PronunciationGuide = EMPTY_GUIDE,
) -> list[DryRunEntry]:
    """Measure every input file the way `read` would bill it, without calling the API."""
    entries: list[DryRunEntry] = []
    for path in input_paths:
        try:
            text = prepare_text(path.read_text(encoding="utf8"), guide)
        except OSError as e:
            print(f"File error while processing {path}: {e!s}")
            continue
        output_path = config.output_dir / f"{path.stem}.wav"
        entries.append(
            DryRunEntry(
                path=path,
                output_path=output_path,
                char_count=len(text),
                chunk_count=len(split_text_into_chunks(text)),
                output_exists=output_path.exists(),
            ),
        )
    return entries
