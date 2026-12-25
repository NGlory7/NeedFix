"""Command line entry point."""

import argparse
import errno
import io
import json
import math
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from needfix import __version__, messages
from needfix.bench import DEFAULT_SIZE, iter_cases, run_bench, run_repair_bench
from needfix.corrupt import CorruptionOptions, corrupt
from needfix.errors import NeedFixError
from needfix.files import check_output, read_input, write_output
from needfix.formats import Outcome
from needfix.identify import FileType, identify
from needfix.repairing import (
    Entry,
    Options,
    better_name,
    make_folder,
    output_name,
    preview_name,
    repair_file,
    repair_folder,
)
from needfix.report import (
    FORMAT,
    entry_to_json,
    render_entry,
    render_folder,
    render_repaired,
    render_text,
    repaired_to_json,
    scan,
    to_json,
)
from needfix.screens import open_session
from needfix.session import DEFAULT_BUDGET
from needfix.workers import DEFAULT_JOBS

EXIT_OK = 0
EXIT_DAMAGED = 1
EXIT_USER_ERROR = 2
EXIT_UNRECOGNISED = 3
EXIT_INTERRUPTED = 130
_REPAIR_EXIT_CODES = {
    Outcome.VERIFIED: EXIT_OK,
    Outcome.OPENS: EXIT_OK,
    Outcome.PARTIAL: EXIT_DAMAGED,
    Outcome.FAILED: EXIT_UNRECOGNISED,
}


def _identify(args: argparse.Namespace) -> int:
    result = identify(read_input(args.file))
    print(messages.identification(result, better_name(args.file.name, result.likely)))
    return EXIT_UNRECOGNISED if result.best is None else EXIT_OK


def _corrupt(args: argparse.Namespace) -> int:
    source: Path = args.file
    original = read_input(source)
    output: Path = (
        source.with_name(f"{source.stem}.corrupt") if args.output is None else args.output
    )
    check_output(output, source=source, force=args.force)
    truth_path = output.with_name(f"{output.name}.truth.json")
    # Check both outputs first, so that a refusal leaves nothing half done.
    check_output(truth_path, source=source, force=args.force)
    options = CorruptionOptions(
        seed=args.seed,
        insertions=args.count,
        min_length=args.min,
        max_length=args.max,
        damage_header=args.header,
    )
    result = corrupt(original, options)
    about = {"version": FORMAT, "seed": args.seed, "source": source.name}
    truth = _json_bytes({**about, **result.truth()})
    write_output(output, result.data, source=source, force=args.force)
    write_output(truth_path, truth, source=source, force=args.force)
    junk = sum(insertion.length for insertion in result.insertions)
    changed = len(result.undo) - len(result.insertions)
    print(messages.corrupted(output, truth_path, len(result.insertions), junk, changed))
    return EXIT_OK


def _bench(args: argparse.Namespace) -> int:
    if any(number is not None and number < 1 for number in (args.limit, args.as_png, args.size)):
        raise NeedFixError(messages.NOT_POSITIVE)
    _check_jobs(args.jobs)
    _check_jobs(args.search_jobs)
    _check_budget(args.budget)
    cases = iter_cases(
        args.folder,
        args.seed,
        insertions=args.count,
        limit=args.limit,
        convert=FileType.PNG if args.as_png else args.convert,
        convert_size=args.as_png or args.size,
    )
    if args.repair:
        repaired = run_repair_bench(cases, args.budget, args.jobs, args.search_jobs)
        if not repaired.counts:
            raise NeedFixError(messages.no_images(args.folder))
        exact = {(str(k), str(s)): (c.exact, c.total) for (k, s), c in repaired.counts.items()}
        wrong = sum(counts.falsely_verified for counts in repaired.counts.values())
        shown = repaired.pictures
        print(messages.repair_bench(exact, args.count, wrong, repaired.seconds, shown))
        return EXIT_OK
    summary = run_bench(cases)
    if not summary.recognised:
        raise NeedFixError(messages.no_images(args.folder))
    counts = {(str(kind), str(style)): c for (kind, style), c in summary.recognised.items()}
    print(messages.bench(counts, args.count))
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


