import argparse
import os
import signal
import sys

from quality import QualityError, __version__, printable, process
from quality.limit.answer import Answer, complaint
from quality.report import EXIT_ERROR, Outcome, exit_code, render_json, render_text

IMAGE_REPORT = "report"
TERMINATING = (signal.SIGTERM, signal.SIGHUP)


def thread_count(text: str) -> int:
    """
    Args:
        text: The --threads value.

    Returns:
        The number of threads each tool may run, from 1 to the host's cores.

    Raises:
        argparse.ArgumentTypeError: The value is not a whole number in that
            range.
    """
    cores = os.cpu_count()
    if not (text.isascii() and text.isdigit()) or int(text) < 1 or (cores is not None and int(text) > cores):
        raise argparse.ArgumentTypeError(f"must be a whole number from 1 to the host's {cores} cores")
    return int(text)


def whole_seconds(text: str) -> int:
    """
    Args:
        text: The --check-seconds value.

    Returns:
        That many seconds, at least 1.

    Raises:
        argparse.ArgumentTypeError: The value is no such whole number.
    """
    if not (text.isascii() and text.isdigit()) or not text.strip("0"):
        raise argparse.ArgumentTypeError("must be a whole number of seconds from 1")
    return int(text)


def add_database_options(command: argparse.ArgumentParser) -> None:
    """
    Args:
        command: The check or image subparser that reads the vulnerability bundle.
    """
    command.add_argument("--db", metavar="DIR")
    command.add_argument("--no-db-update", action="store_true")


