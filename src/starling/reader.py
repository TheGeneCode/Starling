"""
Batch-converts .txt files in the input directory to narrated .wav audio.

Removes citations, converts the text to speech using Google Cloud TTS, and saves the
resulting audio as .wav files in the output directory. Displays a spinner animation
during processing, handles file overwrites with user confirmation, logs errors and
usage, and moves processed files to an archive directory. A run that had failures ends
with a summary listing each failed file and why, and exits 1.
"""

from __future__ import annotations

import contextlib
import io
import itertools
import shutil
import sys
import time
import traceback
import wave
from dataclasses import dataclass
from pathlib import Path
from threading import Event, Thread
from typing import TYPE_CHECKING, Final

from genekit.logging import configure_logging, dedicated_file_logger, get_logger
from google.api_core.exceptions import (
    DeadlineExceeded,
    GoogleAPICallError,
    GoogleAPIError,
    ServiceUnavailable,
)
from google.api_core.retry import Retry, if_exception_type
from google.auth.exceptions import DefaultCredentialsError
from google.cloud import texttospeech

from starling import billing
from starling.billing import (
    DryRunEntry,
    format_monthly_total,
    plan_dry_run,
    prepare_text,
    split_text_into_chunks,
)
from starling.config import (
    ConfigError,
    VoiceMode,
    ensure_directories,
    load_config,
    require_credentials,
)
from starling.pronunciations import EMPTY_GUIDE, load_pronunciations
from starling.voices import (
    UnknownVoiceError,
    fetch_voices,
    model_family,
    pricing_notice,
    select_voice,
    validate_voice_names,
)

if TYPE_CHECKING:
    import logging
    from collections.abc import Callable, Iterator, Sequence

    from starling.config import StarlingConfig
    from starling.pronunciations import PronunciationGuide

CONFIG = load_config()
USAGE_LOG_PATH = CONFIG.usage_log_path
ERROR_LOG_PATH = CONFIG.error_log_path

DEFAULT_SAMPLE_RATE_HERTZ: Final = 24000
WAV_MAGIC: Final = b"RIFF"

# Transient statuses only (backlog #16). The generated client sets no default retry for
# SynthesizeSpeech, so one 503 used to fail the whole article.
TRANSIENT_SYNTHESIS_ERROR: Final = if_exception_type(ServiceUnavailable, DeadlineExceeded)
SYNTHESIS_RETRY: Final = Retry(
    predicate=TRANSIENT_SYNTHESIS_ERROR,
    initial=1.0,
    maximum=10.0,
    multiplier=2.0,
    timeout=60.0,
)

ARCHIVE_FAILURE_REASON: Final = (
    "the .wav was written, but the input could not be moved to the archive, "
    "so the next run will read it again"
)
PAUSE_PROMPT: Final = "Press Enter to close this window."

# Cap errors.log so old tracebacks age out instead of burying recent ones; ~2 MB on disk.
ERROR_LOG_MAX_BYTES: Final = 1024 * 1024
ERROR_LOG_BACKUPS: Final = 1


@dataclass(frozen=True, slots=True)
class ReadOptions:
    """One `starling read` invocation's flags."""

    assume_yes: bool = False
    dry_run: bool = False
    confirm: bool = False
    input_dir: Path | None = None
    pause_on_error: bool = False


@dataclass(frozen=True, slots=True)
class FileResult:
    """What `process_file` did with one input file."""

    written: bool
    error: str | None = None


@dataclass(frozen=True, slots=True)
class FileFailure:
    """One input file `read` could not finish, for the end-of-run summary."""

    path: Path
    reason: str


class SynthesisFailedError(Exception):
    """
    A chunk still failed after retries.

    `chars_sent` counts the characters of the chunks Google had already returned audio for;
    those were billed, so the caller logs them to usage even though the article failed.
    The Google exception is both `cause` and `__cause__`.
    """

    def __init__(self, cause: GoogleAPIError, *, chars_sent: int) -> None:
        super().__init__(str(cause))
        self.cause = cause
        self.chars_sent = chars_sent


def spinner(should_spin: Event) -> None:
    """
    Display a spinning animation on the console while a task is being executed.

    Args: should_spin (Event): An Event object that controls whether the spinner
    animation should continue spinning or stop.
    """
    chars = itertools.cycle(r"-\|/")
    while should_spin.is_set():
        char = next(chars)
        print(f"Speaking... {char}", end="\r")
        time.sleep(0.1)


