"""
Behavioral tests for launch.py: where and how the reader is started.

Nothing here starts a process: `launch_reader` takes `popen`, `run`, `which`,
`has_terminal` and `platform` for exactly this.
"""

from __future__ import annotations

import io
import os
import shlex
import subprocess
import sys
from typing import TYPE_CHECKING, Any

import pytest

from starling.launch import (
    LaunchOutcome,
    LaunchResult,
    applescript_string,
    console_executable,
    launch_reader,
    macos_terminal_argv,
    owns_foreground_terminal,
    reader_argv,
)

if TYPE_CHECKING:
    from pathlib import Path


READ: list[str] = [sys.executable, "-m", "starling", "read"]


class FakeSpawn:
    """Stand in for `popen`/`run`: record each call, then return or raise as told."""

    def __init__(self, *, returncode: int = 0, raises: BaseException | None = None) -> None:
        self.calls: list[tuple[list[str], dict[str, Any]]] = []
        self.returncode = returncode
        self.raises = raises

    def __call__(self, argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        self.calls.append((argv, kwargs))
        if self.raises is not None:
            raise self.raises
        return subprocess.CompletedProcess(argv, self.returncode)


def _which(*found: str) -> Any:
    return lambda name: f"/usr/bin/{name}" if name in found else None


def _no_terminal() -> bool:
    return False


def _has_terminal() -> bool:
    return True


# ---------------------------------------------------------------------------
# reader_argv
# ---------------------------------------------------------------------------


def test_reader_argv_orders_pause_then_confirm() -> None:
    """Test the full argv, flag order included."""
    assert reader_argv(confirm=True, pause_on_error=True) == [
        *READ,
        "--pause-on-error",
        "--confirm",
    ]


def test_reader_argv_bare() -> None:
    """Test that with both flags off the argv ends at the subcommand."""
    assert reader_argv(confirm=False, pause_on_error=False) == READ


# ---------------------------------------------------------------------------
# launch_reader: Windows
# ---------------------------------------------------------------------------

WINDOWS_ONLY = pytest.mark.skipif(
    sys.platform != "win32",
    reason=(
        "subprocess.CREATE_NEW_CONSOLE is bound by the real subprocess module only "
        "on an actual Windows interpreter; monkeypatching sys.platform can't create "
        "it, so this branch is only genuinely exercisable on a real win32 runner."
    ),
)


@WINDOWS_ONLY
def test_launch_windows_new_console() -> None:
    """Test the win32 branch: CREATE_NEW_CONSOLE flag and exact argv."""
    popen = FakeSpawn()

    result = launch_reader(platform="win32", popen=popen)

    assert popen.calls == [
        ([*READ, "--pause-on-error"], {"creationflags": subprocess.CREATE_NEW_CONSOLE}),
    ]
    assert result == LaunchResult(LaunchOutcome.NEW_CONSOLE)


@WINDOWS_ONLY
def test_launch_windows_never_checks_terminal() -> None:
    """Test that Windows opens a new console without asking about the current terminal."""

    def exploding() -> bool:
        raise AssertionError

    result = launch_reader(platform="win32", has_terminal=exploding, popen=FakeSpawn())

    assert result.outcome is LaunchOutcome.NEW_CONSOLE


@WINDOWS_ONLY
def test_launch_windows_passes_confirm() -> None:
    """Test that confirm=True reaches the new console, so nothing is billed unasked."""
    popen = FakeSpawn()

    launch_reader(confirm=True, platform="win32", popen=popen)

    assert popen.calls[0][0] == [*READ, "--pause-on-error", "--confirm"]


# ---------------------------------------------------------------------------
# launch_reader: POSIX, same terminal
# ---------------------------------------------------------------------------


def test_launch_same_terminal_waits_and_returns_reader_code() -> None:
    """Test that a foreground terminal runs the reader in place, without the pause flag."""
    run = FakeSpawn(returncode=3)
    popen = FakeSpawn()

    result = launch_reader(platform="linux", has_terminal=_has_terminal, run=run, popen=popen)

    assert run.calls == [(READ, {"check": False})]
    assert popen.calls == []
    assert result == LaunchResult(LaunchOutcome.SAME_TERMINAL, 3)


def test_launch_same_terminal_passes_confirm() -> None:
    """Test that confirm=True reaches the same-terminal reader."""
    run = FakeSpawn()

    launch_reader(confirm=True, platform="linux", has_terminal=_has_terminal, run=run)

    assert run.calls[0][0] == [*READ, "--confirm"]


def test_launch_same_terminal_ctrl_c_returns_130() -> None:
    """Test that Ctrl-C during the read exits like a shell instead of with a traceback."""
    run = FakeSpawn(raises=KeyboardInterrupt())

    result = launch_reader(platform="linux", has_terminal=_has_terminal, run=run)

    assert result == LaunchResult(LaunchOutcome.SAME_TERMINAL, 130)


# ---------------------------------------------------------------------------
# launch_reader: Linux, new terminal
# ---------------------------------------------------------------------------


def test_launch_linux_new_terminal_first_found_wins() -> None:
    """Test that the earlier LINUX_TERMINALS entry is preferred."""
    popen = FakeSpawn()

    result = launch_reader(
        platform="linux",
        has_terminal=_no_terminal,
        which=_which("xterm", "x-terminal-emulator"),
        popen=popen,
    )

    assert popen.calls == [
        (["/usr/bin/x-terminal-emulator", "-e", *READ, "--pause-on-error"], {}),
    ]
    assert result == LaunchResult(LaunchOutcome.NEW_TERMINAL)


def test_launch_linux_gnome_terminal_uses_double_dash() -> None:
    """Test that gnome-terminal gets `--`, not `-e`."""
    popen = FakeSpawn()

    launch_reader(
        platform="linux",
        has_terminal=_no_terminal,
        which=_which("gnome-terminal"),
        popen=popen,
    )

    assert popen.calls[0][0][1] == "--"


def test_launch_linux_no_emulator() -> None:
    """Test that finding no emulator starts nothing."""
    popen = FakeSpawn()

    result = launch_reader(platform="linux", has_terminal=_no_terminal, which=_which(), popen=popen)

    assert popen.calls == []
    assert result == LaunchResult(LaunchOutcome.NO_TERMINAL)


def test_launch_linux_popen_oserror() -> None:
    """Test that an emulator that cannot be executed counts as no terminal."""
    result = launch_reader(
        platform="linux",
        has_terminal=_no_terminal,
        which=_which("xterm"),
        popen=FakeSpawn(raises=FileNotFoundError()),
    )

    assert result == LaunchResult(LaunchOutcome.NO_TERMINAL)


# ---------------------------------------------------------------------------
# launch_reader: macOS, new terminal
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("run", "outcome"),
    [
        pytest.param(FakeSpawn(), LaunchOutcome.NEW_TERMINAL, id="new_terminal"),
        pytest.param(FakeSpawn(returncode=1), LaunchOutcome.NO_TERMINAL, id="denied"),
        pytest.param(
            FakeSpawn(raises=FileNotFoundError()), LaunchOutcome.NO_TERMINAL, id="missing"
        ),
    ],
)
def test_launch_macos(run: FakeSpawn, outcome: LaunchOutcome) -> None:
    """Test that osascript is awaited and its failure reported."""
    result = launch_reader(platform="darwin", has_terminal=_no_terminal, run=run)

    argv, kwargs = run.calls[0]
    assert argv[0] == "osascript"
    assert kwargs == {"check": False, "capture_output": True}
    assert result == LaunchResult(outcome)


