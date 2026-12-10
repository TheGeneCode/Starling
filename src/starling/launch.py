"""
Start the reader where the user can see it, once the capture window has closed.

Four outcomes, chosen by platform and by whether capture owns the foreground of a terminal:
- Windows: a new console window (``NEW_CONSOLE``), exactly as before this module existed.
- POSIX with a foreground terminal: the reader runs in that same terminal and capture waits
  for it, returning the reader's exit code (``SAME_TERMINAL``).
- POSIX without one: a new Terminal.app window on macOS, or the first terminal emulator found
  on ``PATH`` on Linux (``NEW_TERMINAL``).
- None of those available: ``NO_TERMINAL``; the caller tells the user the reader did not start.

Stdlib only, so importing it from ``capture`` adds nothing to ``cli``'s lazy-import budget.
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence


class LaunchOutcome(StrEnum):
    """Where the reader was started, if anywhere."""

    NEW_CONSOLE = "new-console"
    SAME_TERMINAL = "same-terminal"
    NEW_TERMINAL = "new-terminal"
    NO_TERMINAL = "no-terminal"


@dataclass(frozen=True, slots=True)
class LaunchResult:
    """
    The outcome of `launch_reader`.

    ``exit_code`` is the reader's own exit code for ``SAME_TERMINAL`` and 0 for every other
    outcome: capture cannot know the result of a reader running detached in another window.
    """

    outcome: LaunchOutcome
    exit_code: int = 0


# What a shell reports for a process ended by Ctrl-C (128 + SIGINT).
SIGINT_EXIT_CODE: Final = 130

# Tried in order: (executable, flags between it and the command). `-e`, `-x` and `--` each
# take the rest of argv as the command to run.
LINUX_TERMINALS: Final[tuple[tuple[str, tuple[str, ...]], ...]] = (
    # Debian/Ubuntu alternatives entry -- honours the user's chosen emulator.
    ("x-terminal-emulator", ("-e",)),
    ("gnome-terminal", ("--",)),
    ("konsole", ("-e",)),
    ("xfce4-terminal", ("-x",)),
    ("xterm", ("-e",)),
)


def console_executable() -> str:
    """
    Return an interpreter that owns a console.

    Launching the reader from pythonw.exe (the historical .pyw entry point) gives it
    CREATE_NEW_CONSOLE but no console to write to, so the spinner and the overwrite
    prompt go nowhere. Swap in the sibling python.exe when there is one.
    """
    executable = Path(sys.executable)
    if sys.platform == "win32" and executable.name.lower() == "pythonw.exe":
        candidate = executable.with_name("python.exe")
        if candidate.exists():
            return str(candidate)
    return sys.executable


def reader_argv(*, confirm: bool, pause_on_error: bool) -> list[str]:
    """
    Return the argv that runs ``starling read`` with this app's own interpreter.

    ``pause_on_error`` keeps a window the reader was given open when something failed;
    ``confirm`` makes it print the dry-run cost report and ask before it bills anything.
    """
    argv = [console_executable(), "-m", "starling", "read"]
    if pause_on_error:
        argv.append("--pause-on-error")
    if confirm:
        argv.append("--confirm")
    return argv


def owns_foreground_terminal() -> bool:
    """
    Return whether this process is in the foreground process group of its stdin's terminal.

    ``isatty()`` alone is not enough: a backgrounded job (``starling capture &``) still has
    a tty, but a child reading from it is stopped with SIGTTIN, so the reader's prompts
    would hang. Only the foreground process group may read the terminal.
    """
    # Keeps os.getpgrp/tcgetpgrp unreachable for the Windows-pinned type check.
    if sys.platform == "win32":
        return False
    stdin = sys.stdin
    if stdin is None or not stdin.isatty():
        return False
    try:
        return os.tcgetpgrp(stdin.fileno()) == os.getpgrp()
    except OSError:
        return False


def applescript_string(text: str) -> str:
    """
    Quote ``text`` as an AppleScript string literal.

    The backslash is escaped first, so the backslashes added in front of quotes are not
    themselves doubled.
    """
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def macos_terminal_argv(command: Sequence[str]) -> list[str]:
    """
    Return an ``osascript`` argv that runs ``command`` in a new Terminal.app window.

    Terminal.app runs the command in the user's login shell, so variables exported only in
    capture's own environment (not in ``.env`` or the shell profile) are not seen by the
    reader. ``.env`` is unaffected: ``load_dotenv()`` locates it from ``config.py``, not
    from the working directory.
    """
    script = applescript_string(shlex.join(command))
    return [
        "osascript",
        "-e",
        f'tell application "Terminal" to do script {script}',
        "-e",
        'tell application "Terminal" to activate',
    ]


def linux_terminal_argv(
    command: Sequence[str],
    *,
    which: Callable[[str], str | None] = shutil.which,
) -> list[str] | None:
    """
    Return an argv that runs ``command`` in the first terminal emulator found, else None.

    Emulators are tried in `LINUX_TERMINALS` order.
    """
    for name, flags in LINUX_TERMINALS:
        found = which(name)
        if found is not None:
            return [found, *flags, *command]
    return None


def launch_reader(
    *,
    confirm: bool = False,
    platform: str | None = None,
    has_terminal: Callable[[], bool] = owns_foreground_terminal,
    which: Callable[[str], str | None] = shutil.which,
    popen: Callable[..., object] = subprocess.Popen,
    run: Callable[..., subprocess.CompletedProcess[bytes]] = subprocess.run,
) -> LaunchResult:
    """
    Start ``starling read`` where the user can see it, and report where that was.

    ``platform`` defaults to ``sys.platform`` read at call time. The same-terminal run
    omits ``--pause-on-error`` (the user's own terminal stays open anyway); every
    new-console or new-terminal run keeps it, because those windows may close on exit.
    """
    # Every argv below is this app's own interpreter and module (or a terminal found on PATH
    # wrapping it), never user input. Ruff's S603 does not see calls through the injected
    # `popen`/`run` seams, so no `noqa` is needed (one would trip RUF100).
    platform = sys.platform if platform is None else platform
    if platform == "win32":
        popen(
            reader_argv(confirm=confirm, pause_on_error=True),
            creationflags=subprocess.CREATE_NEW_CONSOLE,
        )
        return LaunchResult(LaunchOutcome.NEW_CONSOLE)
    if has_terminal():
        try:
            completed = run(reader_argv(confirm=confirm, pause_on_error=False), check=False)
        except KeyboardInterrupt:  # Ctrl-C reaches the reader too; exit like a shell would
            return LaunchResult(LaunchOutcome.SAME_TERMINAL, SIGINT_EXIT_CODE)
        return LaunchResult(LaunchOutcome.SAME_TERMINAL, completed.returncode)
    command = reader_argv(confirm=confirm, pause_on_error=True)
    if platform == "darwin":
        try:
            # Waits: osascript returns once Terminal has the command, or fails (e.g. the
            # Automation permission was denied, error -1743) -- only waiting can see that.
            completed = run(macos_terminal_argv(command), check=False, capture_output=True)
        except OSError:
            return LaunchResult(LaunchOutcome.NO_TERMINAL)
        ok = completed.returncode == 0
        return LaunchResult(LaunchOutcome.NEW_TERMINAL if ok else LaunchOutcome.NO_TERMINAL)
    argv = linux_terminal_argv(command, which=which)
    if argv is None:
        return LaunchResult(LaunchOutcome.NO_TERMINAL)
    try:
        # Does not wait: an emulator like xterm lives as long as its window.
        popen(argv)
    except OSError:
        return LaunchResult(LaunchOutcome.NO_TERMINAL)
    return LaunchResult(LaunchOutcome.NEW_TERMINAL)
