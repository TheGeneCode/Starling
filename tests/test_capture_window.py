"""
Behavioral tests for CaptureWindow and run_capture.

No test opens a visible window for longer than the test, enters a mainloop, or reads the
real clipboard -- CaptureWindow takes clipboard_read for exactly this, and run_capture
takes launch and notify so that no test starts a reader or opens a dialog. GUI
tests are gated by the tk_root fixture (tests/conftest.py), which skips on a headless
runner instead of failing.
"""

from __future__ import annotations

import contextlib
import inspect
import shutil
from dataclasses import replace
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, call

import pyperclip
import pytest

import starling.capture
from starling.capture import CaptureWindow
from starling.capture_session import QueuedArticle, QueueSummary, refine_text
from starling.launch import LaunchOutcome, LaunchResult, launch_reader

if TYPE_CHECKING:
    from collections.abc import Callable

    from starling.config import StarlingConfig

tk = pytest.importorskip("tkinter")


def _stub_summary(monkeypatch: pytest.MonkeyPatch, *, articles: int = 1) -> list[StarlingConfig]:
    """Replace summarize_queue so a window test never imports the reader; log each call."""
    calls: list[StarlingConfig] = []

    def _summarize(config: StarlingConfig) -> QueueSummary:
        calls.append(config)
        return QueueSummary(
            articles=tuple(QueuedArticle(f"a{i}", 100) for i in range(articles)),
            month="2026-12",
            month_chars=0,
            allowance=1_000_000,
        )

    monkeypatch.setattr(starling.capture, "summarize_queue", _summarize)
    return calls


# ---------------------------------------------------------------------------
# construction
# ---------------------------------------------------------------------------


def test_capture_window_construction_builds_status_and_queue(
    tk_root: tk.Tk, tmp_config: StarlingConfig
) -> None:
    """Test that construction builds the status line, queue list and a disabled Discard."""
    window = CaptureWindow(tmp_config, root=tk_root, clipboard_read=lambda: "")

    assert window.status_var.get().startswith("Watching the clipboard")
    assert isinstance(window.queue_list, tk.Listbox)
    assert str(window.discard_button.cget("state")) == "disabled"
    assert tk_root.title() == "Starling Capture"


# ---------------------------------------------------------------------------
# poll_clipboard_once
# ---------------------------------------------------------------------------


def test_poll_once_holds_first_copy(
    tk_root: tk.Tk, tmp_config: StarlingConfig, clipboard_sequence: Callable[..., Callable[[], str]]
) -> None:
    """Test that the first new clipboard text is held pending and writes nothing."""
    window = CaptureWindow(
        tmp_config,
        root=tk_root,
        clipboard_read=clipboard_sequence("", "First article body"),
    )

    result = window.poll_clipboard_once()

    assert result is None
    assert window.session.pending == "First article body"
    assert list(tmp_config.input_dir.iterdir()) == []


def test_poll_once_shows_pending_status(
    tk_root: tk.Tk, tmp_config: StarlingConfig, clipboard_sequence: Callable[..., Callable[[], str]]
) -> None:
    """Test that a held first copy shows in the status line and enables Discard."""
    window = CaptureWindow(tmp_config, root=tk_root, clipboard_read=clipboard_sequence("", "Body"))

    window.poll_clipboard_once()

    assert window.status_var.get().startswith("Got 1 of 2")
    assert str(window.discard_button.cget("state")) == "normal"


def test_pair_refreshes_queue(
    monkeypatch: pytest.MonkeyPatch,
    tk_root: tk.Tk,
    tmp_config: StarlingConfig,
    clipboard_sequence: Callable[..., Callable[[], str]],
) -> None:
    """Test that completing a pair re-measures the queue and shows the result."""
    calls = _stub_summary(monkeypatch)
    window = CaptureWindow(
        tmp_config,
        root=tk_root,
        clipboard_read=clipboard_sequence("", "A long article body here.", "Title"),
    )

    window.poll_clipboard_once()
    window.poll_clipboard_once()

    assert window.queue_list.size() == 1
    assert len(calls) == 1
    assert window.status_var.get().startswith("Saved Title.txt")


