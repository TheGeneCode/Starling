"""
Behavioral tests for starling.reader's pure/testable helper functions.

test_package.py only checks that these helpers exist and are callable
(``test_reader_exposes_pure_helpers``); this module exercises their actual
behavior, including boundary conditions around WAV framing, usage logging and
the default usage-log path. Text preparation, chunking and usage-log parsing
live in starling.billing and are tested in test_billing.py.
"""

from __future__ import annotations

import io
import threading
import wave
from typing import TYPE_CHECKING

import pytest
from genekit.logging import dedicated_file_logger

from starling import reader

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


# ---------------------------------------------------------------------------
# wav_pcm_frames
# ---------------------------------------------------------------------------


def test_wav_pcm_frames_strips_header(wav_chunk: Callable[..., bytes]) -> None:
    """Test that a whole WAV file is reduced to exactly its PCM frames."""
    frames = b"\x01\x00\x02\x00"
    assert reader.wav_pcm_frames(wav_chunk(frames), sample_rate=24000) == frames


def test_wav_pcm_frames_passes_raw_pcm_through() -> None:
    """Test that bytes without a RIFF header are treated as raw PCM and returned unchanged."""
    raw = b"\x01\x00\x02\x00"
    assert reader.wav_pcm_frames(raw, sample_rate=24000) == raw


def test_wav_pcm_frames_empty_bytes() -> None:
    """Test that empty input is not RIFF, so it passes through without raising."""
    assert reader.wav_pcm_frames(b"", sample_rate=24000) == b""


def test_wav_pcm_frames_zero_frame_wav(wav_chunk: Callable[..., bytes]) -> None:
    """Test that a structurally valid WAV with no frames yields empty PCM."""
    assert reader.wav_pcm_frames(wav_chunk(b""), sample_rate=24000) == b""


def test_wav_pcm_frames_rejects_sample_rate_mismatch(wav_chunk: Callable[..., bytes]) -> None:
    """Test that a chunk at a different rate than requested raises rather than playing off-pitch."""
    chunk = wav_chunk(b"\x00\x00", sample_rate=16000)
    with pytest.raises(ValueError, match="16000 Hz"):
        reader.wav_pcm_frames(chunk, sample_rate=24000)


def test_wav_pcm_frames_rejects_stereo(wav_chunk: Callable[..., bytes]) -> None:
    """Test that a non-mono chunk raises, since combine_audio_chunks writes mono."""
    chunk = wav_chunk(b"\x00\x00\x00\x00", channels=2)
    with pytest.raises(ValueError, match="2 channel"):
        reader.wav_pcm_frames(chunk, sample_rate=24000)


def test_wav_pcm_frames_rejects_non_16_bit_width(wav_chunk: Callable[..., bytes]) -> None:
    """Test that a non-16-bit chunk raises, since combine_audio_chunks writes 16-bit."""
    chunk = wav_chunk(b"\x00\x00", sampwidth=1)
    with pytest.raises(ValueError, match="8-bit"):
        reader.wav_pcm_frames(chunk, sample_rate=24000)


# ---------------------------------------------------------------------------
# combine_audio_chunks
# ---------------------------------------------------------------------------


def test_combine_audio_chunks_empty_list_produces_valid_zero_frame_wav() -> None:
    """Test that an empty chunk list still produces a structurally valid WAV file."""
    wav_bytes = reader.combine_audio_chunks([], sample_rate=16000)
    with wave.open(io.BytesIO(wav_bytes), "rb") as wav_file:
        assert wav_file.getnchannels() == 1
        assert wav_file.getsampwidth() == 2
        assert wav_file.getframerate() == 16000
        assert wav_file.getnframes() == 0


def test_combine_audio_chunks_concatenates_in_order() -> None:
    """Test that multiple chunks are concatenated in the given order, not reordered."""
    chunk_a = b"\x01\x00\x02\x00"
    chunk_b = b"\x03\x00\x04\x00"
    wav_bytes = reader.combine_audio_chunks([chunk_a, chunk_b])
    with wave.open(io.BytesIO(wav_bytes), "rb") as wav_file:
        assert wav_file.getnframes() == 4
        assert wav_file.readframes(4) == chunk_a + chunk_b


def test_combine_audio_chunks_default_sample_rate() -> None:
    """Test that the default sample rate (24000 Hz) is applied when not overridden."""
    wav_bytes = reader.combine_audio_chunks([b"\x00\x00"])
    with wave.open(io.BytesIO(wav_bytes), "rb") as wav_file:
        assert wav_file.getframerate() == 24000


