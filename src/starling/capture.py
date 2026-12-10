"""
The clipboard-capture window: watch the clipboard, refine what is copied, save articles.

Importing this module has no side effects. Construct CaptureWindow (or call run_capture)
to build the Tk window; nothing is created, polled, or written until then. tkinter itself
is optional at import time -- it ships with the OS/interpreter rather than pip, so a
uv-managed interpreter (CI's ubuntu-latest runners, for one) may not have it. ``tk`` is
None in that case; only the GUI entry points (run_capture, CaptureWindow, update_entry,
apply_window_icon) need it, and they fail with a clear message instead of at import time.
Once the window has closed, `starling.launch` starts the reader.
"""

from __future__ import annotations

import contextlib
import re
import sys
from importlib.resources import as_file, files
from typing import TYPE_CHECKING, Final

import pyperclip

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
WINDOW_GEOMETRY: Final = "500x90"
WINDOW_TITLE: Final = "Starling Capture"
ENTRY_MAX_LENGTH: Final = 92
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


def make_filename_ready(filename: str) -> str:
    valid_chars = "-_.() abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
    return re.sub(r"[^" + valid_chars + "]", "", filename)


def refine_text(text: str) -> str:
    # Windows clipboard text already ends lines with \r\n; text-mode write_text would turn
    # each \n into \r\n again, saving \r\r\n.
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"\[\d+\]", "", text)
    discard_after_strings = ["Related:"]
    discard_after_lines = ["For more", "THE LATEST NEWS"]
    # Find the first occurrence of any discard string in the text
    discard_index = min(
        [text.find(s) for s in discard_after_strings],
    )  # -1 if none found
    if discard_index >= 0:
        text = text[:discard_index]

    # Search for whole lines that are not wanted and discard everything after
    lines = text.splitlines(keepends=True)
    text = ""
    for line in lines:
        if line.strip() in discard_after_lines:
            break
        text += line

    return text


def shorten_text(text: str, max_length: int = ENTRY_MAX_LENGTH) -> str:
    """
    Shorten text to a maximum length, adding ellipsis if truncated.

    Args:
        text: The text to shorten.
        max_length: The maximum allowed length (default: 92).

    Returns:
        The shortened text with ellipsis if it exceeds the limit.
    """
    if len(text) <= max_length:
        return text
    return text[: max_length - 3] + "..."


def update_entry(entry: tk.Entry, text: str) -> None:
    """
    Update the content of a disabled entry widget.

    Args:
        entry: The entry widget to update.
        text: The text to insert into the entry.
    """
    entry.config(state="normal")
    entry.delete(0, tk.END)
    entry.insert(0, shorten_text(text))
    entry.config(state="disabled")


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
        self.previous_clipboard = clipboard_read()
        self.first_text = ""
        self.second_text = ""
        self.root = tk.Tk() if root is None else root
        self._build_ui()

    def _build_ui(self) -> None:
        self.root.geometry(WINDOW_GEOMETRY)
        self.root.title(WINDOW_TITLE)
        apply_window_icon(self.root)
        self.root.attributes("-topmost", True)
        self.root.protocol("WM_DELETE_WINDOW", self.close)

        tk.Label(self.root, text="Variable 1:").pack(anchor="w")
        self.entry1 = tk.Entry(self.root, state="disabled")
        self.entry1.pack(anchor="w", fill=tk.X)

        tk.Label(self.root, text="Variable 2:").pack(anchor="w")
        self.entry2 = tk.Entry(self.root, state="disabled")
        self.entry2.pack(anchor="w", fill=tk.X)

    def run(self) -> None:
        """Start polling, schedule `on_ready`, and block until the window is closed."""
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

        The first new clipboard text fills slot 1, the second fills slot 2. Once both are
        filled the longer one is saved as the article body and the shorter one, made
        filename-safe, becomes the filename; both slots are then cleared.
        """
        text = self.clipboard_read()
        if not text or text == self.previous_clipboard:
            return None
        self.previous_clipboard = text

        text = refine_text(text)
        if not self.first_text:
            self.first_text = text
            update_entry(self.entry1, text)
        elif not self.second_text:
            self.second_text = text
            update_entry(self.entry2, text)

        if self.first_text and self.second_text:
            return self._save_pair()
        return None

    def _save_pair(self) -> Path:
        long_text, short_text = (
            (self.first_text, self.second_text)
            if len(self.first_text) > len(self.second_text)
            else (self.second_text, self.first_text)
        )
        output_path = self.output_dir / f"{make_filename_ready(short_text)}.txt"
        output_path.write_text(long_text, encoding="utf-8")
        self.first_text = ""
        self.second_text = ""
        update_entry(self.entry1, "")
        update_entry(self.entry2, "")
        return output_path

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