def test_discard_button_clears_pending(
    tk_root: tk.Tk, tmp_config: StarlingConfig, clipboard_sequence: Callable[..., Callable[[], str]]
) -> None:
    """Test that discard_pending drops the held copy and disables the button."""
    window = CaptureWindow(tmp_config, root=tk_root, clipboard_read=clipboard_sequence("", "Body"))
    window.poll_clipboard_once()

    window.discard_pending()

    assert window.session.pending == ""
    assert str(window.discard_button.cget("state")) == "disabled"
    assert window.status_var.get().startswith("Discarded")


def test_show_summary_renders_warning(tk_root: tk.Tk, tmp_config: StarlingConfig) -> None:
    """Test that a summary's warning reaches its label."""
    window = CaptureWindow(tmp_config, root=tk_root, clipboard_read=lambda: "")

    window.show_summary(QueueSummary((), "2026-12", 0, 1_000_000, warning="w"))

    assert window.warning_var.get() == "w"
    assert window.totals_var.get() == "Nothing queued."


def test_poll_twice_writes_the_pair(
    monkeypatch: pytest.MonkeyPatch,
    tk_root: tk.Tk,
    tmp_config: StarlingConfig,
    clipboard_sequence: Callable[..., Callable[[], str]],
) -> None:
    """Test that the second poll completes the pair and writes body-under-title."""
    _stub_summary(monkeypatch)
    body = "This is a long article body with plenty of characters in it."
    title = "Short Title"
    window = CaptureWindow(
        tmp_config,
        root=tk_root,
        clipboard_read=clipboard_sequence("", body, title),
    )

    window.poll_clipboard_once()
    result = window.poll_clipboard_once()

    expected_path = tmp_config.input_dir / f"{title}.txt"
    assert result == expected_path
    assert expected_path.read_text(encoding="utf-8") == body
    assert window.session.pending == ""


def test_poll_uses_shorter_text_as_filename_regardless_of_order(
    monkeypatch: pytest.MonkeyPatch,
    tk_root: tk.Tk,
    tmp_config: StarlingConfig,
    clipboard_sequence: Callable[..., Callable[[], str]],
) -> None:
    """Test that the shorter text is always the filename, even copied first."""
    _stub_summary(monkeypatch)
    short_text = "Short Title"
    long_text = "This is a much longer article body than the title text."
    window = CaptureWindow(
        tmp_config,
        root=tk_root,
        clipboard_read=clipboard_sequence("", short_text, long_text),
    )

    window.poll_clipboard_once()
    result = window.poll_clipboard_once()

    expected_path = tmp_config.input_dir / f"{short_text}.txt"
    assert result == expected_path
    assert expected_path.read_text(encoding="utf-8") == long_text


def test_poll_sanitizes_the_filename(
    monkeypatch: pytest.MonkeyPatch,
    tk_root: tk.Tk,
    tmp_config: StarlingConfig,
    clipboard_sequence: Callable[..., Callable[[], str]],
) -> None:
    """Test that Windows-reserved characters are stripped from the derived filename."""
    _stub_summary(monkeypatch)
    short_text = 'a:b?c"d/e'
    long_text = "This is the long article body that becomes the file contents."
    window = CaptureWindow(
        tmp_config,
        root=tk_root,
        clipboard_read=clipboard_sequence("", long_text, short_text),
    )

    window.poll_clipboard_once()
    result = window.poll_clipboard_once()

    assert result == tmp_config.input_dir / "abcde.txt"


def test_poll_ignores_unchanged_clipboard(
    tk_root: tk.Tk, tmp_config: StarlingConfig, clipboard_sequence: Callable[..., Callable[[], str]]
) -> None:
    """Test that an unchanged clipboard value does not complete the pair."""
    window = CaptureWindow(
        tmp_config,
        root=tk_root,
        clipboard_read=clipboard_sequence("", "Same text", "Same text"),
    )

    window.poll_clipboard_once()
    result = window.poll_clipboard_once()

    assert result is None
    assert window.session.pending == "Same text"


