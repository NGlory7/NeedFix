"""Command line entry point."""

import argparse
import io
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from needfix import __version__, messages
from needfix.bench import iter_cases, run_bench
from needfix.corrupt import CorruptionOptions, corrupt
from needfix.files import NeedFixError, check_output, read_input, write_output
from needfix.identify import FileType, identify
from needfix.report import render_text, scan, to_json

EXIT_OK = 0
EXIT_DAMAGED = 1
EXIT_USER_ERROR = 2
EXIT_UNRECOGNISED = 3


def _identify(args: argparse.Namespace) -> int:
    result = identify(read_input(args.file))
    print(messages.identification(result))
    return EXIT_UNRECOGNISED if result.best is None else EXIT_OK


def _corrupt(args: argparse.Namespace) -> int:
    source: Path = args.file
    output: Path = args.output or source.with_name(f"{source.stem}.corrupt")
    truth_path = output.with_name(f"{output.name}.truth.json")
    options = CorruptionOptions(
        seed=args.seed,
        insertions=args.count,
        min_length=args.min,
        max_length=args.max,
        damage_header=args.header,
    )
    result = corrupt(read_input(source), options)
    truth = {"seed": args.seed, "source": source.name, **result.truth()}
    # Check both outputs first, so that a refusal leaves nothing half done.
    for path in (output, truth_path):
        check_output(path, source=source, force=args.force)
    write_output(output, result.data, source=source, force=args.force)
    write_output(truth_path, _json_bytes(truth), source=source, force=args.force)
    junk = sum(insertion.length for insertion in result.insertions)
    changed = len(result.undo) - len(result.insertions)
    print(messages.corrupted(output, truth_path, len(result.insertions), junk, changed))
    return EXIT_OK


def _bench(args: argparse.Namespace) -> int:
    summary = run_bench(iter_cases(args.folder, args.seed))
    if not summary.recognised:
        raise NeedFixError(messages.no_images(args.folder))
    counts = {(str(kind), str(style)): c for (kind, style), c in summary.recognised.items()}
    print(messages.bench(counts))
    return EXIT_OK


def _scan(args: argparse.Namespace) -> int:
    report = scan(read_input(args.file), args.type)
    if args.report:
        content = _json_bytes(to_json(report))
        write_output(args.report, content, source=args.file, force=args.force)
    print(render_text(report))
    if report.file_type is None:
        return EXIT_UNRECOGNISED
    return EXIT_OK if report.is_healthy else EXIT_DAMAGED


def _json_bytes(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="needfix", description=messages.DESCRIPTION)
    parser.add_argument("--version", action="version", version=f"needfix {__version__}")
    commands = parser.add_subparsers(dest="command", required=True, help=messages.COMMAND_HELP)

    command = commands.add_parser("identify", help=messages.IDENTIFY_HELP)
    command.add_argument("file", type=Path, metavar="DOSYA", help=messages.FILE_HELP)
    command.set_defaults(run=_identify)

    command = commands.add_parser("scan", help=messages.SCAN_HELP)
    command.add_argument("file", type=Path, metavar="DOSYA", help=messages.FILE_HELP)
    command.add_argument("--type", type=FileType, choices=list(FileType), help=messages.TYPE_HELP)
    command.add_argument("--report", type=Path, metavar="R.json", help=messages.REPORT_HELP)
    command.add_argument("--force", action="store_true", help=messages.FORCE_HELP)
    command.set_defaults(run=_scan)

    command = commands.add_parser("corrupt", help=messages.CORRUPT_HELP)
    command.add_argument("file", type=Path, metavar="DOSYA", help=messages.HEALTHY_FILE_HELP)
    command.add_argument("--seed", type=int, required=True, metavar="N", help=messages.SEED_HELP)
    command.add_argument("--count", type=int, default=10, metavar="N", help=messages.COUNT_HELP)
    command.add_argument("--min", type=int, default=4, metavar="N", help=messages.MIN_HELP)
    command.add_argument("--max", type=int, default=20, metavar="N", help=messages.MAX_HELP)
    command.add_argument("--header", action="store_true", help=messages.HEADER_HELP)
    command.add_argument("-o", "--output", type=Path, metavar="ÇIKTI", help=messages.OUTPUT_HELP)
    command.add_argument("--force", action="store_true", help=messages.FORCE_HELP)
    command.set_defaults(run=_corrupt)

    command = commands.add_parser("bench", help=messages.BENCH_HELP)
    command.add_argument("folder", type=Path, metavar="KLASÖR", help=messages.BENCH_FOLDER_HELP)
    command.add_argument("--seed", type=int, default=1, metavar="N", help=messages.BENCH_SEED_HELP)
    command.set_defaults(run=_bench)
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
