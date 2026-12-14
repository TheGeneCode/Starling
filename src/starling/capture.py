"""
The clipboard-capture window: the Tk front end for `starling.capture_session`.

Importing this module has no side effects. Construct CaptureWindow (or call run_capture)
to build the Tk window; nothing is created, polled, or written until then. tkinter itself
is optional at import time -- it ships with the OS/interpreter rather than pip, so a
uv-managed interpreter (CI's ubuntu-latest runners, for one) may not have it. ``tk`` is
None in that case; only the GUI entry points (run_capture, CaptureWindow,
apply_window_icon) need it, and they fail with a clear message instead of at import time.
Once the window has closed, `starling.launch` starts the reader.
"""

from __future__ import annotations

import contextlib
import sys
from importlib.resources import as_file, files
from typing import TYPE_CHECKING, Final

import pyperclip

from starling.capture_session import (
    CaptureSession,
    QueueSummary,
    StepKind,
    describe_status,
    queue_lines,
    status_kind,
    summarize_queue,
    totals_line,
    usage_line,
)
from starling.config import (
    ConfigError,
    StarlingConfig,
    ensure_directories,
    load_config,
)
from starling.launch import LaunchOutcome, LaunchResult, launch_reader

try:
    import tkinter as tk
    from tkinter import messagebox
except ImportError:
    tk = None  # type: ignore[assignment]
    messagebox = None  # type: ignore[assignment]

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

POLL_INTERVAL_MS: Final = 100
# How long after entering the mainloop `on_ready` runs: long enough for the window to be
# drawn, so startup work handed to it does not delay the first paint.
ON_READY_DELAY_MS: Final = 1000
# Late enough that the window paints before the reader import in `summarize_queue`, early
# enough to feel immediate.
FIRST_REFRESH_DELAY_MS: Final = 200
WINDOW_GEOMETRY: Final = "480x340"
WINDOW_TITLE: Final = "Starling Capture"
QUEUE_LIST_HEIGHT: Final = 8
# "" means the theme's default foreground.
STATUS_COLORS: Final[dict[StepKind | None, str]] = {
    None: "",
    StepKind.PENDING: "#a15c00",
    StepKind.SAVED: "#2e7d32",
    StepKind.FAILED: "#c62828",
    StepKind.DISCARDED: "",
}
ICON_PACKAGE: Final = "starling"
ICON_RESOURCE: Final = ("resources", "starling.ico")
ICON_PHOTO_RESOURCE: Final = ("resources", "starling.png")
CLIPBOARD_HELP: Final = (
    "Error: could not read the clipboard. On Linux, install xclip or xsel (X11) or "
    "wl-clipboard (Wayland) with your package manager, then run `starling capture` again."
)
NO_TERMINAL_MESSAGE: Final = (
    "Your articles are saved in the input directory, but no terminal window could be "
    "opened, so the reader did not start. Run `starling read` in a terminal to synthesize "
    "them."
)


def apply_window_icon(root: tk.Tk, platform: str = sys.platform) -> None:
    """
    Give the window a title-bar and taskbar icon, or leave Tk's default in place.

    Windows takes the multi-size .ico through ``iconbitmap``, which does not accept that
    format elsewhere; macOS and Linux take a PNG through ``iconphoto``. The packaged
    resource could be missing from an unusually built wheel, or Tk could reject it.
    Neither is a reason to refuse to open the capture window, so both are swallowed.

    ``as_file`` is a no-op passthrough for a normal directory install, returning the real
    path; it only materializes a temporary file for a zipimport, which Starling does not
    use. Tk reads the file eagerly, so the path only has to be valid for the duration of
    the ``with`` block either way.
    """
    windows = platform == "win32"
    with contextlib.suppress(OSError, tk.TclError):
        resource = files(ICON_PACKAGE).joinpath(
            *(ICON_RESOURCE if windows else ICON_PHOTO_RESOURCE)
        )
        with as_file(resource) as icon_path:
            if windows:
                root.iconbitmap(str(icon_path))
            else:
                # tk is only None without tkinter, and then there is no root to pass in.
                photo = tk.PhotoImage(  # pyright: ignore[reportOptionalMemberAccess]
                    master=root, file=str(icon_path)
                )
                root.iconphoto(True, photo)


def show_message(message: str) -> None:
    """
    Show ``message`` in a dialog: the default notifier when no terminal can be opened.

    A display failure is swallowed -- the caller also prints the message, so nothing is lost.
    """
    if tk is None or messagebox is None:
        return
    with contextlib.suppress(tk.TclError):
        root = tk.Tk()
        try:
            root.withdraw()
            messagebox.showinfo(WINDOW_TITLE, message, parent=root)
        finally:
            root.destroy()


