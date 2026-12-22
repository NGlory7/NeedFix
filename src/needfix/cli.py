"""Command line entry point."""

import argparse
import io
import sys
from collections.abc import Sequence
from pathlib import Path

from needfix import __version__, messages
from needfix.files import NeedFixError, read_input
from needfix.identify import identify

EXIT_OK = 0
EXIT_USER_ERROR = 2
EXIT_UNRECOGNISED = 3


def _identify(args: argparse.Namespace) -> int:
    result = identify(read_input(args.file))
    print(messages.identification(result))
    return EXIT_UNRECOGNISED if result.best is None else EXIT_OK


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="needfix", description=messages.DESCRIPTION)
    parser.add_argument("--version", action="version", version=f"needfix {__version__}")
    commands = parser.add_subparsers(dest="command", required=True, help=messages.COMMAND_HELP)

    command = commands.add_parser("identify", help=messages.IDENTIFY_HELP)
    command.add_argument("file", type=Path, metavar="DOSYA", help=messages.FILE_HELP)
    command.set_defaults(run=_identify)
    return parser


def _never_fail_on_output() -> None:
    """Replace letters the console cannot show instead of crashing on them."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="replace")


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line and return the process exit code."""
    _never_fail_on_output()
    args = _build_parser().parse_args(argv)
    try:
        exit_code: int = args.run(args)
    except NeedFixError as error:
        print(messages.error(error), file=sys.stderr)
        return EXIT_USER_ERROR
    return exit_code
