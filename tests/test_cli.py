"""Tests for starling.cli: argument parsing, dispatch, and the console entry point."""

from __future__ import annotations

import importlib.metadata
import os
import pickle
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

import starling
import starling.cli
import starling.update_check
from starling.cli import ICON_CREDIT, apply_default_command, build_parser, main
from starling.reader import ReadOptions

if TYPE_CHECKING:
    from starling.config import StarlingConfig

REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _no_update_check(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Stop every test in this file from touching the real update-check state or network.

    `main()` calls `maybe_notify_update()` unconditionally after `parse_args`, so without
    this every dispatch test below would write to the developer's real AppData state file
    and start a real background thread hitting GitHub. Tests that specifically exercise
    the update-check wiring re-patch this themselves, which simply overrides it further.
    """
    monkeypatch.setattr(
        starling.update_check,
        "maybe_notify_update",
        lambda *_args, **_kwargs: None,
    )


# ---------------------------------------------------------------------------
# apply_default_command
# ---------------------------------------------------------------------------


def test_apply_default_command_empty_argv() -> None:
    assert apply_default_command([]) == ["read"]


@pytest.mark.parametrize(
    "argv",
    [
        pytest.param(["--dry-run"], id="dry_run"),
        pytest.param(["-y"], id="short_yes"),
        pytest.param(["--input-dir", "x"], id="input_dir"),
        pytest.param(["--confirm"], id="confirm"),
    ],
)
def test_apply_default_command_prepends_read_for_bare_flags(argv: list[str]) -> None:
    assert apply_default_command(argv) == ["read", *argv]


@pytest.mark.parametrize(
    "argv",
    [
        pytest.param(["read"], id="read"),
        pytest.param(["capture"], id="capture"),
        pytest.param(["voices", "en-GB"], id="voices"),
        pytest.param(["usage"], id="usage"),
    ],
)
def test_apply_default_command_leaves_subcommands_alone(argv: list[str]) -> None:
    assert apply_default_command(argv) == argv


@pytest.mark.parametrize(
    "argv",
    [
        pytest.param(["--help"], id="help"),
        pytest.param(["-h"], id="short_help"),
        pytest.param(["--version"], id="version"),
    ],
)
def test_apply_default_command_leaves_top_level_flags_alone(argv: list[str]) -> None:
    assert apply_default_command(argv) == argv


def test_apply_default_command_is_case_sensitive_about_subcommand_names() -> None:
    """`READ` is not in SUBCOMMANDS, so it is treated as a bare value, not the subcommand."""
    assert apply_default_command(["READ"]) == ["read", "READ"]


def test_apply_default_command_accepts_a_tuple_not_just_a_list() -> None:
    """Argv is typed as Sequence[str]; a tuple must work the same as a list."""
    assert apply_default_command(("--dry-run",)) == ["read", "--dry-run"]


def test_apply_default_command_does_not_mutate_its_input() -> None:
    original = ["--dry-run"]
    apply_default_command(original)
    assert original == ["--dry-run"]


# ---------------------------------------------------------------------------
# build_parser
# ---------------------------------------------------------------------------


def test_parser_read_defaults() -> None:
    args = build_parser().parse_args(["read"])
    assert args.assume_yes is False
    assert args.dry_run is False
    assert args.input_dir is None


@pytest.mark.parametrize(
    "argv",
    [
        pytest.param(["read", "-y"], id="short"),
        pytest.param(["read", "--yes"], id="long"),
        pytest.param(["read", "--overwrite"], id="overwrite_alias"),
    ],
)
def test_parser_yes_aliases_all_set_assume_yes(argv: list[str]) -> None:
    args = build_parser().parse_args(argv)
    assert args.assume_yes is True


def test_parser_dry_run_flag() -> None:
    args = build_parser().parse_args(["read", "--dry-run"])
    assert args.dry_run is True


def test_parser_input_dir_is_a_path() -> None:
    args = build_parser().parse_args(["read", "--input-dir", "some/dir"])
    assert args.input_dir == Path("some/dir")


def test_parser_voices_language_code_is_optional() -> None:
    assert build_parser().parse_args(["voices"]).language_code is None
    assert build_parser().parse_args(["voices", "en-GB"]).language_code == "en-GB"


@pytest.mark.parametrize(
    "argv",
    [
        pytest.param(["read"], id="read"),
        pytest.param(["capture"], id="capture"),
        pytest.param(["voices"], id="voices"),
        pytest.param(["usage"], id="usage"),
    ],
)
def test_parser_every_subcommand_sets_a_handler(argv: list[str]) -> None:
    namespace = build_parser().parse_args(argv)
    assert hasattr(namespace, "handler")
    assert callable(namespace.handler)


def test_build_parser_returns_an_independent_parser_each_call() -> None:
    """Two build_parser() calls must not share subparser state across each other."""
    first_namespace = build_parser().parse_args(["read"])
    second_namespace = build_parser().parse_args(["voices"])

    assert not hasattr(first_namespace, "language_code")
    assert not hasattr(second_namespace, "assume_yes")


@pytest.mark.parametrize(
    "argv",
    [
        pytest.param(["voices", "-x"], id="option_like_positional_rejected"),
        pytest.param(["voices", "en-GB", "extra"], id="second_positional_rejected"),
    ],
)
def test_parser_voices_rejects_extra_or_option_like_arguments(
    argv: list[str],
) -> None:
    with pytest.raises(SystemExit) as exc_info:
        build_parser().parse_args(argv)
    assert exc_info.value.code == 2


def test_parser_read_has_no_positional_argument() -> None:
    """`read` only takes flags; a bare positional is an unrecognized argument, not a filename."""
    with pytest.raises(SystemExit) as exc_info:
        build_parser().parse_args(["read", "somefile.txt"])
    assert exc_info.value.code == 2


@pytest.mark.parametrize("subcommand", ["read", "capture", "voices", "usage"])
def test_parser_version_flag_is_root_only_not_inherited_by_subparsers(
    subcommand: str,
) -> None:
    """--version is a root-parser flag; placed after a subcommand it is unrecognized."""
    with pytest.raises(SystemExit) as exc_info:
        build_parser().parse_args([subcommand, "--version"])
    assert exc_info.value.code == 2


def test_parser_confirm_flag() -> None:
    """Test that --confirm flag sets confirm=True in ReadOptions."""
    args = build_parser().parse_args(["read", "--confirm"])
    assert args.confirm is True


def test_parser_confirm_and_dry_run_are_mutually_exclusive() -> None:
    """Test that --confirm and --dry-run cannot both be specified."""
    with pytest.raises(SystemExit) as exc_info:
        build_parser().parse_args(["read", "--dry-run", "--confirm"])
    assert exc_info.value.code == 2


def test_parser_read_confirm_defaults_false() -> None:
    """Test that confirm defaults to False when not specified."""
    args = build_parser().parse_args(["read"])
    assert args.confirm is False


# ---------------------------------------------------------------------------
# main() dispatch
# ---------------------------------------------------------------------------


class _Recorder:
    """Records every call and returns a fixed value, standing in for a handler."""

    def __init__(self, return_value: int = 0) -> None:
        self.calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
        self.return_value = return_value

    def __call__(self, *args: Any, **kwargs: Any) -> int:
        self.calls.append((args, kwargs))
        return self.return_value


def test_main_bare_invocation_dispatches_to_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = _Recorder(return_value=42)
    monkeypatch.setattr("starling.reader.run_read", recorder)

    result = main([])

    assert len(recorder.calls) == 1
    assert recorder.calls[0][1] == {"options": ReadOptions()}
    assert result == 42


def test_main_read_passes_options_through(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    recorder = _Recorder()
    monkeypatch.setattr("starling.reader.run_read", recorder)

    main(["read", "--yes", "--dry-run", "--input-dir", str(tmp_path)])

    assert recorder.calls[0][1] == {
        "options": ReadOptions(assume_yes=True, dry_run=True, input_dir=tmp_path),
    }


def test_main_read_confirm_flag_sets_read_option(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test that --confirm flag is passed to ReadOptions."""
    recorder = _Recorder()
    monkeypatch.setattr("starling.reader.run_read", recorder)

    main(["read", "--confirm"])

    assert recorder.calls[0][1] == {
        "options": ReadOptions(confirm=True),
    }


def test_read_pause_on_error_flag_sets_read_options(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test that --pause-on-error is passed to ReadOptions."""
    recorder = _Recorder()
    monkeypatch.setattr("starling.reader.run_read", recorder)

    main(["read", "--pause-on-error"])

    assert recorder.calls[0][1] == {"options": ReadOptions(pause_on_error=True)}


def test_main_bare_confirm_flag_dispatches_same_as_read_confirm(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test that `starling --confirm` (implicit read) matches `starling read --confirm`."""
    recorder = _Recorder()
    monkeypatch.setattr("starling.reader.run_read", recorder)

    main(["--confirm"])

    assert recorder.calls[0][1] == {"options": ReadOptions(confirm=True)}


def test_main_capture_dispatches(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("starling.cli._is_interactive", lambda: False)
    recorder = _Recorder(return_value=7)
    monkeypatch.setattr("starling.capture.run_capture", recorder)

    assert main(["capture"]) == 7
    assert len(recorder.calls) == 1


def test_main_capture_defers_update_check_to_on_ready(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Capture hands the update check to its window instead of running it before Tk starts."""
    monkeypatch.setattr("starling.cli._is_interactive", lambda: False)
    update_recorder = _Recorder()
    monkeypatch.setattr(starling.update_check, "maybe_notify_update", update_recorder)
    capture_recorder = _Recorder()
    monkeypatch.setattr("starling.capture.run_capture", capture_recorder)

    main(["capture"])

    assert update_recorder.calls == []
    on_ready = capture_recorder.calls[0][1]["on_ready"]
    on_ready()
    assert len(update_recorder.calls) == 1


def test_main_capture_interactive_uses_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("starling.cli._is_interactive", lambda: True)
    terminal_recorder = _Recorder(return_value=7)
    window_recorder = _Recorder()
    monkeypatch.setattr("starling.capture_terminal.run_terminal_capture", terminal_recorder)
    monkeypatch.setattr("starling.capture.run_capture", window_recorder)

    assert main(["capture"]) == 7
    assert terminal_recorder.calls[0][1]["on_finish"] is starling.cli._check_for_updates
    assert window_recorder.calls == []


def test_main_capture_window_flag_forces_window(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("starling.cli._is_interactive", lambda: True)
    terminal_recorder = _Recorder()
    window_recorder = _Recorder(return_value=4)
    monkeypatch.setattr("starling.capture_terminal.run_terminal_capture", terminal_recorder)
    monkeypatch.setattr("starling.capture.run_capture", window_recorder)

    assert main(["capture", "--window"]) == 4
    assert terminal_recorder.calls == []
    assert len(window_recorder.calls) == 1


@pytest.mark.parametrize(
    ("argv", "target"),
    [
        (["voices"], "starling.voices.run_voices"),
        (["usage"], "starling.reader.run_usage"),
    ],
)
def test_main_voices_and_usage_check_for_updates_before_dispatch(
    argv: list[str],
    target: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Non-read, non-capture subcommands still run the update check exactly once."""
    recorder = _Recorder()
    monkeypatch.setattr(starling.update_check, "maybe_notify_update", recorder)
    monkeypatch.setattr(target, lambda *_args, **_kwargs: 0)

    main(argv)

    assert len(recorder.calls) == 1


def test_main_voices_dispatches_with_language_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = _Recorder()
    monkeypatch.setattr("starling.voices.run_voices", recorder)

    main(["voices", "en-GB"])

    assert recorder.calls == [(("en-GB",), {})]


def test_main_usage_dispatches(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _Recorder(return_value=3)
    monkeypatch.setattr("starling.reader.run_usage", recorder)

    assert main(["usage"]) == 3
    assert len(recorder.calls) == 1


def test_main_propagates_nonzero_exit_code(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _Recorder(return_value=1)
    monkeypatch.setattr("starling.reader.run_read", recorder)

    assert main([]) == 1


def test_main_keyboard_interrupt_returns_130(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def _raise(**_kwargs: Any) -> int:
        raise KeyboardInterrupt

    monkeypatch.setattr("starling.reader.run_read", _raise)

    result = main([])

    assert result == 130
    assert "Interrupted." in capsys.readouterr().out


def test_main_unknown_subcommand_exits_two() -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["frobnicate"])
    assert exc_info.value.code == 2


def test_main_none_argv_reads_sys_argv(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`main()` with no argv falls back to sys.argv[1:], not an empty list."""
    recorder = _Recorder()
    monkeypatch.setattr("starling.reader.run_read", recorder)
    monkeypatch.setattr(sys, "argv", ["starling", "--dry-run"])

    main()

    assert recorder.calls[0][1] == {"options": ReadOptions(dry_run=True)}


def test_main_keyboard_interrupt_during_parsing_is_not_caught(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Document the documented boundary: only args.handler(args) is wrapped in try/except.

    A KeyboardInterrupt raised by parser.parse_args() itself (e.g. Ctrl+C while argparse
    is still working) must propagate uncaught, unlike one raised from inside a handler.
    """

    def _raise(_self: object, _argv: object = None) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(
        starling.cli.argparse.ArgumentParser,
        "parse_args",
        _raise,
    )

    with pytest.raises(KeyboardInterrupt):
        main(["read"])


def test_main_unknown_flag_exits_two() -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["--nope"])
    assert exc_info.value.code == 2


def test_main_version_prints_package_version(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["--version"])
    assert exc_info.value.code == 0
    lines = capsys.readouterr().out.splitlines()
    # Line 1 stays machine-parseable; the artist credit follows it (GNU --version convention).
    assert lines == [f"starling {starling.__version__}", ICON_CREDIT]


def test_main_help_lists_version_flag(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """_VersionAction must still supply --help's own help text, not just handle --version."""
    with pytest.raises(SystemExit) as exc_info:
        main(["--help"])
    assert exc_info.value.code == 0
    out = capsys.readouterr().out
    assert "--version" in out
    assert "version number" in out


def test_main_help_exits_zero_and_lists_all_subcommands(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["--help"])
    assert exc_info.value.code == 0
    out = capsys.readouterr().out
    for subcommand in ("read", "capture", "voices", "usage"):
        assert subcommand in out


# ---------------------------------------------------------------------------
# Process-boundary behavior
# ---------------------------------------------------------------------------


def test_read_does_not_import_tkinter() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import starling.cli, sys; sys.exit('tkinter' in sys.modules)",
        ],
        check=False,
        timeout=30,
    )
    assert result.returncode == 0


def test_capture_does_not_import_reader_or_version_metadata() -> None:
    """
    `starling capture` must not load the Google TTS stack or importlib.metadata.

    Together they were ~0.8 s of the capture window's startup (docs/BACKLOG.md #9). A
    subprocess, because this test process has already imported starling.reader.
    """
    code = (
        "import sys, starling.capture, starling.cli\n"
        "starling.capture.run_capture = lambda **_kwargs: 0\n"
        "starling.cli.main(['capture'])\n"
        "heavy = ('starling.reader', 'google.cloud.texttospeech', 'requests', "
        "'importlib.metadata')\n"
        "print(','.join(m for m in heavy if m in sys.modules))\n"
    )
    result = subprocess.run(  # noqa: S603 - fixed argv built from literals above
        [sys.executable, "-c", code],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == ""


def test_capture_terminal_import_is_light() -> None:
    """The terminal front end loads neither tkinter nor the Google stack (subprocess)."""
    code = (
        "import sys, starling.capture_terminal\n"
        "print('tkinter' in sys.modules, 'starling.reader' in sys.modules)\n"
    )
    result = subprocess.run(  # noqa: S603 - fixed argv built from literals above
        [sys.executable, "-c", code],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "False False"


def test_summarize_queue_does_not_import_reader(tmp_config: StarlingConfig) -> None:
    """
    Capture's queue summary loads `starling.billing`, never the Google stack (subprocess).

    Through `starling.reader` it cost 1-2 s, during which terminal capture did not poll the
    clipboard and the capture window froze. The config crosses the boundary as a pickle.
    """
    (tmp_config.input_dir / "a.txt").write_text("An article worth $1,300 million.", "utf-8")
    code = (
        "import pickle, sys\n"
        "from starling.capture_session import summarize_queue\n"
        "summary = summarize_queue(pickle.loads(sys.stdin.buffer.read()))\n"
        "heavy = ('starling.reader', 'google.cloud.texttospeech', 'grpc')\n"
        "loaded = [m for m in heavy if m in sys.modules]\n"
        "print(len(summary.articles), ','.join(loaded))\n"
    )
    result = subprocess.run(  # noqa: S603 - fixed argv built from literals above
        [sys.executable, "-c", code],
        input=pickle.dumps(tmp_config),
        check=False,
        capture_output=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    assert result.stdout.decode().split() == ["1"]


def test_console_script_is_declared_in_pyproject() -> None:
    data = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert data["project"]["scripts"]["starling"] == "starling.cli:main"


def test_console_script_entry_point_is_installed() -> None:
    entry_points = importlib.metadata.entry_points(group="console_scripts")
    matches = [ep for ep in entry_points if ep.name == "starling"]
    if not matches:
        pytest.skip("starling not installed; bare source checkout")
    assert matches[0].value == "starling.cli:main"


def test_python_dash_m_starling_help_works() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "starling", "--help"],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0
    assert "usage: starling" in result.stdout


def test_python_dash_m_starling_read_on_empty_dir(tmp_path: Path) -> None:
    env = {
        **{k: v for k, v in os.environ.items() if not k.startswith("STARLING_")},
        "STARLING_HOME": str(tmp_path),
        "STARLING_INPUT_DIR": str(tmp_path),
        # This is a real subprocess, so the in-process _no_update_check autouse fixture
        # can't reach it -- opt out for real, or this test hits GitHub and writes to the
        # developer's real AppData state file on every run.
        "STARLING_UPDATE_CHECK": "false",
    }
    result = subprocess.run(
        [sys.executable, "-m", "starling", "read"],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
        env=env,
    )
    assert result.returncode == 0
    assert result.stdout.strip() == "No text files found."


# ---------------------------------------------------------------------------
# Update-check wiring
# ---------------------------------------------------------------------------


def test_main_checks_for_updates_before_dispatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = _Recorder()
    monkeypatch.setattr(starling.update_check, "maybe_notify_update", recorder)
    monkeypatch.setattr("starling.reader.run_read", lambda **_kwargs: 0)

    main(["read", "--dry-run"])

    assert len(recorder.calls) == 1


def test_version_flag_does_not_check_for_updates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = _Recorder()
    monkeypatch.setattr(starling.update_check, "maybe_notify_update", recorder)

    with pytest.raises(SystemExit):
        main(["--version"])

    assert recorder.calls == []


def test_pyproject_declares_requests() -> None:
    data = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    dependencies = data["project"]["dependencies"]
    assert any(dep.startswith("requests") for dep in dependencies)


@pytest.mark.parametrize("missing", ["stdin", "stdout"])
def test_main_capture_without_standard_streams_uses_window(
    monkeypatch: pytest.MonkeyPatch,
    missing: str,
) -> None:
    """Under pythonw.exe the streams are None; capture must still open its window."""
    monkeypatch.setattr(f"sys.{missing}", None)
    recorder = _Recorder(return_value=4)
    monkeypatch.setattr("starling.capture.run_capture", recorder)

    assert main(["capture"]) == 4
    assert len(recorder.calls) == 1