class CaptureWindow:
    """
    The clipboard-capture window.

    Constructing this builds Tk widgets; `run()` starts polling and blocks in the
    mainloop. `poll_clipboard_once()` is the whole state machine and is callable
    directly, so the save behavior is testable without a mainloop.
    """

    def __init__(
        self,
        config: StarlingConfig,
        *,
        root: tk.Tk | None = None,
        poll_interval_ms: int = POLL_INTERVAL_MS,
        on_ready: Callable[[], None] | None = None,
        clipboard_read: Callable[[], str] = pyperclip.paste,
    ) -> None:
        self.config = config
        self.output_dir = config.input_dir
        self.poll_interval_ms = poll_interval_ms
        self.on_ready = on_ready
        self.clipboard_read = clipboard_read
        # Seed from the clipboard at launch so its existing contents aren't captured.
        # This runs before any widget is built: run_capture's PyperclipException handler
        # relies on it.
        self.session = CaptureSession(config.input_dir, seed=clipboard_read())
        self.root = tk.Tk() if root is None else root
        self._build_ui()

    def _build_ui(self) -> None:
        self.root.geometry(WINDOW_GEOMETRY)
        self.root.title(WINDOW_TITLE)
        apply_window_icon(self.root)
        self.root.attributes("-topmost", True)
        self.root.protocol("WM_DELETE_WINDOW", self.close)

        self.status_var = tk.StringVar(value=describe_status(self.session))
        self.status_label = tk.Label(
            self.root,
            textvariable=self.status_var,
            anchor="w",
            justify="left",
            wraplength=460,
        )
        self.status_label.pack(fill=tk.X, padx=8)
        self._default_fg = str(self.status_label.cget("fg"))

        self.discard_button = tk.Button(
            self.root,
            text="Discard first copy",
            command=self.discard_pending,
            state="disabled",
        )
        self.discard_button.pack(anchor="w", padx=8)

        tk.Label(self.root, text="Queued for reading", anchor="w").pack(fill=tk.X, padx=8)
        self.queue_list = tk.Listbox(
            self.root,
            height=QUEUE_LIST_HEIGHT,
            font="TkFixedFont",
            activestyle="none",
        )
        self.queue_list.pack(fill=tk.BOTH, expand=True, padx=8)

        self.totals_var = tk.StringVar(value="Counting queued articles…")
        self.usage_var = tk.StringVar(value="")
        self.warning_var = tk.StringVar(value="")
        for var in (self.totals_var, self.usage_var, self.warning_var):
            tk.Label(
                self.root,
                textvariable=var,
                anchor="w",
                justify="left",
                wraplength=460,
            ).pack(fill=tk.X, padx=8)

    def refresh_status(self) -> None:
        """Show the session's current status line, colour and Discard button state."""
        self.status_var.set(describe_status(self.session))
        color = STATUS_COLORS[status_kind(self.session)]
        self.status_label.config(fg=color or self._default_fg)
        self.discard_button.config(state="normal" if self.session.pending else "disabled")

    def refresh_queue(self) -> None:
        """Re-measure the input directory and show the result."""
        self.show_summary(summarize_queue(self.config))

    def show_summary(self, summary: QueueSummary) -> None:
        """Render a queue summary into the list and the totals, usage and warning labels."""
        self.queue_list.delete(0, tk.END)
        for line in queue_lines(summary):
            self.queue_list.insert(tk.END, line)
        self.totals_var.set(totals_line(summary))
        self.usage_var.set(usage_line(summary))
        self.warning_var.set(summary.warning)

    def discard_pending(self) -> None:
        """Drop a stray first copy and update the display."""
        if self.session.discard_pending():
            self.refresh_status()

    def run(self) -> None:
        """Start polling, schedule `on_ready`, and block until the window is closed."""
        self.root.after(FIRST_REFRESH_DELAY_MS, self.refresh_queue)
        self.check_clipboard()
        if self.on_ready is not None:
            self.root.after(ON_READY_DELAY_MS, self.on_ready)
        self.root.mainloop()

    def check_clipboard(self) -> None:
        """Poll once, then reschedule. This is the only method that touches the event loop."""
        self.poll_clipboard_once()
        self.root.after(self.poll_interval_ms, self.check_clipboard)

    def poll_clipboard_once(self) -> Path | None:
        """
        Consume one clipboard change. Returns the article file written, if a pair completed.

        The first new clipboard text is held; the second completes the pair. The longer one
        is saved as the article body and the shorter one, made filename-safe, becomes the
        filename. A failed save is shown in the status line, not raised.
        """
        step = self.session.offer(self.clipboard_read())
        if step.kind is StepKind.IGNORED:
            return None
        self.refresh_status()
        if step.kind is StepKind.SAVED:
            self.refresh_queue()
            return step.path
        return None

    def close(self) -> None:
        """
        WM_DELETE_WINDOW handler: tear the window down.

        `run_capture` launches the reader once the mainloop has returned, so a reader that
        holds the terminal never runs inside a Tk callback with a dead window on screen.
        """
        self.root.destroy()


def run_capture(
    config: StarlingConfig | None = None,
    *,
    on_ready: Callable[[], None] | None = None,
    launch: Callable[..., LaunchResult] = launch_reader,
    notify: Callable[[str], None] = show_message,
) -> int:
    """
    Open the capture window, block until it closes, then start the reader.

    Returns a process exit code: the reader's own when it ran in this terminal, otherwise
    0 (1 if the window could not be opened).

    `on_ready`, if given, runs once shortly after the window is shown -- the place for
    startup work (the CLI's update check) that should not delay the first paint.
    """
    if tk is None:
        print(
            "Error: could not open the capture window. Starling's capture UI needs "
            "tkinter, which is not installed for this Python interpreter.",
        )
        return 1
    config = config if config is not None else load_config()
    try:
        ensure_directories(config)
    except ConfigError as exc:
        print(f"Error: {exc}")
        return 1
    try:
        window = CaptureWindow(config, on_ready=on_ready)
    except tk.TclError as exc:
        print(
            "Error: could not open the capture window. Starling's capture UI needs a "
            f"graphical display: {exc}",
        )
        return 1
    except pyperclip.PyperclipException:
        # The constructor reads the clipboard before it builds any window.
        print(CLIPBOARD_HELP)
        return 1
    window.run()
    result = launch(confirm=config.capture_confirm)
    if result.outcome is LaunchOutcome.NO_TERMINAL:
        print(NO_TERMINAL_MESSAGE)
        notify(NO_TERMINAL_MESSAGE)
    return result.exit_code


if __name__ == "__main__":
    sys.exit(run_capture())