def test_combine_audio_chunks_single_chunk() -> None:
    """Test the boundary of exactly one chunk (not zero, not many)."""
    chunk = b"\x05\x00\x06\x00\x07\x00"
    wav_bytes = reader.combine_audio_chunks([chunk])
    with wave.open(io.BytesIO(wav_bytes), "rb") as wav_file:
        assert wav_file.getnframes() == 3
        assert wav_file.readframes(3) == chunk


# ---------------------------------------------------------------------------
# get_monthly_total: reader's USAGE_LOG_PATH default (parsing is in test_billing.py)
# ---------------------------------------------------------------------------


def test_get_monthly_total_explicit_path_overrides_module_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, current_month: str
) -> None:
    """
    Test that an explicit usage_log_path argument is read instead of USAGE_LOG_PATH.

    The module attribute is pointed at a log claiming a large running total; the
    explicit argument points at a different (empty) log. If the explicit
    argument were ignored, this would incorrectly report the module-default log's
    total instead of zero.
    """
    module_default_path = tmp_path / "module_default.log"
    module_default_path.write_text(
        f"{current_month}-01 | old.txt | voice: v1 | characters: 9,999 | monthly total: 9,999\n",
        encoding="utf-8",
    )
    explicit_path = tmp_path / "explicit.log"
    monkeypatch.setattr(reader, "USAGE_LOG_PATH", module_default_path)

    result = reader.get_monthly_total(usage_log_path=explicit_path)

    assert result["total_chars"] == 0
    assert result["entries"] == []


def test_get_monthly_total_resolves_module_attr_at_call_time_not_import_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, current_month: str
) -> None:
    """
    Test that USAGE_LOG_PATH is read fresh on every call, not frozen at import.

    This is the specific regression the Phase 2a handoff calls out: resolving the
    default *inside* the function body (rather than as
    ``usage_log_path: Path = USAGE_LOG_PATH`` in the signature) means two calls in
    the same process, with the module attribute changed in between, must each see
    the value current at call time.
    """
    first_log = tmp_path / "first.log"
    first_log.write_text(
        f"{current_month}-01 | a.txt | voice: v1 | characters: 100 | monthly total: 100\n",
        encoding="utf-8",
    )
    second_log = tmp_path / "second.log"
    second_log.write_text(
        f"{current_month}-01 | b.txt | voice: v1 | characters: 200 | monthly total: 200\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(reader, "USAGE_LOG_PATH", first_log)
    first_result = reader.get_monthly_total()

    monkeypatch.setattr(reader, "USAGE_LOG_PATH", second_log)
    second_result = reader.get_monthly_total()

    assert first_result["total_chars"] == 100
    assert second_result["total_chars"] == 200


# ---------------------------------------------------------------------------
# log_usage
# ---------------------------------------------------------------------------


def test_log_usage_first_entry_running_total_equals_char_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, isolated_logging: None
) -> None:
    """Test that the running total on the first-ever log entry equals char_count."""
    log_path = tmp_path / "usage.log"
    monkeypatch.setattr(reader, "USAGE_LOG_PATH", log_path)
    logger = dedicated_file_logger(
        "starling_test_log_usage_first",
        log_path,
        fmt="%(message)s",
    )

    reader.log_usage(logger, "file1.txt", "voice-a", 1234)

    content = log_path.read_text(encoding="utf-8")
    assert "file1.txt | voice: voice-a | characters: 1,234 | monthly total: 1,234" in content


def test_log_usage_accumulates_onto_existing_monthly_total(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, isolated_logging: None, current_month: str
) -> None:
    """Test that running total adds char_count on top of the prior monthly total."""
    log_path = tmp_path / "usage.log"
    log_path.write_text(
        f"{current_month}-01 | file1.txt | voice: v1 | characters: 1,000 | monthly total: 1,000\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(reader, "USAGE_LOG_PATH", log_path)
    logger = dedicated_file_logger(
        "starling_test_log_usage_accumulate",
        log_path,
        fmt="%(message)s",
    )

    reader.log_usage(logger, "file2.txt", "voice-b", 500)

    lines = log_path.read_text(encoding="utf-8").splitlines()
    assert lines[-1].endswith("file2.txt | voice: voice-b | characters: 500 | monthly total: 1,500")


# ---------------------------------------------------------------------------
# initialize_usage_logger
# ---------------------------------------------------------------------------


def test_initialize_usage_logger_writes_to_usage_log_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, isolated_logging: None
) -> None:
    """Test that initialize_usage_logger's logger writes to USAGE_LOG_PATH."""
    log_path = tmp_path / "tts_usage.log"
    monkeypatch.setattr(reader, "USAGE_LOG_PATH", log_path)

    usage_logger = reader.initialize_usage_logger()
    usage_logger.info("probe message")
    for handler in usage_logger.handlers:
        handler.flush()

    assert log_path.exists()
    assert "probe message" in log_path.read_text(encoding="utf-8")