def initialize_usage_logger(usage_log_path: Path | None = None) -> logging.Logger:
    """
    Initialize and return a logger for TTS usage tracking.

    Args:
        usage_log_path: Override for the usage log path. Defaults to USAGE_LOG_PATH.
    """
    path = usage_log_path if usage_log_path is not None else USAGE_LOG_PATH
    return dedicated_file_logger(
        "tts_usage",
        path,
        fmt="%(asctime)s | %(message)s",
    )


def get_monthly_total(usage_log_path: Path | None = None) -> dict:
    """
    `billing.get_monthly_total`, defaulting to USAGE_LOG_PATH.

    The default is looked up on each call, not frozen into the signature, so a test that
    patches USAGE_LOG_PATH is honoured.
    """
    path = usage_log_path if usage_log_path is not None else USAGE_LOG_PATH
    return billing.get_monthly_total(path)


@contextlib.contextmanager
def spinner_running() -> Iterator[None]:
    """Run the console spinner for the duration of the block, always joining the thread."""
    should_spin = Event()
    should_spin.set()
    spinner_thread = Thread(target=spinner, args=(should_spin,))
    spinner_thread.start()
    try:
        yield
    finally:
        should_spin.clear()
        spinner_thread.join()


def confirm_overwrite(
    output_path: Path,
    *,
    assume_yes: bool = False,
    prompt: Callable[[str], str] = input,
) -> bool:
    """
    Return True when synthesis should proceed for this output path.

    Preserves the original prompt text and its `.lower() != "y"` acceptance rule exactly;
    `assume_yes` (the --yes/--overwrite flag) skips the prompt entirely.
    """
    if not output_path.exists():
        return True
    if assume_yes:
        return True
    answer = prompt(
        f"The file {output_path} already exists. Do you want to overwrite it? (y/n): ",
    )
    return answer.lower() == "y"


def confirm_synthesis(*, prompt: Callable[[str], str] = input) -> bool:
    """
    Ask whether to proceed from the dry-run preview to the real, billed run.

    Mirrors confirm_overwrite's acceptance rule exactly: only "y" (any case)
    proceeds, so an empty line, Ctrl-D's empty string, or anything else is a no.
    """
    answer = prompt("Proceed with synthesis? (y/n): ")
    return answer.lower() == "y"


def print_failure_summary(failures: Sequence[FileFailure], total: int, input_dir: Path) -> None:
    """Print the end-of-run list of failed files, so an error is not lost mid-scroll."""
    print()
    print(f"{len(failures)} of {total} file(s) failed:")
    for failure in failures:
        print(f"  {failure.path.name}: {failure.reason}")
    print(f"Failed files stay in {input_dir}; reading that directory again retries them.")


def wait_for_enter(*, prompt: Callable[[str], str] = input) -> None:
    """
    Hold the console open until the user presses Enter.

    EOF (no stdin attached) returns at once rather than raising, so a piped or
    detached run never hangs or crashes here.
    """
    with contextlib.suppress(EOFError):
        prompt(f"\n{PAUSE_PROMPT} ")


def log_usage(
    usage_logger: logging.Logger,
    filename: str,
    voice: str,
    char_count: int,
    usage_log_path: Path | None = None,
) -> None:
    """
    Log TTS usage with human-readable format including running monthly total.

    Args:
        usage_logger: Logger instance for usage tracking
        filename: Name of the file being processed
        voice: Voice used for TTS
        char_count: Number of characters processed
        usage_log_path: Override for the usage log path. Defaults to USAGE_LOG_PATH.
    """
    monthly_data = get_monthly_total(usage_log_path)
    running_total = monthly_data["total_chars"] + char_count

    message = (
        f"{filename} | voice: {voice} | "
        f"characters: {char_count:,} | "
        f"monthly total: {running_total:,}"
    )
    usage_logger.info(message)
    # Ensure the log is written to disk
    for handler in usage_logger.handlers:
        handler.flush()


