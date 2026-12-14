from __future__ import annotations

import io
import os
import queue
import shutil
from dataclasses import replace
from typing import TYPE_CHECKING

import pyperclip
import pytest

import starling.capture_terminal as terminal
from starling.capture_session import (
    CLIPBOARD_HELP,
    QueuedArticle,
    QueueSummary,
)
from starling.capture_terminal import (
    BELL,
    IDLE_TITLE,
    KEYS_HELP,
    TerminalCapture,
    TerminalExit,
    pump_lines,
    run_terminal_capture,
)
from starling.config import ConfigError

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from starling.config import StarlingConfig

type Script = dict[int, str | None]


def _summary(*names: str) -> QueueSummary:
    return QueueSummary(
        articles=tuple(QueuedArticle(name, 1234) for name in names),
        month="2026-01",
        month_chars=1000,
        allowance=1_000_000,
    )


def _build(
    config: StarlingConfig,
    clipboard: Callable[[], str],
    script: Script,
    *,
    summary: QueueSummary | None = None,
    bell: bool = True,
) -> tuple[TerminalCapture, io.StringIO, list[str]]:
    """Build a capture whose fake sleep pushes scripted commands on chosen call numbers."""
    out = io.StringIO()
    lines: queue.Queue[str | None] = queue.Queue()
    titles: list[str] = []
    calls = 0

    def fake_sleep(_seconds: float) -> None:
        nonlocal calls
        calls += 1
        if calls in script:
            lines.put(script[calls])

    capture = TerminalCapture(
        config,
        clipboard_read=clipboard,
        lines=lines,
        out=out,
        sleep=fake_sleep,
        set_title=titles.append,
        summarize=lambda _config: summary if summary is not None else _summary("Title"),
        bell=bell,
    )
    return capture, out, titles


def test_run_saves_pair_then_reads_on_enter(
    tmp_config: StarlingConfig,
    clipboard_sequence: Callable[..., Callable[[], str]],
) -> None:
    clipboard = clipboard_sequence("", "Long body text here", "Title")
    capture, out, _ = _build(tmp_config, clipboard, {3: ""})

    assert capture.run() is TerminalExit.READ

    assert (tmp_config.input_dir / "Title.txt").read_text(encoding="utf-8") == "Long body text here"
    text = out.getvalue()
    assert "+ Title.txt" in text
    assert "This month (2026-01)" in text
    assert text.count(BELL) == 2


def test_run_discard_command_clears_pending(
    tmp_config: StarlingConfig,
    clipboard_sequence: Callable[..., Callable[[], str]],
) -> None:
    capture, _, _ = _build(tmp_config, clipboard_sequence("", "Body"), {1: "u", 2: "q"})

    assert capture.run() is TerminalExit.QUIT

    assert capture.session.pending == ""
    assert list(tmp_config.input_dir.glob("*.txt")) == []


def test_run_discard_with_nothing_pending_says_so(
    tmp_config: StarlingConfig,
    clipboard_sequence: Callable[..., Callable[[], str]],
) -> None:
    capture, out, _ = _build(tmp_config, clipboard_sequence(""), {1: "u", 2: "q"})

    capture.run()

    assert "Nothing to discard." in out.getvalue()


def test_run_unknown_command_reprints_keys(
    tmp_config: StarlingConfig,
    clipboard_sequence: Callable[..., Callable[[], str]],
) -> None:
    capture, out, _ = _build(tmp_config, clipboard_sequence(""), {1: "zzz", 2: "q"})

    capture.run()

    assert out.getvalue().count(KEYS_HELP) == 2


def test_run_eof_quits(
    tmp_config: StarlingConfig,
    clipboard_sequence: Callable[..., Callable[[], str]],
) -> None:
    capture, _, _ = _build(tmp_config, clipboard_sequence(""), {1: None})

    assert capture.run() is TerminalExit.QUIT


def test_run_titles_follow_state(
    tmp_config: StarlingConfig,
    clipboard_sequence: Callable[..., Callable[[], str]],
) -> None:
    capture, _, titles = _build(tmp_config, clipboard_sequence("", "Body"), {1: "q"})

    capture.run()

    assert "Starling capture — 1/2 copied" in titles
    assert titles[-1] == IDLE_TITLE