def test_poll_ignores_empty_clipboard(
    tk_root: tk.Tk, tmp_config: StarlingConfig, clipboard_sequence: Callable[..., Callable[[], str]]
) -> None:
    """Test that an empty clipboard is a true no-op: previous_clipboard is untouched."""
    window = CaptureWindow(
        tmp_config,
        root=tk_root,
        clipboard_read=clipboard_sequence("seed value", ""),
    )

    result = window.poll_clipboard_once()

    assert result is None
    assert window.session.previous_clipboard == "seed value"
    assert window.session.pending == ""


def test_poll_applies_refine_text(
    tk_root: tk.Tk, tmp_config: StarlingConfig, clipboard_sequence: Callable[..., Callable[[], str]]
) -> None:
    """Test that poll_clipboard_once holds refine_text's output, not the raw clipboard."""
    raw = "Body [1] with $1,300 million.\nRelated: junk"
    window = CaptureWindow(
        tmp_config,
        root=tk_root,
        clipboard_read=clipboard_sequence("", raw),
    )

    window.poll_clipboard_once()

    assert window.session.pending == refine_text(raw)


def test_poll_clipboard_text_that_refines_to_empty_string_never_fills_slot(
    tk_root: tk.Tk, tmp_config: StarlingConfig, clipboard_sequence: Callable[..., Callable[[], str]]
) -> None:
    """Test that a paste refine_text reduces to "" is consumed but never held pending."""
    window = CaptureWindow(
        tmp_config,
        root=tk_root,
        clipboard_read=clipboard_sequence("", "[1]", "[2]"),
    )
    assert refine_text("[1]") == ""
    assert refine_text("[2]") == ""

    result_one = window.poll_clipboard_once()
    assert result_one is None
    assert window.session.pending == ""
    assert window.session.previous_clipboard == "[1]"

    result_two = window.poll_clipboard_once()
    assert result_two is None
    assert window.session.pending == ""
    assert window.session.previous_clipboard == "[2]"


def test_poll_crlf_clipboard_pair_lands_on_disk_without_carriage_returns(
    monkeypatch: pytest.MonkeyPatch,
    tk_root: tk.Tk,
    tmp_config: StarlingConfig,
    clipboard_sequence: Callable[..., Callable[[], str]],
) -> None:
    """Test that CRLF clipboard text is saved with bare LF and keeps its lines."""
    _stub_summary(monkeypatch)
    raw_body = "Line one.\r\nLine two.\r\nLine three.\r\nFor more\r\nignored tail\r\n"
    window = CaptureWindow(
        tmp_config,
        root=tk_root,
        clipboard_read=clipboard_sequence("", raw_body, "Short Title"),
    )

    window.poll_clipboard_once()
    result = window.poll_clipboard_once()

    assert result is not None
    data = result.read_bytes()
    assert b"\r\r" not in data
    assert data.decode("utf-8").splitlines() == ["Line one.", "Line two.", "Line three."]


def test_poll_reports_failed_save_and_keeps_polling(
    monkeypatch: pytest.MonkeyPatch,
    tk_root: tk.Tk,
    tmp_config: StarlingConfig,
    clipboard_sequence: Callable[..., Callable[[], str]],
) -> None:
    """Test that a failed save is shown in the status line and the next pair still saves."""
    _stub_summary(monkeypatch)
    window = CaptureWindow(
        tmp_config,
        root=tk_root,
        clipboard_read=clipboard_sequence(
            "", "First body text here.", "Second title", "Another long body text.", "Third"
        ),
    )
    window.poll_clipboard_once()
    shutil.rmtree(tmp_config.input_dir)

    assert window.poll_clipboard_once() is None
    assert window.status_var.get().startswith("Could not save")

    tmp_config.input_dir.mkdir()
    window.poll_clipboard_once()
    result = window.poll_clipboard_once()
    assert result == tmp_config.input_dir / "Third.txt"


# ---------------------------------------------------------------------------
# close
# ---------------------------------------------------------------------------