def add_check(commands) -> None:
    """
    Args:
        commands: The subparsers of the program.
    """
    check = commands.add_parser("check", allow_abbrev=False)
    mode = check.add_mutually_exclusive_group(required=True)
    mode.add_argument("--staged", action="store_true")
    mode.add_argument("--base", metavar="REF")
    mode.add_argument("--all", action="store_true", dest="whole")
    check.add_argument("--json", action="store_true", dest="as_json")
    check.add_argument("--verbose", action="store_true")
    check.add_argument("--rules", metavar="DIR")
    add_database_options(check)
    check.add_argument("--no-scan-store", action="store_true")
    check.add_argument("--threads", metavar="N", type=thread_count)
    check.add_argument("--check-seconds", metavar="N", type=whole_seconds)
    check.add_argument("--rule", metavar="ID", action="append")
    check.add_argument("--sarif", metavar="FILE")
    check.add_argument("--waivers-from", metavar="REF")
    check.add_argument("--audit", metavar="DIR")
    check.add_argument("--github", action="store_true")
    check.add_argument("--repo", metavar="OWNER/NAME")
    check.add_argument("--online", action="store_true")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="quality", allow_abbrev=False)
    parser.add_argument("--version", action="version", version=f"quality {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    add_check(commands)
    export = commands.add_parser("export", allow_abbrev=False)
    export.add_argument("tool", metavar="NAME")
    export.add_argument("--write", action="store_true")
    export.add_argument("--rules", metavar="DIR")
    bots = commands.add_parser("bots", allow_abbrev=False)
    apply = bots.add_subparsers(dest="action", required=True).add_parser("apply", allow_abbrev=False)
    apply.add_argument("--repo", metavar="OWNER/NAME", required=True)
    writes = apply.add_mutually_exclusive_group()
    writes.add_argument("--dry-run", action="store_true")
    writes.add_argument("--apply", action="store_true", dest="write")
    apply.add_argument("--rules", metavar="DIR")
    database = commands.add_parser("db", allow_abbrev=False)
    actions = database.add_subparsers(dest="action", required=True)
    update = actions.add_parser("update", allow_abbrev=False)
    update.add_argument("--db", metavar="DIR")
    update.add_argument("--rules", metavar="DIR")
    update.add_argument("--licenses", metavar="REPO", action="append")
    coverage = commands.add_parser("coverage", allow_abbrev=False)
    coverage.add_argument("--json", action="store_true", dest="as_json")
    coverage.add_argument("--rules", metavar="DIR")
    doctor = commands.add_parser("doctor", allow_abbrev=False)
    doctor.add_argument("--db", metavar="DIR")
    doctor.add_argument("--rules", metavar="DIR")
    image = commands.add_parser("image", allow_abbrev=False)
    image.add_argument("targets", nargs="+", metavar="REF")
    image.add_argument("--json", action="store_true", dest="as_json")
    add_database_options(image)
    image.add_argument("--rules", metavar="DIR")
    return parser


def selected_mode(args: argparse.Namespace) -> str:
    if args.staged:
        return "staged"
    return "all" if args.whole else "base"


def execute(args: argparse.Namespace) -> int:
    if args.command == "coverage":
        return execute_coverage(args)
    if args.command == "image":
        return execute_image(args)
    if args.command == "doctor":
        from quality.doctor import doctor

        return doctor(args.rules, args.db)
    if args.command in ("export", "bots"):
        return execute_bots(args)
    if args.command == "db":
        from quality.modes import update_database

        bundle, skipped = update_database(args.db, args.rules, args.licenses)
        for line in skipped:
            print(f"quality: unchecked: {printable(line)}", file=sys.stderr)
        print(printable(bundle.note()))
        return 0
    return execute_check(args)


def execute_bots(args: argparse.Namespace) -> int:
    if args.command == "export":
        from quality.export.command import execute

        return execute(args.tool, args.write, args.rules, os.getcwd())
    from quality.bots.apply import execute_apply

    return execute_apply(args.repo, args.write, args.rules, os.environ)


def execute_check(args: argparse.Namespace) -> int:
    from quality.limit.guard import guarded

    mode = selected_mode(args)
    refuse_sarif_options(args, mode)
    answer = guarded(lambda: answered(args, mode), args.check_seconds, args.as_json)
    if answer.sarif is not None:
        from quality.sarif import save

        save(answer.sarif, args.sarif)
    if answer.text is not None:
        print(answer.text)
    if answer.error is not None:
        print(answer.error, file=sys.stderr)
    return answer.code


def answered(args: argparse.Namespace, mode: str) -> Answer:
    """
    Args:
        args: The check command line.
        mode: Its selected mode.

    Returns:
        What the check has to say, printed and written by the caller once the
        run can no longer reach its limit.
    """
    try:
        outcome = checked(args, mode)
        sarif = None
        if args.sarif is not None:
            from quality.sarif import upload

            sarif = upload(outcome, args.audit, args.rules)
        return Answer(exit_code(outcome), render_json(outcome) if args.as_json else render_text(outcome), None, sarif)
    except Exception as error:
        return Answer(EXIT_ERROR, None, complaint(error), None)


def checked(args: argparse.Namespace, mode: str) -> Outcome:
    from quality.modes import check
    from quality.online.outcome import online_outcome, prepared
    from quality.options import Options

    cwd = os.getcwd()
    connection = None
    on_github = False
    if args.github:
        from quality.bots.online import checked_hosted, connect

        on_github = checked_hosted(cwd, args.rules, os.environ)
        connection = connect(os.environ, args.repo, args.rules) if on_github else None
    visibility = None if connection is None else connection.remote.visibility
    options = Options(mode, args.base, args.rules, args.db, args.verbose, cwd, args.threads, args.rule, not args.no_db_update, not args.no_scan_store, visibility, args.waivers_from)
    requests = prepared(args.online, options, os.environ)
    outcome = check(options)
    if args.github:
        from quality.bots.online import online_outcome as bot_outcome

        outcome = bot_outcome(outcome, connection, args.rules, args.rule, on_github)
    return online_outcome(outcome, requests)


def refuse_sarif_options(args: argparse.Namespace, mode: str) -> None:
    """
    Args:
        args: The check command line.
        mode: Its selected mode.

    Raises:
        QualityError: --sarif comes without --all, whose full scan alone may
            replace a tool's earlier upload, or with --rule or --online, or
            --audit without --sarif, or --waivers-from without --all.
    """
    if args.waivers_from is not None and mode != "all":
        raise QualityError("--waivers-from needs --all: --base already takes hard-rule waivers from the base")
    if args.sarif is not None and mode != "all":
        message = "--sarif needs --all: an upload replaces the tool's earlier results, so a differential one would close every alert outside the diff"
        raise QualityError(message)
    if args.sarif is not None and (args.rule is not None or args.online):
        message = (
            "--sarif refuses --rule and --online: an upload replaces the tool's earlier results, so a filtered one would close "
            "the alerts of every rule left out, and one that gets no answer that of a dead link"
        )
        raise QualityError(message)
    if args.audit is not None and args.sarif is None:
        raise QualityError("--audit needs --sarif")


def execute_image(args: argparse.Namespace) -> int:
    if args.targets[0] == IMAGE_REPORT:
        from quality.image.report import report

        return report(args.targets[1:], args.as_json)
    from quality.image.scan import scan

    return scan(args.targets, args.rules, args.db, not args.no_db_update, args.as_json)


def execute_coverage(args: argparse.Namespace) -> int:
    import json

    from quality.agent.scratch import Scratch
    from quality.modes import ALL_TIERS, COVERAGE, open_session
    from quality.options import Options

    with Scratch("quality-", None) as scratch:
        session = open_session(Options(COVERAGE, None, args.rules, None, False, os.getcwd(), None, None, False, False), scratch)
        snapshot = session.snapshot(session.repo.index_entries(), "head")
        counted = snapshot.census()
        files = {path: snapshot.kinds_of(path) for path in snapshot.paths()}
        active, pending = session.data.kind_rules(files, ALL_TIERS)
    document = coverage_document(counted, active, pending)
    print(json.dumps(document, indent=2, sort_keys=True) if args.as_json else coverage_text(document))
    return 0


def coverage_document(counted: dict, active: dict, pending: dict) -> dict:
    """
    Args:
        counted: File count per kind present in the index.
        active: Kind to the active rules that run on a file by it.
        pending: Kind to the pending rules that would.

    Returns:
        Per present kind its file count and rules, and the kinds without an
        active rule as gaps.
    """
    kinds = {
        kind: {"files": counted[kind], "rules": active.get(kind, []), "pending": pending.get(kind, [])}
        for kind in sorted(counted)
    }
    return {"kinds": kinds, "gaps": [kind for kind, row in kinds.items() if not row["rules"]]}


def coverage_text(document: dict) -> str:
    lines = []
    for kind, row in document["kinds"].items():
        rules = ", ".join(row["rules"]) if row["rules"] else "no rules"
        pending = f" (pending: {', '.join(row['pending'])})" if row["pending"] else ""
        lines.append(f"{kind} ({row['files']} files): {rules}{pending}")
    gaps = document["gaps"]
    lines.append(f"quality: {len(gaps)} kind(s) without rules: {', '.join(gaps)}")
    return "\n".join(printable(line) for line in lines)


def main(argv: list | None = None) -> int:
    """
    Args:
        argv: Arguments without the program name, or None for sys.argv.

    Returns:
        0 without findings, 1 with findings, 2 on usage, configuration or tool errors.
    """
    previous = {signum: signal.signal(signum, terminated) for signum in TERMINATING}
    try:
        return run_main(argv)
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)


def terminated(signum: int, _frame) -> None:
    """
    Args:
        signum: The terminating signal.
        _frame: The interrupted frame, unused.

    Raises:
        SystemExit: Always, with 128 plus the signal number, after killing
            every running tool, so every finally block runs and removes its
            temp dir and no executor shutdown waits for a worker's tool.
    """
    process.stop_all()
    raise SystemExit(128 + signum)


def run_main(argv: list | None) -> int:
    """
    Args:
        argv: Arguments without the program name, or None for sys.argv.

    Returns:
        The exit code of main.
    """
    args = build_parser().parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        return execute(args)
    except Exception as error:
        print(complaint(error), file=sys.stderr)
    return EXIT_ERROR
