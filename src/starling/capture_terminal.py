"""
The terminal front end for `starling.capture_session`.

Watch the clipboard from the terminal `starling capture` started in, then run the reader
there. Importing this module imports neither tkinter nor `starling.reader`.

Invariants:
- No path except an explicit empty line (Enter) reaches the reader. EOF on stdin, `q`, and
  Ctrl-C all end without reading, because a reader run is billed.
- On Windows, Ctrl-C can make the stdin thread see EOF before the main thread sees
  `KeyboardInterrupt`. Both paths end without reading, so the race is harmless.
- No `__main__` entry point is needed: `starling capture` reaches this through `starling.cli`.
"""

from __future__ import annotations

import contextlib
import queue
import shutil
import sys
import threading
import time
from enum import StrEnum
from typing import TYPE_CHECKING, Final, TextIO

import pyperclip

from starling.capture_session import (
    CLIPBOARD_HELP,
    CaptureSession,
    StepKind,
    describe_status,
    queue_lines,
    shorten_text,
    summarize_queue,
    title_text,
    totals_line,
    usage_line,
)
from starling.config import ConfigError, ensure_directories, load_config
from starling.launch import SIGINT_EXIT_CODE

if TYPE_CHECKING:
    from collections.abc import Callable

    from starling.capture_session import CaptureStep, QueueSummary
    from starling.config import StarlingConfig

POLL_INTERVAL_SECONDS: Final = 0.1
BELL: Final = "\a"
DISCARD_COMMANDS: Final = frozenset({"u", "undo"})
QUIT_COMMANDS: Final = frozenset({"q", "quit"})
KEYS_HELP: Final = (
    "Enter: done, read them now  ·  u Enter: discard the first copy  ·  "
    "q Enter: quit without reading"
)
LEFT_IN_INPUT: Final = (
    "Articles saved so far stay in the input directory; run `starling read` when you are ready."
)
IDLE_TITLE: Final = "Starling"
HEADER: Final = (
    "Starling capture — watching the clipboard. "
    "Copy an article's body and its title, in either order."
)
MIN_STATUS_WIDTH: Final = 20


class TerminalExit(StrEnum):
    READ = "read"  # Enter: run the reader now
    QUIT = "quit"  # q, or stdin closed: leave articles queued


def pump_lines(stream: TextIO, lines: queue.Queue[str | None]) -> None:
    """Thread target: forward each line, stripped and lowercased, then None at EOF."""
    for raw in iter(stream.readline, ""):
        lines.put(raw.strip().lower())
    lines.put(None)


def set_console_title(title: str, *, stream: TextIO = sys.stdout) -> None:
    """Best-effort console title; never raises."""
    # ValueError: writing to a closed stream. OSError/AttributeError: no console, or a
    # stream without isatty.
    with contextlib.suppress(OSError, AttributeError, ValueError):
        # Written literally so basedpyright narrows on it and `ctypes.windll` type-checks.
        # SetConsoleTitleW, not OSC: an OSC sequence prints as garbage on conhost without VT.
        if sys.platform == "win32":
            import ctypes  # noqa: PLC0415 - Windows-only, and only when a title is set

            ctypes.windll.kernel32.SetConsoleTitleW(title)
        elif stream.isatty():
            stream.write(f"\x1b]0;{title}\x07")
            stream.flush()


def _status_width() -> int:
    """Usable status-line width: one short of the terminal, so it never wraps."""
    return max(shutil.get_terminal_size().columns - 1, MIN_STATUS_WIDTH)