def test_launch_macos_command_keeps_pause_and_confirm() -> None:
    """Test that the reader command handed to Terminal.app carries both flags."""
    run = FakeSpawn()

    launch_reader(confirm=True, platform="darwin", has_terminal=_no_terminal, run=run)

    assert run.calls[0][0] == macos_terminal_argv([*READ, "--pause-on-error", "--confirm"])


def test_launch_defaults_to_the_running_platform(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test the production call shape: no `platform`, so sys.platform is read at call time."""
    monkeypatch.setattr(sys, "platform", "darwin")
    run = FakeSpawn()

    launch_reader(has_terminal=_no_terminal, run=run)

    assert run.calls[0][0][0] == "osascript"


def test_applescript_string_escapes_backslash_and_quote() -> None:
    """Test that backslashes are escaped once, before quotes are."""
    assert applescript_string('a"b\\c') == '"a\\"b\\\\c"'


def test_macos_terminal_argv_round_trips_awkward_paths() -> None:
    """Test that spaces and quotes survive both the AppleScript and the shell quoting."""
    command = ["/Users/x/my py's/python", "-m", "starling"]

    statement = macos_terminal_argv(command)[2]

    literal = statement.removeprefix('tell application "Terminal" to do script ')
    unescaped = literal[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    assert shlex.split(unescaped) == command


# ---------------------------------------------------------------------------
# owns_foreground_terminal
# ---------------------------------------------------------------------------


class FakeTty(io.StringIO):
    def isatty(self) -> bool:
        return True

    def fileno(self) -> int:
        return 0


@pytest.mark.parametrize(
    "stdin",
    [pytest.param(None, id="no_stdin"), pytest.param(io.StringIO(), id="not_a_tty")],
)
def test_owns_foreground_terminal_false_without_a_tty(
    monkeypatch: pytest.MonkeyPatch, stdin: io.StringIO | None
) -> None:
    """Test that a missing or redirected stdin is not a terminal."""
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "stdin", stdin)

    assert owns_foreground_terminal() is False


@pytest.mark.parametrize(
    ("foreground_group", "expected"),
    [pytest.param(7, True, id="foreground"), pytest.param(1, False, id="background_job")],
)
def test_owns_foreground_terminal_compares_process_groups(
    monkeypatch: pytest.MonkeyPatch, foreground_group: int, *, expected: bool
) -> None:
    """Test that a tty counts only when this process group is its foreground group."""
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "stdin", FakeTty())
    # raising=False: neither function exists in the os module on Windows.
    monkeypatch.setattr(os, "tcgetpgrp", lambda _fd: foreground_group, raising=False)
    monkeypatch.setattr(os, "getpgrp", lambda: 7, raising=False)

    assert owns_foreground_terminal() is expected


def test_owns_foreground_terminal_tcgetpgrp_oserror(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that a tty that cannot be queried counts as no terminal."""

    def failing(_fd: int) -> int:
        raise OSError

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "stdin", FakeTty())
    monkeypatch.setattr(os, "tcgetpgrp", failing, raising=False)
    monkeypatch.setattr(os, "getpgrp", lambda: 7, raising=False)

    assert owns_foreground_terminal() is False