def test_initialize_usage_logger_explicit_path_overrides_module_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, isolated_logging: None
) -> None:
    """
    Test that an explicit usage_log_path argument wins over USAGE_LOG_PATH.

    Phase 2a resolves the parameter default *inside* the function body
    (``path = usage_log_path if usage_log_path is not None else USAGE_LOG_PATH``)
    rather than as a frozen default argument, specifically so this call-site
    override still works. Point the module attribute at one file and pass a
    different path explicitly; only the explicit path should receive the write.
    """
    module_default_path = tmp_path / "module_default.log"
    explicit_path = tmp_path / "explicit_override.log"
    monkeypatch.setattr(reader, "USAGE_LOG_PATH", module_default_path)

    usage_logger = reader.initialize_usage_logger(usage_log_path=explicit_path)
    usage_logger.info("goes to explicit path")
    for handler in usage_logger.handlers:
        handler.flush()

    assert explicit_path.exists()
    assert "goes to explicit path" in explicit_path.read_text(encoding="utf-8")
    assert not module_default_path.exists()


# ---------------------------------------------------------------------------
# spinner
# ---------------------------------------------------------------------------


def test_spinner_stops_promptly_when_event_is_cleared() -> None:
    """Test that spinner's thread terminates once the Event is cleared (no hang)."""
    should_spin = threading.Event()
    should_spin.set()
    thread = threading.Thread(target=reader.spinner, args=(should_spin,))
    thread.start()
    should_spin.clear()
    thread.join(timeout=2)
    assert not thread.is_alive()


def test_spinner_never_starts_when_event_not_set() -> None:
    """Test the boundary where the Event is already clear before the thread runs."""
    should_spin = threading.Event()
    thread = threading.Thread(target=reader.spinner, args=(should_spin,))
    thread.start()
    thread.join(timeout=2)
    assert not thread.is_alive()


# ---------------------------------------------------------------------------
# confirm_synthesis
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "answer",
    [
        pytest.param("y", id="lowercase_y"),
        pytest.param("Y", id="uppercase_y"),
    ],
)
def test_confirm_synthesis_accepts_y_any_case(answer: str) -> None:
    """Test that confirm_synthesis returns True for exactly 'y' or 'Y'."""
    assert reader.confirm_synthesis(prompt=lambda _: answer) is True


@pytest.mark.parametrize(
    "answer",
    [
        pytest.param("", id="empty_string"),
        pytest.param("n", id="lowercase_n"),
        pytest.param("no", id="no"),
        pytest.param("yes", id="yes_not_y"),
        pytest.param(" y", id="y_with_leading_space"),
        pytest.param("y ", id="y_with_trailing_space"),
    ],
)
def test_confirm_synthesis_rejects_empty_and_other(answer: str) -> None:
    """Test that confirm_synthesis returns False for anything other than exact 'y' or 'Y'."""
    assert reader.confirm_synthesis(prompt=lambda _: answer) is False


def test_confirm_synthesis_prompt_text_is_stable() -> None:
    """Test that the prompt text sent to the user matches the documented wording exactly."""
    captured: list[str] = []

    def _capture(message: str) -> str:
        captured.append(message)
        return "y"

    reader.confirm_synthesis(prompt=_capture)

    assert captured == ["Proceed with synthesis? (y/n): "]


def test_confirm_synthesis_propagates_prompt_exception() -> None:
    """
    Test that an exception from the prompt callable (e.g. EOFError from closed stdin) propagates.

    confirm_synthesis does not wrap the prompt call in a try/except, so a prompt source
    that cannot read (a closed stdin, piped-empty input under `-y`-less automation) must
    raise straight through rather than being silently treated as a decline.
    """

    def _raise(_message: str) -> str:
        raise EOFError

    with pytest.raises(EOFError):
        reader.confirm_synthesis(prompt=_raise)