def wav_pcm_frames(chunk: bytes, *, sample_rate: int) -> bytes:
    """
    Return the PCM frames of one synthesized chunk, without any WAV header.

    Google returns LINEAR16 audio as a whole WAV file; joining those bytes as PCM
    plays each header as a click. Bytes that are not a WAV file are taken to be raw PCM
    already. Raises ValueError when the chunk's format differs from the mono 16-bit
    `sample_rate` audio `combine_audio_chunks` writes, and wave.Error or EOFError for a
    malformed or truncated one.
    """
    if not chunk.startswith(WAV_MAGIC):
        return chunk
    with wave.open(io.BytesIO(chunk), "rb") as wav_file:
        found = (wav_file.getnchannels(), wav_file.getsampwidth(), wav_file.getframerate())
        if found != (1, 2, sample_rate):
            msg = (
                f"Synthesized audio is {found[0]} channel(s), {found[1] * 8}-bit, "
                f"{found[2]} Hz; expected mono 16-bit {sample_rate} Hz."
            )
            raise ValueError(msg)
        return wav_file.readframes(wav_file.getnframes())


def combine_audio_chunks(
    audio_chunks: list[bytes],
    sample_rate: int = 24000,
) -> bytes:
    """
    Combine multiple raw audio chunks (LINEAR16 format) into a single WAV file.

    Args:
        audio_chunks: List of headerless PCM byte chunks (see `wav_pcm_frames`)
        sample_rate: Sample rate in Hz (default 24000)

    Returns:
        Combined audio as bytes in WAV format
    """
    # Parameters for WAV file
    num_channels = 1  # Mono
    sample_width = 2  # 16-bit = 2 bytes
    compression_type = "NONE"

    # Combine all audio data
    combined_audio = b"".join(audio_chunks)

    # Create WAV file in memory
    wav_buffer = io.BytesIO()
    with wave.open(wav_buffer, "wb") as wav_file:
        wav_file.setnchannels(num_channels)
        wav_file.setsampwidth(sample_width)
        wav_file.setframerate(sample_rate)
        wav_file.setcomptype(compression_type, "not compressed")
        wav_file.writeframes(combined_audio)

    return wav_buffer.getvalue()


def resolve_voice_pool(
    config: StarlingConfig,
    client: texttospeech.TextToSpeechClient,
) -> tuple[str, ...]:
    """
    Resolve the configured voice(s) against Google's live catalog.

    Raises UnknownVoiceError / ConfigError for a bad name, and
    DefaultCredentialsError / GoogleAPICallError when the catalog is unreachable.
    ListVoices is not billed, so this is free early validation.
    """
    configured = (config.voice_name,) if config.voice_mode is VoiceMode.FIXED else config.voice_pool
    return validate_voice_names(configured, fetch_voices(client, config.language_code))


def synthesize_text(
    client: texttospeech.TextToSpeechClient,
    text: str,
    *,
    voice_name: str,
    language_code: str,
    sample_rate: int = DEFAULT_SAMPLE_RATE_HERTZ,
    retry: Retry = SYNTHESIS_RETRY,
) -> bytes:
    """
    Chunk `text`, synthesize every chunk with one voice, and return one WAV blob.

    Transient errors are retried per chunk with `retry`; a chunk that still fails raises
    `SynthesisFailedError`, carrying the characters of the chunks already synthesized.
    """
    voice = texttospeech.VoiceSelectionParams(
        language_code=language_code,
        name=voice_name,
    )
    audio_config = texttospeech.AudioConfig(
        audio_encoding=texttospeech.AudioEncoding.LINEAR16,
        sample_rate_hertz=sample_rate,
    )
    # An accumulator, not a comprehension: the billed count must survive a failure.
    audio_chunks: list[bytes] = []
    chars_sent = 0
    for chunk in split_text_into_chunks(text):
        try:
            response = client.synthesize_speech(
                input=texttospeech.SynthesisInput(text=chunk),
                voice=voice,
                audio_config=audio_config,
                retry=retry,
            )
        except GoogleAPIError as exc:  # GoogleAPICallError, or RetryError on retry timeout
            raise SynthesisFailedError(exc, chars_sent=chars_sent) from exc
        audio_chunks.append(wav_pcm_frames(response.audio_content, sample_rate=sample_rate))
        chars_sent += len(chunk)
    return combine_audio_chunks(audio_chunks, sample_rate)


def archive_file(filepath: Path, archive_dir: Path) -> bool:
    """Move a processed input file into the archive. Returns False on failure."""
    try:
        shutil.move(str(filepath), str(Path(archive_dir) / filepath.name))
    except (FileNotFoundError, PermissionError, OSError) as e:
        print(f"Error moving file {filepath}: {e!s}")
        return False
    return True