def test_close_destroys_root(tmp_config: StarlingConfig) -> None:
    """Test that close() destroys the root."""
    try:
        root = tk.Tk()
    except tk.TclError as exc:  # pragma: no cover - depends on the runner
        pytest.skip(f"no display available for Tk: {exc}")
    root.withdraw()

    window = CaptureWindow(tmp_config, root=root, clipboard_read=lambda: "")

    window.close()

    # Destroying the root itself (not a child widget) tears down its Tcl interpreter,
    # so winfo_exists() raises TclError here rather than returning 0 -- either outcome
    # is proof the root no longer exists.
    with contextlib.suppress(tk.TclError):
        assert not root.winfo_exists()


@pytest.mark.parametrize("with_on_ready", [True, False], ids=["on_ready", "no_on_ready"])
def test_run_schedules_on_ready_after_the_window_is_up(
    monkeypatch: pytest.MonkeyPatch,
    tk_root: tk.Tk,
    tmp_config: StarlingConfig,
    *,
    with_on_ready: bool,
) -> None:
    """Test that run() schedules on_ready on the event loop (not inline), and only if given."""
    on_ready_calls: list[None] = []
    window = CaptureWindow(
        tmp_config,
        root=tk_root,
        on_ready=(lambda: on_ready_calls.append(None)) if with_on_ready else None,
        clipboard_read=lambda: "",
    )
    scheduled: list[tuple[int, object]] = []
    monkeypatch.setattr(tk_root, "after", lambda ms, func: scheduled.append((ms, func)))
    monkeypatch.setattr(tk_root, "mainloop", lambda: None)

    window.run()

    assert on_ready_calls == []
    on_ready_entries = [(ms, f) for ms, f in scheduled if f is window.on_ready]
    if with_on_ready:
        assert on_ready_entries == [(starling.capture.ON_READY_DELAY_MS, window.on_ready)]
    else:
        assert [f for _ms, f in scheduled] == [window.refresh_queue, window.check_clipboard]


def test_run_schedules_first_queue_refresh(
    monkeypatch: pytest.MonkeyPatch, tk_root: tk.Tk, tmp_config: StarlingConfig
) -> None:
    """Test that run() defers the queue measurement until after the first paint."""
    window = CaptureWindow(tmp_config, root=tk_root, clipboard_read=lambda: "")
    scheduled: list[tuple[int, object]] = []
    monkeypatch.setattr(tk_root, "after", lambda ms, func: scheduled.append((ms, func)))
    monkeypatch.setattr(tk_root, "mainloop", lambda: None)

    window.run()

    assert (starling.capture.FIRST_REFRESH_DELAY_MS, window.refresh_queue) in scheduled


# ---------------------------------------------------------------------------
# run_capture
# ---------------------------------------------------------------------------


class _FakeLaunch:
    """Stand in for `launch_reader`: record the kwargs and return a canned result."""

    def __init__(
        self, outcome: LaunchOutcome = LaunchOutcome.NEW_CONSOLE, exit_code: int = 0
    ) -> None:
        self.calls: list[dict[str, object]] = []
        self.result = LaunchResult(outcome, exit_code)

    def __call__(self, **kwargs: object) -> LaunchResult:
        self.calls.append(kwargs)
        return self.result


class _InertWindow:
    """A CaptureWindow that builds nothing and returns from run() at once."""

    def __init__(self, config: StarlingConfig, **kwargs: object) -> None:
        pass

    def run(self) -> None:
        pass