def test_run_no_bell_when_disabled(
    tmp_config: StarlingConfig,
    clipboard_sequence: Callable[..., Callable[[], str]],
) -> None:
    capture, out, _ = _build(
        tmp_config,
        clipboard_sequence("", "Long body text here", "Title"),
        {3: ""},
        bell=False,
    )

    capture.run()

    assert BELL not in out.getvalue()


def test_status_line_fits_terminal_width(
    tmp_config: StarlingConfig,
    clipboard_sequence: Callable[..., Callable[[], str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shutil, "get_terminal_size", lambda: os.terminal_size((60, 24)))
    capture, out, _ = _build(tmp_config, clipboard_sequence("", "x" * 500), {1: "q"})

    capture.run()

    # Durable lines end in a newline; what is left between carriage returns is status text.
    # The bell is zero-width, so it does not count toward the line.
    text = out.getvalue().replace(BELL, "")
    segments = [seg for seg in text.split("\r") if seg and "\n" not in seg]
    assert segments
    assert all(len(seg) <= 59 for seg in segments)


def test_run_prints_queue_before_polling(
    tmp_config: StarlingConfig,
    clipboard_sequence: Callable[..., Callable[[], str]],
) -> None:
    out = io.StringIO()
    seen: list[str] = []
    inner = clipboard_sequence("", "")

    def clipboard() -> str:
        seen.append(out.getvalue())
        return inner()

    lines: queue.Queue[str | None] = queue.Queue()
    capture = TerminalCapture(
        tmp_config,
        clipboard_read=clipboard,
        lines=lines,
        out=out,
        sleep=lambda _s: lines.put("q"),
        set_title=lambda _t: None,
        summarize=lambda _c: _summary("First one", "Second one"),
    )
    capture.run()

    # seen[0] is the constructor's seed read; seen[1] is the first poll.
    assert "First one" in seen[1]
    assert "Second one" in seen[1]


def test_failed_save_is_printed_durably(
    tmp_config: StarlingConfig,
    clipboard_sequence: Callable[..., Callable[[], str]],
) -> None:
    capture, out, _ = _build(
        tmp_config,
        clipboard_sequence("", "Long body text here", "Title"),
        {3: "q"},
    )
    shutil.rmtree(tmp_config.input_dir)

    assert capture.run() is TerminalExit.QUIT

    assert "! Could not save" in out.getvalue()


def test_run_quit_before_enter_in_same_batch_never_reads(
    tmp_config: StarlingConfig,
    clipboard_sequence: Callable[..., Callable[[], str]],
) -> None:
    capture, _, _ = _build(tmp_config, clipboard_sequence(""), {})
    capture.lines.put("q")
    capture.lines.put("")

    assert capture.run() is TerminalExit.QUIT
    # The later Enter stays queued; it was never consumed.
    assert capture.lines.get_nowait() == ""


def test_run_enter_before_quit_in_same_batch_reads(
    tmp_config: StarlingConfig,
    clipboard_sequence: Callable[..., Callable[[], str]],
) -> None:
    capture, _, _ = _build(tmp_config, clipboard_sequence(""), {})
    capture.lines.put("")
    capture.lines.put("q")

    assert capture.run() is TerminalExit.READ


def test_run_command_aliases(
    tmp_config: StarlingConfig,
    clipboard_sequence: Callable[..., Callable[[], str]],
) -> None:
    capture, out, _ = _build(tmp_config, clipboard_sequence("", "Body"), {1: "undo", 2: "quit"})

    assert capture.run() is TerminalExit.QUIT
    assert capture.session.pending == ""
    assert "Nothing to discard." not in out.getvalue()


class _TtyStream(io.StringIO):
    def __init__(self, *, tty: bool) -> None:
        super().__init__()
        self.tty = tty

    def isatty(self) -> bool:
        return self.tty


@pytest.mark.parametrize(("tty", "expected"), [(True, "\x1b]0;Hello\x07"), (False, "")])
def test_set_console_title_osc_only_on_tty(
    monkeypatch: pytest.MonkeyPatch,
    *,
    tty: bool,
    expected: str,
) -> None:
    monkeypatch.setattr("sys.platform", "linux")
    stream = _TtyStream(tty=tty)

    terminal.set_console_title("Hello", stream=stream)

    assert stream.getvalue() == expected


def test_pump_lines_normalizes_and_ends_with_none() -> None:
    lines: queue.Queue[str | None] = queue.Queue()

    pump_lines(io.StringIO("U\n\n Q \n"), lines)

    assert [lines.get_nowait() for _ in range(4)] == ["u", "", "q", None]


class _FakeCapture:
    def __init__(self, outcome: TerminalExit | BaseException) -> None:
        self.outcome = outcome

    def run(self) -> TerminalExit:
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome


class _Calls:
    def __init__(self, result: int = 0) -> None:
        self.calls: list[tuple[object, ...]] = []
        self.result = result

    def __call__(self, *args: object) -> int:
        self.calls.append(args)
        return self.result


def test_run_terminal_capture_reads_with_capture_confirm(tmp_config: StarlingConfig) -> None:
    config = replace(tmp_config, capture_confirm=True)
    read = _Calls(result=5)

    code = run_terminal_capture(
        config,
        read=read,
        make_capture=lambda _c: _FakeCapture(TerminalExit.READ),  # type: ignore[arg-type]
    )

    assert code == 5
    assert read.calls == [(config,)]


def test_read_now_passes_capture_confirm(
    tmp_config: StarlingConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = replace(tmp_config, capture_confirm=True)
    recorder = _Calls(result=3)
    monkeypatch.setattr("starling.reader.run_read", recorder)

    assert terminal._read_now(config) == 3
    assert recorder.calls[0][0] is config
    assert recorder.calls[0][1].confirm is True  # type: ignore[attr-defined]


def test_run_terminal_capture_quit_skips_reader(
    tmp_config: StarlingConfig,
    capsys: pytest.CaptureFixture[str],
) -> None:
    read = _Calls()
    finish = _Calls()

    code = run_terminal_capture(
        tmp_config,
        on_finish=lambda: finish.calls.append(()),
        read=read,
        make_capture=lambda _c: _FakeCapture(TerminalExit.QUIT),  # type: ignore[arg-type]
    )

    assert code == 0
    assert read.calls == []
    assert len(finish.calls) == 1
    assert "starling read" in capsys.readouterr().out


def test_run_terminal_capture_ctrl_c(
    tmp_config: StarlingConfig,
    capsys: pytest.CaptureFixture[str],
) -> None:
    read = _Calls()
    finish = _Calls()

    code = run_terminal_capture(
        tmp_config,
        on_finish=lambda: finish.calls.append(()),
        read=read,
        make_capture=lambda _c: _FakeCapture(KeyboardInterrupt()),  # type: ignore[arg-type]
    )

    assert code == 130
    assert read.calls == []
    assert finish.calls == []
    assert "Stopped." in capsys.readouterr().out


def test_run_terminal_capture_clipboard_unavailable(
    tmp_config: StarlingConfig,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def broken(_config: StarlingConfig) -> TerminalCapture:
        raise pyperclip.PyperclipException

    assert run_terminal_capture(tmp_config, make_capture=broken) == 1
    assert CLIPBOARD_HELP in capsys.readouterr().out


def test_run_terminal_capture_config_error(
    tmp_config: StarlingConfig,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fail(_config: StarlingConfig) -> None:
        raise ConfigError("x")

    monkeypatch.setattr("starling.capture_terminal.ensure_directories", fail)

    assert run_terminal_capture(tmp_config) == 1
    assert "Error: x" in capsys.readouterr().out


def test_set_console_title_never_raises_on_closed_stream(tmp_path: Path) -> None:
    stream = (tmp_path / "t.txt").open("w", encoding="utf-8")
    stream.close()

    terminal.set_console_title("x", stream=stream)