def process_file(
    filepath: Path,
    *,
    client: texttospeech.TextToSpeechClient,
    config: StarlingConfig,
    voice_pool: Sequence[str],
    usage_logger: logging.Logger,
    logger: logging.Logger,
    options: ReadOptions,
    guide: PronunciationGuide = EMPTY_GUIDE,
) -> FileResult:
    """
    Synthesize one article.

    `written` is True only when the .wav was written and logged; `error` carries the
    message printed for a failure.
    """
    output_path = config.output_dir / f"{filepath.stem}.wav"
    if not confirm_overwrite(output_path, assume_yes=options.assume_yes):
        return FileResult(written=False)

    print(f"Starting {filepath.stem}")
    print(format_monthly_total(get_monthly_total(config.usage_log_path)))

    error: str | None = None
    with spinner_running():
        try:
            # The read is inside the try on purpose: a locked or vanished file is a
            # per-file error, not a reason to abandon the rest of the batch.
            text = prepare_text(filepath.read_text(encoding="utf8"), guide)
            selected_voice = select_voice(config, voice_pool)
            print(f"Using voice: {selected_voice}")
            audio = synthesize_text(
                client,
                text,
                voice_name=selected_voice,
                language_code=config.language_code,
            )
            output_path.write_bytes(audio)
            log_usage(
                usage_logger,
                filepath.stem,
                selected_voice,
                len(text),
                config.usage_log_path,
            )
        except SynthesisFailedError as e:
            logger.exception("Google Text-to-Speech failed while processing %s", filepath)
            error = f"Google Text-to-Speech error while processing {filepath}: {e}"
            if e.chars_sent:
                with contextlib.suppress(OSError):
                    log_usage(
                        usage_logger,
                        f"{filepath.stem} (failed, partial)",
                        selected_voice,
                        e.chars_sent,
                        config.usage_log_path,
                    )
                error += f" ({e.chars_sent:,} characters already synthesized were billed)"
            print(error)
        except FileNotFoundError as e:
            error = f"File error while processing {filepath}: {e!s}"
            print(error)
        except PermissionError as e:
            error = f"Permission error while processing {filepath}: {e!s}"
            print(error)
        except OSError as e:
            error = f"OS error while processing {filepath}: {e!s}"
            print(error)
        except Exception:
            logger.exception("Unexpected error while processing %s", filepath)
            error = (
                f"Unexpected error occurred while processing {filepath}. "
                f"Check {config.error_log_path} for details."
            )
            print(error)
    print("Finished")
    return FileResult(written=error is None, error=error)


def _configured_voice_names(config: StarlingConfig) -> tuple[str, ...]:
    """Configured voice names, unvalidated — a dry run never contacts Google."""  # noqa: D401
    return (config.voice_name,) if config.voice_mode is VoiceMode.FIXED else config.voice_pool


def print_dry_run(
    entries: Sequence[DryRunEntry],
    config: StarlingConfig,
    *,
    assume_yes: bool = False,
) -> None:
    """Print the dry-run report. Never prompts, never calls Google, never moves a file."""
    print("Dry run — nothing is synthesized and no Google API calls are made.")
    print()
    for entry in entries:
        flag = "*" if entry.output_exists else " "
        chunks = "chunk" if entry.chunk_count == 1 else "chunks"
        print(
            f"  {flag} {entry.path.name}  {entry.char_count:,} characters, "
            f"{entry.chunk_count} {chunks} -> {entry.output_path}",
        )
    if any(entry.output_exists for entry in entries):
        note = (
            "would be overwritten (--yes)"
            if assume_yes
            else "already exists; `read` would prompt before overwriting"
        )
        print()
        print(f"  * output {note}.")

    total = sum(entry.char_count for entry in entries)
    monthly = get_monthly_total(config.usage_log_path)
    print()
    print(f"{len(entries)} file(s), {total:,} characters would be billed.")
    print(format_monthly_total(monthly))
    print(
        f"After this run the month would total {monthly['total_chars'] + total:,} characters.",
    )
    print(
        pricing_notice(
            [model_family(name) for name in _configured_voice_names(config)],
        ),
    )


def _load_guide_or_report(config: StarlingConfig) -> PronunciationGuide | None:
    """Load the pronunciation guide and announce it; print the error and return None if bad."""
    try:
        guide = load_pronunciations(
            config.pronunciations_path,
            required=config.pronunciations_required,
        )
    except ConfigError as exc:
        print(f"Error: {exc}")
        return None
    if guide:
        entries = "entry" if len(guide) == 1 else "entries"
        print(f"Pronunciation guide: {len(guide)} {entries}.")
    return guide


