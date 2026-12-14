"""Starling's command-line interface."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Sequence

SUBCOMMANDS: Final[tuple[str, ...]] = ("read", "capture", "voices", "usage")

# Flags argparse handles at the top level. Everything else that is not a subcommand
# belongs to the implicit `read`, so `starling --dry-run` == `starling read --dry-run`.
TOP_LEVEL_FLAGS: Final[frozenset[str]] = frozenset({"-h", "--help", "--version"})

EPILOG: Final = """\
examples:
  starling                      synthesize every .txt in the input directory
  starling read --dry-run       report what would be billed, without calling Google
  starling read --confirm       preview the cost, then ask before synthesizing
  starling read --yes           overwrite existing .wav files without prompting
  starling capture [--window]   watch the clipboard (in this terminal, or a window)
  starling voices en-GB         list the voices Google offers for a language
  starling usage                this month's character total
"""


ICON_CREDIT: Final = "Icon art by Sidney Goulet (https://danedear.com), used with permission."


class _VersionAction(argparse.Action):
    """
    `--version`, resolving the version only when the flag is given.

    argparse's own "version" action takes the string at parser-build time, and resolving
    it means importing `importlib.metadata` (~60 ms) on every invocation.
    """

    def __init__(self, option_strings: Sequence[str], dest: str, **kwargs: object) -> None:
        super().__init__(
            option_strings,
            dest,
            nargs=0,
            default=argparse.SUPPRESS,
            help="show program's version number and exit",
            **kwargs,
        )

    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: object,
        option_string: str | None = None,
    ) -> None:
        from starling import __version__  # noqa: PLC0415

        # GNU --version convention: name + version on line 1, credits/notices after.
        print(f"starling {__version__}")
        print(ICON_CREDIT)
        parser.exit()


def _check_for_updates() -> None:
    # Imported lazily: --help and --version never reach this, and capture calls it only
    # once its window is up, or once terminal capture ends.
    from starling.update_check import maybe_notify_update  # noqa: PLC0415

    maybe_notify_update()


def _handle_read(args: argparse.Namespace) -> int:
    # Lazy like every handler: starling.reader pulls in the whole Google TTS stack
    # (~0.7 s), which capture and voices never use.
    from starling.reader import ReadOptions, run_read  # noqa: PLC0415

    return run_read(
        options=ReadOptions(
            assume_yes=args.assume_yes,
            dry_run=args.dry_run,
            confirm=args.confirm,
            input_dir=args.input_dir,
            pause_on_error=args.pause_on_error,
        ),
    )


def _is_interactive() -> bool:
    # pythonw.exe (a windowed shortcut) has no standard streams at all: they are None.
    return all(stream is not None and stream.isatty() for stream in (sys.stdin, sys.stdout))


def _handle_capture(args: argparse.Namespace) -> int:
    # Each front end is imported only when chosen: the terminal one must not load tkinter,
    # and neither may load the Google stack before its first paint (backlog #9).
    from starling.capture_session import CaptureMode, choose_capture_mode  # noqa: PLC0415

    mode = choose_capture_mode(window=args.window, interactive=_is_interactive())
    if mode is CaptureMode.TERMINAL:
        from starling.capture_terminal import run_terminal_capture  # noqa: PLC0415

        return run_terminal_capture(on_finish=_check_for_updates)
    from starling.capture import run_capture  # noqa: PLC0415

    return run_capture(on_ready=_check_for_updates)


def _handle_voices(args: argparse.Namespace) -> int:
    from starling.voices import run_voices  # noqa: PLC0415

    return run_voices(args.language_code)


def _handle_usage(args: argparse.Namespace) -> int:
    from starling.reader import run_usage  # noqa: PLC0415

    return run_usage()


def build_parser() -> argparse.ArgumentParser:
    """Build the `starling` parser. Every subparser sets a `handler` default."""
    parser = argparse.ArgumentParser(
        prog="starling",
        description=(
            "Read saved articles aloud — turn article text into narrated audio "
            "with Google Cloud Text-to-Speech."
        ),
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--version",
        action=_VersionAction,
    )
    # Capture runs the update check itself once its window is showing, so the check's
    # version lookup and background `requests` import do not delay the window.
    parser.set_defaults(defer_update_check=False)
    subparsers = parser.add_subparsers(
        dest="command",
        metavar="{read,capture,voices,usage}",
    )

    read_parser = subparsers.add_parser(
        "read",
        help="Synthesize every .txt in the input directory (the default command).",
    )
    read_parser.add_argument(
        "--input-dir",
        type=Path,
        default=None,
        metavar="PATH",
        help="Directory to read .txt files from. Defaults to STARLING_INPUT_DIR.",
    )
    read_parser.add_argument(
        "-y",
        "--yes",
        "--overwrite",
        dest="assume_yes",
        action="store_true",
        help="Overwrite an existing .wav without asking. Makes the tool scriptable.",
    )
    read_parser.add_argument(
        "--pause-on-error",
        action="store_true",
        help=(
            "If anything failed, wait for Enter before exiting, so a console window "
            "opened just for this run stays readable. `starling capture` passes this."
        ),
    )
    preview_group = read_parser.add_mutually_exclusive_group()
    preview_group.add_argument(
        "--dry-run",
        action="store_true",
        help=(
            "Report what would be synthesized and how many characters it would bill. "
            "Makes no API calls and needs no Google credentials."
        ),
    )
    preview_group.add_argument(
        "--confirm",
        action="store_true",
        help=(
            "Print the --dry-run report first, then ask before synthesizing for real. "
            "Set STARLING_CAPTURE_CONFIRM=true to make `starling capture` use this."
        ),
    )
    read_parser.set_defaults(handler=_handle_read)

    capture_parser = subparsers.add_parser(
        "capture",
        help="Watch the clipboard and save articles into the input directory.",
    )
    capture_parser.add_argument(
        "--window",
        action="store_true",
        help=(
            "Use the always-on-top capture window instead of this terminal. "
            "Chosen automatically when there is no terminal."
        ),
    )
    capture_parser.set_defaults(handler=_handle_capture, defer_update_check=True)

    voices_parser = subparsers.add_parser(
        "voices",
        help="List the Google voices available for a language code.",
    )
    voices_parser.add_argument(
        "language_code",
        nargs="?",
        default=None,
        metavar="LANGUAGE_CODE",
        help="A BCP-47 code such as en-US. Defaults to STARLING_LANGUAGE_CODE.",
    )
    voices_parser.set_defaults(handler=_handle_voices)

    usage_parser = subparsers.add_parser(
        "usage",
        help="Print this month's character total from the usage log.",
    )
    usage_parser.set_defaults(handler=_handle_usage)

    return parser


def apply_default_command(argv: Sequence[str]) -> list[str]:
    """
    Insert the implicit `read` subcommand.

    `starling` and `starling --dry-run` both mean `starling read [...]`. A leading
    top-level flag (-h/--help/--version) is left alone so it reaches the root parser.
    """
    args = list(argv)
    if not args:
        return ["read"]
    if args[0] in SUBCOMMANDS or args[0] in TOP_LEVEL_FLAGS:
        return args
    return ["read", *args]


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for the `starling` console script. Returns a process exit code."""
    raw = sys.argv[1:] if argv is None else list(argv)
    parser = build_parser()
    args = parser.parse_args(apply_default_command(raw))

    # After parse_args on purpose: --help and --version exit inside parse_args, so those
    # stay pure.
    if not args.defer_update_check:
        _check_for_updates()

    try:
        return args.handler(args)
    except KeyboardInterrupt:
        print()
        print("Interrupted.")
        return 130


if __name__ == "__main__":
    sys.exit(main())