def _check_jobs(jobs: int) -> None:
    if jobs < 1:
        raise NeedFixError(messages.NOT_POSITIVE)


def _check_budget(seconds: float) -> None:
    if not 0 < seconds < math.inf:
        raise NeedFixError(messages.BAD_BUDGET)


def _repair(args: argparse.Namespace) -> int:
    source: Path = args.file
    _check_budget(args.budget)
    _check_jobs(args.jobs)
    options = Options(args.type, args.budget, args.jobs, args.force, args.extra)
    if source.is_dir():
        return _repair_folder(source, args, options)
    data = read_input(source)
    identification = identify(data)
    file_type = args.type or identification.likely
    output: Path = args.output or source.with_name(output_name(source.stem, file_type))
    stem = args.output.stem if args.output else source.stem
    if args.report:
        check_output(args.report, source=source, force=args.force)
        shown = output.with_name(preview_name(stem))
        if args.report.resolve() in (output.resolve(), shown.resolve()):
            raise NeedFixError(messages.SAME_OUTPUTS)
    done = repair_file(source, data, identification, output, stem, options)
    if done is None:
        print(messages.identification(identification))
        return EXIT_UNRECOGNISED
    print(render_repaired(done))
    if args.report:
        report = _json_bytes(repaired_to_json(done))
        write_output(args.report, report, source=source, force=args.force)
    return _REPAIR_EXIT_CODES[done.result.outcome]


def _repair_folder(folder: Path, args: argparse.Namespace, options: Options) -> int:
    target: Path = args.output or folder
    report: Path | None = args.report
    if options.file_type is not None:
        raise NeedFixError(messages.TYPE_NEEDS_A_FILE)
    make_folder(target)
    if report:
        _check_report(report, (folder, target))
        check_output(report, source=folder, force=args.force)
    entries: list[Entry] = []
    try:
        for entry in repair_folder(folder, target, options):
            entries.append(entry)
            if not entry.is_own:
                print(render_entry(entry), flush=True)
    finally:  # also when the user interrupts the program
        print(render_folder(entries))
        if report:
            found = [entry_to_json(entry) for entry in entries if not entry.is_own]
            write_output(report, _json_bytes(found), source=folder, force=args.force)
    if not any(entry.repaired or entry.is_done for entry in entries):
        return EXIT_UNRECOGNISED
    outcomes = {entry.repaired.result.outcome for entry in entries if entry.repaired}
    good = outcomes <= {Outcome.VERIFIED, Outcome.OPENS}
    return EXIT_OK if good and not any(entry.problem for entry in entries) else EXIT_DAMAGED


def _check_report(report: Path, folders: Sequence[Path]) -> None:
    """Among the pictures and the results, a report must not replace anything."""
    if report.resolve().parent not in [folder.resolve() for folder in folders]:
        return
    is_picture = report.is_file() and identify(read_input(report)).best is not None
    if report.suffix.lower() != ".json" or is_picture:
        raise NeedFixError(messages.BAD_REPORT_NAME)


def _ui(args: argparse.Namespace) -> int:
    source: Path | None = args.file
    _check_budget(args.budget)
    _check_jobs(args.jobs)
    if source is None and args.output:
        raise NeedFixError(messages.OUTPUT_NEEDS_A_FILE)
    data = read_input(source) if source else b""
    file_type = None
    if source:
        identification = identify(data)
        file_type = identification.likely
        output: Path = args.output or source.with_name(output_name(source.stem, file_type))
        # Whether another file may be overwritten is asked on the page.
        check_output(output, source=source, force=True)
        if file_type is None:
            print(messages.identification(identification))
            return EXIT_UNRECOGNISED
    try:
        from needfix.ui.app import serve
        from needfix.ui.desk import Desk, Job
    except ImportError as error:
        raise NeedFixError(messages.UI_NOT_INSTALLED) from error

    def open_dropped(name: str, content: bytes) -> Job:
        if not content:
            raise NeedFixError(messages.DROPPED_EMPTY)
        found = identify(content).likely
        if found is None:
            raise NeedFixError(messages.DROPPED_UNKNOWN)
        session = open_session(found, content, args.budget, args.jobs)
        return Job(session, name, download=output_name(Path(name).stem, found))

    def save(content: bytes, force: bool) -> Path:
        assert source
        if output.exists() and not force:
            raise FileExistsError(output)
        write_output(output, content, source=source, force=force)
        return output.resolve()

    job = None
    if source and file_type:
        job = Job(open_session(file_type, data, args.budget, args.jobs), source.name, save)
    serve(Desk(open_dropped, job), not args.no_browser)
    return EXIT_OK