class TerminalCapture:
    """
    Poll the clipboard on the main thread; read typed commands from a queue.

    Output is append-only durable lines plus one status line, rewritten after a carriage
    return, so no cursor addressing (and no VT mode on legacy conhost) is needed.
    """

    def __init__(
        self,
        config: StarlingConfig,
        *,
        clipboard_read: Callable[[], str] = pyperclip.paste,
        lines: queue.Queue[str | None] | None = None,
        stdin: TextIO | None = None,
        out: TextIO | None = None,
        sleep: Callable[[float], None] = time.sleep,
        set_title: Callable[[str], None] = set_console_title,
        summarize: Callable[[StarlingConfig], QueueSummary] = summarize_queue,
        bell: bool = True,
        poll_interval: float = POLL_INTERVAL_SECONDS,
    ) -> None:
        # First, before any output: a PyperclipException must escape the constructor so the
        # caller can print the clipboard help instead of a half-drawn screen.
        self.session = CaptureSession(config.input_dir, seed=clipboard_read())
        self.config = config
        self.clipboard_read = clipboard_read
        # Resolved now, not at import: pytest swaps the streams after import.
        self.out: TextIO = out if out is not None else sys.stdout
        self.sleep = sleep
        self.set_title = set_title
        self.summarize = summarize
        self.bell = bell
        self.poll_interval = poll_interval
        self.summary: QueueSummary | None = None
        self._stdin_thread: threading.Thread | None = None
        if lines is None:
            lines = queue.Queue()
            # Created here, started in run(): constructing (as tests do) never reads stdin.
            self._stdin_thread = threading.Thread(
                target=pump_lines,
                args=(stdin if stdin is not None else sys.stdin, lines),
                daemon=True,
                name="starling-stdin",
            )
        self.lines = lines

    def run(self) -> TerminalExit:
        if self._stdin_thread is not None and not self._stdin_thread.is_alive():
            self._stdin_thread.start()
        # The header goes out before summarize, so the slow reader import follows first output.
        self._emit(HEADER)
        self._emit(KEYS_HELP)
        self.summary = self.summarize(self.config)
        self._show_summary(self.summary, full=True)
        self.set_title(title_text(self.session))
        self._draw_status()
        while True:
            outcome = self._drain_commands()
            if outcome is not None:
                self._clear_status()
                self.set_title(IDLE_TITLE)
                return outcome
            step = self.session.offer(self.clipboard_read())
            if step.kind is not StepKind.IGNORED:
                self._on_step(step)
            self.sleep(self.poll_interval)

    def _drain_commands(self) -> TerminalExit | None:
        """Handle every queued command; the first exit-producing one wins, the rest stay."""
        while True:
            try:
                command = self.lines.get_nowait()
            except queue.Empty:
                return None
            if command is None:  # stdin closed
                return TerminalExit.QUIT
            if not command:  # Enter alone: the only path to the reader
                return TerminalExit.READ
            if command in QUIT_COMMANDS:
                return TerminalExit.QUIT
            if command in DISCARD_COMMANDS:
                if not self.session.discard_pending():
                    self._emit("Nothing to discard.")
                self.set_title(title_text(self.session))
                self._draw_status()
            else:
                self._emit(KEYS_HELP)

    def _on_step(self, step: CaptureStep) -> None:
        if self.bell:
            # Rings while the browser has focus; flushed now so it is not held behind summarize.
            self.out.write(BELL)
            self.out.flush()
        if step.kind is StepKind.SAVED and step.path is not None:
            self.summary = self.summarize(self.config)
            stem = step.path.stem
            count = next(
                (article.char_count for article in self.summary.articles if article.name == stem),
                None,
            )
            # The count is missing only if the file was removed between save and summarize.
            line = f"  + {step.path.name}"
            if count is not None:
                line += f"  {count:,} characters"
            if step.replaced:
                line += "  (replaced the older file)"
            self._emit(line)
            self._show_summary(self.summary, full=False)
        elif step.kind is StepKind.FAILED:
            # Durable, not only on the status line, which the next step overwrites.
            self._emit(f"  ! {describe_status(self.session)}")
        self.set_title(title_text(self.session))
        self._draw_status()

    def _show_summary(self, summary: QueueSummary, *, full: bool) -> None:
        """Totals and usage; with `full`, also the queue listing and any count warning."""
        if full:
            self._emit("Queued for reading:")
            for row in queue_lines(summary):
                self._emit(f"  {row}")
        self._emit(totals_line(summary))
        self._emit(usage_line(summary))
        if full and summary.warning:
            self._emit(summary.warning)

    def _emit(self, line: str) -> None:
        """Write a durable line; the status line is cleared first so they never interleave."""
        self._clear_status()
        self.out.write(line + "\n")
        self.out.flush()

    def _draw_status(self) -> None:
        width = _status_width()
        self.out.write("\r" + shorten_text(describe_status(self.session), width).ljust(width))
        self.out.flush()

    def _clear_status(self) -> None:
        width = _status_width()
        self.out.write("\r" + " " * width + "\r")


def run_terminal_capture(
    config: StarlingConfig | None = None,
    *,
    on_finish: Callable[[], None] | None = None,
    read: Callable[[StarlingConfig], int] | None = None,
    make_capture: Callable[[StarlingConfig], TerminalCapture] = TerminalCapture,
) -> int:
    config = config if config is not None else load_config()
    try:
        ensure_directories(config)
    except ConfigError as exc:
        print(f"Error: {exc}")
        return 1
    try:
        capture = make_capture(config)
    except pyperclip.PyperclipException:
        print(CLIPBOARD_HELP)
        return 1
    try:
        outcome = capture.run()
    except KeyboardInterrupt:
        # Ctrl-C aborts: no update check, and never the (billed) reader.
        print("\nStopped. " + LEFT_IN_INPUT)
        return SIGINT_EXIT_CODE
    # After the loop and before the reader: the update check's network wait never delays
    # polling, and its notice never tears the status line.
    if on_finish is not None:
        on_finish()
    if outcome is TerminalExit.QUIT:
        print(LEFT_IN_INPUT)
        return 0
    # Only TerminalExit.READ remains, and only an empty line (Enter) produces it.
    return (read or _read_now)(config)


def _read_now(config: StarlingConfig) -> int:
    # Imported here: the Google stack loads only once the user chose to read.
    from starling.reader import ReadOptions, run_read  # noqa: PLC0415

    return run_read(config, ReadOptions(confirm=config.capture_confirm))