def _preview_and_confirm(
    input_paths: Sequence[Path],
    config: StarlingConfig,
    guide: PronunciationGuide,
    options: ReadOptions,
) -> bool:
    """Show the dry-run report and ask to proceed; False means the user cancelled."""
    print_dry_run(
        plan_dry_run(input_paths, config, guide=guide),
        config,
        assume_yes=options.assume_yes,
    )
    print()
    if not confirm_synthesis():
        print(
            "Cancelled. Nothing was synthesized; your files are still in the input directory.",
        )
        return False
    print()
    return True


def _run_read(config: StarlingConfig | None, options: ReadOptions) -> int:
    """Run the pipeline proper; `run_read` wraps it with the optional pause."""
    config = config if config is not None else load_config()

    try:
        ensure_directories(config)
    except ConfigError as exc:
        print(f"Error: {exc}")
        return 1

    input_dir = options.input_dir if options.input_dir is not None else config.input_dir
    input_paths = sorted(input_dir.glob("*.txt"))
    if not input_paths:
        print("No text files found.")
        return 0

    # Before the dry-run branch, so a dry run validates the guide and a bad guide
    # fails before any credential check or API call.
    guide = _load_guide_or_report(config)
    if guide is None:
        return 1

    if options.dry_run:
        print_dry_run(
            plan_dry_run(input_paths, config, guide=guide),
            config,
            assume_yes=options.assume_yes,
        )
        return 0

    if options.confirm and not _preview_and_confirm(input_paths, config, guide, options):
        return 0

    try:
        require_credentials(config)
    except ConfigError as exc:
        print(f"Error: {exc}")
        return 1

    configure_logging(
        "ERROR",
        log_file=config.error_log_path,
        console="none",
        rotate_bytes=ERROR_LOG_MAX_BYTES,
        backup_count=ERROR_LOG_BACKUPS,
    )
    logger = get_logger(__name__)
    usage_logger = initialize_usage_logger(config.usage_log_path)

    try:
        client = texttospeech.TextToSpeechClient()
        voice_pool = resolve_voice_pool(config, client)
    except (UnknownVoiceError, ConfigError) as exc:
        print(f"Error: {exc}")
        return 1
    except (DefaultCredentialsError, GoogleAPICallError) as exc:
        print(f"Error: could not reach Google Text-to-Speech to check voices: {exc}")
        return 1

    print(pricing_notice([model_family(name) for name in voice_pool]))

    failures: list[FileFailure] = []
    for filepath in input_paths:
        result = process_file(
            filepath,
            client=client,
            config=config,
            voice_pool=voice_pool,
            usage_logger=usage_logger,
            logger=logger,
            options=options,
            guide=guide,
        )
        if result.error is not None:
            failures.append(FileFailure(filepath, result.error))
        elif result.written and not archive_file(filepath, config.archive_dir):
            failures.append(FileFailure(filepath, ARCHIVE_FAILURE_REASON))

    if failures:
        print_failure_summary(failures, len(input_paths), input_dir)
        return 1
    print("All files completed.")
    return 0


def run_read(
    config: StarlingConfig | None = None,
    options: ReadOptions | None = None,
    *,
    prompt: Callable[[str], str] = input,
) -> int:
    """
    Run the article-to-speech pipeline. Returns a process exit code.

    With `options.pause_on_error`, any non-zero exit (a failed file, a config or
    credentials error, or an unexpected crash, printed as a traceback) waits for Enter
    first: `starling capture` runs the reader in a console that closes on exit, and the
    error would close with it.
    """
    options = options if options is not None else ReadOptions()
    try:
        code = _run_read(config, options)
    except Exception:
        if not options.pause_on_error:
            raise
        traceback.print_exc()
        code = 1
    if code != 0 and options.pause_on_error:
        wait_for_enter(prompt=prompt)
    return code


def run_usage(config: StarlingConfig | None = None) -> int:
    """Print this month's character total — the same line `read` prints per file."""
    config = config if config is not None else load_config()
    print(format_monthly_total(get_monthly_total(config.usage_log_path)))
    return 0


if __name__ == "__main__":
    sys.exit(run_read())
