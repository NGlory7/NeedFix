"""Command line entry point."""

import argparse
from collections.abc import Sequence

from needfix import __version__, messages


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="needfix", description=messages.DESCRIPTION)
    parser.add_argument("--version", action="version", version=f"needfix {__version__}")
    parser.add_subparsers(dest="command", required=True, help=messages.COMMAND_HELP)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line and return the process exit code."""
    _build_parser().parse_args(argv)
    return 0