def test_run_capture_returns_one_on_config_error(
    monkeypatch: pytest.MonkeyPatch,
    tmp_config: StarlingConfig,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Test that a ConfigError from ensure_directories is reported and short-circuits."""

    def raiser(config: StarlingConfig) -> None:
        raise starling.capture.ConfigError("boom")

    monkeypatch.setattr(starling.capture, "ensure_directories", raiser)
    constructed: list[None] = []
    monkeypatch.setattr(
        starling.capture,
        "CaptureWindow",
        lambda *_args, **_kwargs: constructed.append(None),
    )

    launch = _FakeLaunch()
    result = starling.capture.run_capture(tmp_config, launch=launch)

    assert result == 1
    assert capsys.readouterr().out == "Error: boom\n"
    assert constructed == []
    assert launch.calls == []


def test_run_capture_returns_one_when_no_display(
    monkeypatch: pytest.MonkeyPatch,
    tmp_config: StarlingConfig,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Test that a TclError from CaptureWindow construction is reported as no display."""

    def raiser(*args: object, **kwargs: object) -> None:
        raise tk.TclError("no display name")

    monkeypatch.setattr(starling.capture, "CaptureWindow", raiser)

    launch = _FakeLaunch()
    result = starling.capture.run_capture(tmp_config, launch=launch)

    assert result == 1
    assert "graphical display" in capsys.readouterr().out
    assert launch.calls == []


def test_run_capture_returns_zero_and_runs_window_on_success(
    monkeypatch: pytest.MonkeyPatch, tmp_config: StarlingConfig
) -> None:
    """Test the success path: CaptureWindow is built with the config and window.run() is called."""
    calls: dict[str, object] = {}

    class FakeWindow:
        def __init__(self, config: StarlingConfig, **kwargs: object) -> None:
            calls["config"] = config
            calls["kwargs"] = kwargs

        def run(self) -> None:
            calls["ran"] = True

    monkeypatch.setattr(starling.capture, "CaptureWindow", FakeWindow)

    result = starling.capture.run_capture(tmp_config, launch=_FakeLaunch())

    assert result == 0
    assert calls["config"] is tmp_config
    assert calls["ran"] is True
    assert calls["kwargs"]["on_ready"] is None  # type: ignore[index]


def test_run_capture_forwards_given_on_ready_to_capture_window(
    monkeypatch: pytest.MonkeyPatch, tmp_config: StarlingConfig
) -> None:
    """Test that a caller-supplied on_ready reaches CaptureWindow unchanged, not dropped."""
    calls: dict[str, object] = {}

    class FakeWindow:
        def __init__(self, config: StarlingConfig, **kwargs: object) -> None:
            calls["kwargs"] = kwargs

        def run(self) -> None:
            pass

    monkeypatch.setattr(starling.capture, "CaptureWindow", FakeWindow)

    def _on_ready() -> None:
        pass

    starling.capture.run_capture(tmp_config, on_ready=_on_ready, launch=_FakeLaunch())

    assert calls["kwargs"]["on_ready"] is _on_ready  # type: ignore[index]


def test_run_capture_lets_unexpected_exception_propagate(
    monkeypatch: pytest.MonkeyPatch, tmp_config: StarlingConfig
) -> None:
    """Only ConfigError is caught; other exceptions from ensure_directories propagate."""

    def raiser(config: StarlingConfig) -> None:
        raise RuntimeError("disk full")

    monkeypatch.setattr(starling.capture, "ensure_directories", raiser)

    with pytest.raises(RuntimeError, match="disk full"):
        starling.capture.run_capture(tmp_config, launch=_FakeLaunch())


def test_run_capture_launches_after_window_run(
    monkeypatch: pytest.MonkeyPatch, tmp_config: StarlingConfig
) -> None:
    """Test that the reader starts only once the mainloop has returned."""
    order: list[str] = []

    class FakeWindow(_InertWindow):
        def run(self) -> None:
            order.append("run")

    def launch(**_kwargs: object) -> LaunchResult:
        order.append("launch")
        return LaunchResult(LaunchOutcome.NEW_CONSOLE)

    monkeypatch.setattr(starling.capture, "CaptureWindow", FakeWindow)

    starling.capture.run_capture(tmp_config, launch=launch)

    assert order == ["run", "launch"]


@pytest.mark.parametrize("confirm", [True, False], ids=["confirm", "no_confirm"])
def test_run_capture_passes_capture_confirm(
    monkeypatch: pytest.MonkeyPatch, tmp_config: StarlingConfig, *, confirm: bool
) -> None:
    """Test that config.capture_confirm is what the launcher receives."""
    monkeypatch.setattr(starling.capture, "CaptureWindow", _InertWindow)
    launch = _FakeLaunch()

    starling.capture.run_capture(replace(tmp_config, capture_confirm=confirm), launch=launch)

    assert launch.calls == [{"confirm": confirm}]


@pytest.mark.parametrize(
    ("outcome", "exit_code", "notified"),
    [
        pytest.param(LaunchOutcome.SAME_TERMINAL, 2, False, id="reader_exit_code"),
        pytest.param(LaunchOutcome.NEW_CONSOLE, 0, False, id="new_console"),
        pytest.param(LaunchOutcome.NO_TERMINAL, 0, True, id="no_terminal"),
    ],
)
def test_run_capture_reports_the_launch_result(
    monkeypatch: pytest.MonkeyPatch,
    tmp_config: StarlingConfig,
    capsys: pytest.CaptureFixture[str],
    outcome: LaunchOutcome,
    exit_code: int,
    *,
    notified: bool,
) -> None:
    """Test the returned exit code, and that only a missing terminal is announced."""
    monkeypatch.setattr(starling.capture, "CaptureWindow", _InertWindow)
    messages: list[str] = []

    result = starling.capture.run_capture(
        tmp_config, launch=_FakeLaunch(outcome, exit_code), notify=messages.append
    )

    expected = [starling.capture.NO_TERMINAL_MESSAGE] if notified else []
    assert result == exit_code
    assert messages == expected
    assert capsys.readouterr().out.splitlines() == expected


def test_run_capture_defaults_to_the_real_launcher_and_dialog() -> None:
    """Test the production wiring: every other test here replaces these two seams."""
    parameters = inspect.signature(starling.capture.run_capture).parameters

    assert parameters["launch"].default is launch_reader
    assert parameters["notify"].default is starling.capture.show_message


# ---------------------------------------------------------------------------
# show_message
# ---------------------------------------------------------------------------


def test_show_message_shows_a_dialog_on_a_hidden_root(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that the message goes to a dialog parented on a withdrawn, then destroyed, root."""
    gui = MagicMock()
    monkeypatch.setattr(starling.capture.tk, "Tk", gui.Tk)
    monkeypatch.setattr(starling.capture.messagebox, "showinfo", gui.showinfo)

    starling.capture.show_message("reader did not start")

    root = gui.Tk.return_value
    assert gui.mock_calls == [
        call.Tk(),
        call.Tk().withdraw(),
        call.showinfo(starling.capture.WINDOW_TITLE, "reader did not start", parent=root),
        call.Tk().destroy(),
    ]


@pytest.mark.parametrize("failing", ["Tk", "showinfo"], ids=["no_display", "dialog_fails"])
def test_show_message_swallows_display_errors(
    monkeypatch: pytest.MonkeyPatch, failing: str
) -> None:
    """Test that a display failure never raises, and a root that was built is destroyed."""
    gui = MagicMock()
    getattr(gui, failing).side_effect = tk.TclError("no display")
    monkeypatch.setattr(starling.capture.tk, "Tk", gui.Tk)
    monkeypatch.setattr(starling.capture.messagebox, "showinfo", gui.showinfo)

    starling.capture.show_message("reader did not start")

    assert gui.Tk.return_value.destroy.call_count == (1 if failing == "showinfo" else 0)


def test_run_capture_clipboard_unavailable(
    monkeypatch: pytest.MonkeyPatch,
    tmp_config: StarlingConfig,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Test that a missing clipboard tool gives an install hint, not a traceback."""

    def raiser(*args: object, **kwargs: object) -> None:
        raise pyperclip.PyperclipException("no copy/paste mechanism")

    monkeypatch.setattr(starling.capture, "CaptureWindow", raiser)
    launch = _FakeLaunch()

    result = starling.capture.run_capture(tmp_config, launch=launch)

    out = capsys.readouterr().out
    assert result == 1
    assert "xclip" in out
    assert "wl-clipboard" in out
    assert launch.calls == []