def _json_bytes(value: object) -> bytes:
    text = json.dumps(value, ensure_ascii=False, indent=2) + "\n"
    # File names may hold characters UTF-8 cannot express; JSON can escape those.
    return text.encode("utf-8", "backslashreplace")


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

    command = commands.add_parser("repair", help=messages.REPAIR_HELP)
    command.add_argument("file", type=Path, metavar="DOSYA", help=messages.FILE_OR_FOLDER_HELP)
    command.add_argument(
        "-o", "--output", type=Path, metavar="ÇIKTI", help=messages.OUTPUT_OR_FOLDER_HELP
    )
    command.add_argument("--extra", action="store_true", help=messages.EXTRA_HELP)
    command.add_argument("--type", type=FileType, choices=list(FileType), help=messages.TYPE_HELP)
    command.add_argument("--report", type=Path, metavar="R.json", help=messages.REPORT_HELP)
    command.add_argument(
        "--budget", type=float, default=60, metavar="SANİYE", help=messages.BUDGET_HELP
    )
    command.add_argument("--force", action="store_true", help=messages.FORCE_HELP)
    command.add_argument(
        "--jobs", type=int, default=DEFAULT_JOBS, metavar="N", help=messages.JOBS_HELP
    )
    command.set_defaults(run=_repair)

    command = commands.add_parser("ui", help=messages.UI_HELP)
    command.add_argument("file", type=Path, nargs="?", metavar="DOSYA", help=messages.UI_FILE_HELP)
    command.add_argument("-o", "--output", type=Path, metavar="ÇIKTI", help=messages.OUTPUT_HELP)
    command.add_argument(
        "--budget",
        type=float,
        default=DEFAULT_BUDGET,
        metavar="SANİYE",
        help=messages.UI_BUDGET_HELP,
    )
    command.add_argument(
        "--jobs", type=int, default=DEFAULT_JOBS, metavar="N", help=messages.JOBS_HELP
    )
    command.add_argument("--no-browser", action="store_true", help=messages.NO_BROWSER_HELP)
    command.set_defaults(run=_ui)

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
    command.add_argument("--count", type=int, default=10, metavar="N", help=messages.COUNT_HELP)
    command.add_argument("--limit", type=int, metavar="N", help=messages.LIMIT_HELP)
    command.add_argument("--repair", action="store_true", help=messages.BENCH_REPAIR_HELP)
    command.add_argument(
        "--as",
        dest="convert",
        type=FileType,
        choices=(FileType.PNG, FileType.GIF, FileType.BMP),
        help=messages.AS_HELP,
    )
    command.add_argument(
        "--size", type=int, default=DEFAULT_SIZE, metavar="PİKSEL", help=messages.SIZE_HELP
    )
    command.add_argument("--as-png", type=int, metavar="PİKSEL", help=messages.AS_PNG_HELP)
    command.add_argument(
        "--search-jobs", type=int, default=1, metavar="N", help=messages.SEARCH_JOBS_HELP
    )
    command.add_argument(
        "--budget", type=float, default=60, metavar="SANİYE", help=messages.BUDGET_HELP
    )
    command.add_argument(
        "--jobs", type=int, default=DEFAULT_JOBS, metavar="N", help=messages.JOBS_HELP
    )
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
        sys.stdout.flush()
    except NeedFixError as error:
        print(messages.error(error), file=sys.stderr)
        return EXIT_USER_ERROR
    except KeyboardInterrupt:
        print(messages.INTERRUPTED, file=sys.stderr)
        return EXIT_INTERRUPTED
    except OSError as error:
        # The program reading our output has stopped; Windows reports it as EINVAL.
        if not isinstance(error, BrokenPipeError) and error.errno != errno.EINVAL:
            raise
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return EXIT_USER_ERROR
    return exit_code