# ---------------------------------------------------------------------------
# console_executable
# ---------------------------------------------------------------------------


def test_console_executable_swaps_pythonw_for_python(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Test that a sibling python.exe is swapped in for pythonw.exe on Windows."""
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "executable", str(tmp_path / "pythonw.exe"))
    (tmp_path / "python.exe").touch()

    assert console_executable() == str(tmp_path / "python.exe")


def test_console_executable_keeps_pythonw_when_no_sibling_python(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Test that pythonw.exe is returned unchanged when no sibling python.exe exists."""
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "executable", str(tmp_path / "pythonw.exe"))

    assert console_executable() == str(tmp_path / "pythonw.exe")


def test_console_executable_is_identity_off_windows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test that non-Windows platforms never attempt the pythonw.exe swap."""
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "executable", "/usr/bin/pythonw.exe")

    assert console_executable() == "/usr/bin/pythonw.exe"


def test_console_executable_matches_pythonw_name_case_insensitively(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Test that a mixed-case 'PythonW.EXE' basename still triggers the swap."""
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "executable", str(tmp_path / "PythonW.EXE"))
    (tmp_path / "python.exe").touch()

    assert console_executable() == str(tmp_path / "python.exe")


def test_console_executable_no_swap_when_already_console_interpreter(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Test that an already-console interpreter (not pythonw.exe) is returned unchanged."""
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "executable", str(tmp_path / "python.exe"))

    assert console_executable() == str(tmp_path / "python.exe")


def test_console_executable_accepts_a_directory_named_like_the_sibling(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Document a boundary defect: the sibling check uses exists(), not is_file().

    If a *directory* happens to be named "python.exe" next to pythonw.exe, ``Path.exists()``
    returns True for it just as it would for a real file, so ``console_executable`` swaps in
    a path that is not actually executable instead of falling back to pythonw.exe. Launching
    ``subprocess.Popen`` against that path would fail confusingly later, rather than at this
    well-defined check.
    """
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "executable", str(tmp_path / "pythonw.exe"))
    (tmp_path / "python.exe").mkdir()

    assert console_executable() == str(tmp_path / "python.exe")
