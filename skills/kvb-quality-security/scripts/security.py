#!/usr/bin/env kvb-quality-python
"""
Args:
    --repo: git repository whose working tree holds the change.
    --base: git ref the change starts from.
    --json: print the figures as JSON instead of the line.
    --open: print as JSON only the counts and the findings that count.
    --no-cache: run medusa even when a cached scan answers, and keep none.
    --package-sha256: scan only with the medusa whose package has this
        sha256, that of the lines sha256sum prints for its files, bytecode
        caches left out, sorted by name. A private copy of the package runs,
        started as `python -E -m medusa` by the interpreter of medusa's
        shebang, never the script itself, and no cached scan answers or is
        kept; without it any medusa runs. The digest says nothing about that
        interpreter and the libraries it imports.
    --timeout: whole seconds, 1 to CEILING, each medusa scanner may spend on
        one file, handed to medusa as KNOB in place of any the caller set;
        default TIMEOUT.
    --deadline: whole seconds, 1 to CEILING, the whole medusa run may take;
        past it its process group is killed and the run is incomplete;
        default DEADLINE. A STOPS signal the caller does not ignore kills
        that group too, then this process by the same signal.
    accept --repo <root> --rule <rule_id> [--rule ...] --path <repo path> --sha1 <40 hex> [--line <n>] --reason <one line>:
        record reviewed false positives of one line instead, a row per rule;
        --json of a scan prints rule, path, line and sha1 of every finding.
        A shallow clone is refused, exit 2, until its history is whole.
        --line binds the row to that line's neighbourhood and is required
        when the line's text occurs more than once in the file.
    accept --repo <root> --scan <report> --rule <rule_id> [--rule ...] --sha1 <40 hex> [--sha1 ...] --reason <one line>:
        record every open hit of the report, the --json or --open of a scan,
        that has one of the rules and one of the line texts, a row per hit
        with its own path, line and neighbours, each checked as one named by
        --path and --line. A hit whose line changed, a rule or sha1 without
        an open hit and a report of another repository exit 2, and nothing
        is recorded.
    rules:
        list the scanner's rules over the whole ledger, the most accepted
        first, to decide which to drop; it drops none.

Environment:
    AGENTS_COUNCIL_ROOT, XDG_STATE_HOME, HOME: the council root and the
        host-only root, as quality.agent.state resolves them; the council
        root holds the accepted-findings ledger and the scan cache.
    TMPDIR: the folder of the running scan.
    PATH: git, the linters medusa may start, and medusa unless Quality's
        pinned tool set names one.

Inputs:
    Tool: medusa from Quality's pinned tool set, the pins.json beside the
        quality package, when it names an executable file, else from PATH;
        stderr names the one that ran and where it came from. Only absolute
        entries of PATH count, and git, medusa or an interpreter of it inside
        the repository never runs: git exits 2, medusa 4.
    Scan: the regular files `git diff <ref>` names plus untracked ones,
        copied to a temporary tree and scanned once with
        `medusa scan <tree> --format json -o <dir> --no-cache --workers <w>`,
        w host_workers() also for fewer files, KNOB set to --timeout (a
        medusa that ignores KNOB keeps its own cap),
        read from `<dir>/medusa-scan-*.json`: a `findings` list whose entries
        carry `severity` (critical, high, medium, low or info), `rule_id`,
        `file` and `line`; a finding of a verdict.BLOCK_VALUED rule on a YAML
        key whose value is the more indented block below it never counts, and
        neither does one of verdict.UNFOLLOWED, the shellcheck code for a
        sourced file it was not told to follow.
        medusa skips the SKIPPED suffixes (.mjs, .cjs, any
        case), so such a file is copied under its name with ALIAS (.js)
        appended, again while a path or folder of the change holds that name,
        or under the sha1 of its path with ALIAS when that file name would
        pass NAME_MAX bytes; its findings are fingerprinted from that copy and
        reported and accepted at its repository path. Rules, coverage and not
        covered judge the tree path medusa scans and name the repository path.
    Folder: the tree lies in a folder below TMPDIR that only the user may
        enter, removed after the scan. Its path holds no word of the user's
        own folders, since medusa drops findings by the words in it. The
        folder holds settings that set nothing, so no folder above it steers
        medusa or a linter.
    Environment: medusa and its linters get that of
        quality.environment.tool_environment, HOME and the XDG folders in
        that folder, no metrics, and of the caller's variables only
        confine.HANDED, the proxies and certificates, those named MEDUSA_*
        and the entries of confine.SEARCHED outside the repository.
    Linters: medusa finds those of confine.LINTERS on PATH or beside its own
        interpreter, none inside the repository, and beside them only that
        interpreter as `python`; stderr names them. A tool that runs code its
        configuration names, as eslint or ansible-lint, or fetches what a
        file names, as trivy, is never among them. A copied file one of them
        or of those would read as its configuration (confine.CONFIGURING)
        moves to NEUTRAL/<sha1 of its repository path><its suffix>, or is not
        covered when medusa takes it up under no such name.
    File names: a changed path git lists that is no UTF-8 is a usage error
        that names it, since no other name may stand in for it.
    Other words: medusa ignores case and word ends, so a rule whose patterns
        are all bare names, as BiLD, also hits the German Bild. A finding of
        such a rule, medium or below, counts only when its line holds one of
        the names with no letter right before or behind it, in the spelling
        of the pattern, or in any when the pattern has no capital letter. A
        critical or high one always counts, as CreateRemoteThreadEx for the
        name CreateRemoteThread, and so does one of a rule with a pattern of
        another kind or defined outside <medusa's package>/rules and one
        whose line does not hold the name at all.
    Rules: medusa's own RULES, read without running medusa from the medusa
        package that the interpreter of medusa's shebang (an `env` program
        looked up on PATH outside the repository) imports with medusa's environment: from
        core/parallel.py the extensions of FILE_SCANNERS, the exact names,
        the name prefixes and suffix, the top-level folders whose markdown it
        takes up and MAX_SCAN_FILE_SIZE; from scanners/base.py
        MAX_RULE_SCAN_LINES; from config.py the default exclude_paths and
        exclude_files. Without all of them no file can be proven covered and
        a diff with files gets no score.
    Path exclusions: medusa drops a path whose part equals or matches a path
        pattern, or that holds a path pattern anywhere inside (env drops
        utils/env/ and environ.py alike), so a copied file they drop moves to
        NEUTRAL/<sha1 of its repository path>/<its name>, or to
        NEUTRAL/<that sha1><its suffix> when its name alone holds a pattern,
        and is reported and accepted at its repository path. NEUTRAL gets a
        number behind it while a path of the change starts with that folder,
        so no two files share a tree path; a move that would leave fewer
        files than were copied stops the scan.
    Not covered: a changed file of a type medusa never scans, one a file
        pattern drops, or one no NEUTRAL path makes medusa take up, and a
        changed file that cannot be read or that a sparse checkout left out,
        is named as such and left out of the score and its proof; a diff of
        such files only gets no score.
    Not followed: a changed link, submodule or nested repository is named as
        such and leaves the score alone, also when nothing else changed.
    Coverage, checked before medusa runs: no scanned file over medusa's
        MAX_SCAN_FILE_SIZE bytes (skipped) or MAX_RULE_SCAN_LINES lines, with
        CR, CRLF and LF as breaks as its scanners read text (regex scan cut).
        Such a file is never covered, on any run, so the scan stops there.
        After the run its report must prove it: its `scan_summary` counts
        every scanned file in `files_scanned` and, as medusa counts each
        file's LF bytes plus one and a skipped file as 0, their sum in
        `lines_scanned`. The run is complete only when medusa also exits 0
        and its output names no FAULT (a scanner error or a timeout: a
        scanner over its per-file timeout, as on a long file or under a fully
        loaded CPU, adds nothing to the report; a directory left unread, both
        printed by medusa's main process) and no SKIP. A SKIP line is a
        second signal only: medusa runs with `python -E`, so its pool workers
        print it into a buffer that dies with them. A TIMED FAULT names
        RERUN, unless core/parallel.py assigns PER_SCANNER_TIMEOUT a plain
        number: medusa then ignores KNOB, and the problem names CAPPED with
        that number when the run lasted at least as long, else ERRED.
    Accepted: one JSON row per reviewed false positive (id, rule, path, sha1
        of the stripped source line, or of the whole file for a finding
        without a line, context: the sha1 of the stripped lines up to REACH
        above and below it, before and after: the sha1 lists of those lines
        above and below it, nearest first, all three when accept got --line,
        reason, repo: the folder it was recorded in, repo_id: the root commit
        ids of its repository, origin: `<host>/<path>` of the origin remote
        without a credential, or the folder of a repository without one,
        date, with --scan also the finding's description),
        appended by accept to the ledger <council root>/security-accepted.jsonl
        that quality.agent.state names; a scan reads it and its kept copy
        below the host-only root, <state home>/agents-council. A row holds
        for the repository with its origin while its repo_id is among that
        one's root commits; quality.agent.repository tells how an older row
        without origin or repo_id finds its repository. A finding with
        that rule, path and text is accepted and leaves the score while the
        row's before and after hashes still occur in order within the 10
        lines above and below it, so inserted lines keep it accepted; a row
        without them needs the exact context, one without context accepts it
        only while no other finding of the scan shares its rule, path and
        text, so one acceptance never hides an identical line elsewhere. An
        edit or removal of a neighbour, nine inserted lines or an edit of the
        line or the file brings it back. A row without rule, path and sha1 is a usage
        error.

Outputs:
    `🛡️ security <n> % critical <c> (medusa: <k> findings, <a> accepted in <m> files: <severity> <path>:<line>, ...; not covered: <path>, ...; not followed: <path>, ...)`,
        c the critical findings, the --critical of score.py, `, <a>
        accepted` only when a is above 0, then `, <o> on other words` when
        there are any, m the files scanned, the first
        SHOWN locations by severity and `+<rest> more`, the first SHOWN files
        not covered and as many not followed, each with `+<rest> more`, only
        when there are any. n = SAFE - 50
        * critical - 25 * high - 10 * medium - 2 * low, at least 0. Matched
        values are never printed. --json adds the counts per severity, every
        location with its rule, sha1 and description, the accepted ones,
        every file not covered, every path in `not_followed`, `repository`, the sha1 accept --scan knows
        the repository by, and `other_words`, the findings that hit another
        word than their rule names, in the form of the others. --open leaves
        out the accepted ones, the files not covered, the paths not
        followed, the other_words and the hashes around each finding and
        names the first four by number, `accepted_count`,
        `not_covered_count`, `not_followed_count` and `other_words_count`.
    `- <severity> <path>:<line> <rule>: <description>` below it for every
        finding that counts, not in --json, with NEW before the severity when
        no row of the ledger was accepted for its rule and line text or for
        its rule in its file, else a line for each of the two that was:
        `  same line: accepted <n>x, last <date>: <reason>; accepted <k>x in
        other or unknown repositories` and `  same file: ...`, a row counted
        once. The reason and the date are those of the last row of this
        repository; of the others only the number is told. --json holds the same under
        `earlier`: same_line and same_file, each with count, reason, date and
        elsewhere. It only informs: the finding counts until accept names
        its path and line. The description is medusa's
        message when a rule file in <its package>/rules defines the rule with
        that text, else the text such a file gives the rule. A message no
        rule file holds may quote the matched line, so words.plain() puts
        `…` for every quote and for every word the text of ledger.flagged()
        holds too.
    `<n>x in <m> files, last <date>: <rule>: <description>` per rule for
        rules: its accepted rows, the files they lie in, a path once per
        repository, and what medusa's rule files say it looks for, else the
        fullest description a row of accept --scan has, else UNKNOWN. No reason
        and no path is told, since the rows of every repository count.
    Cache: the findings of a complete scan, keyed by the sha256 of every
        script of this skill, the resolved medusa binary and every linter it
        could start with their mtime and size, PATH, the files not covered,
        every MEDUSA_* variable handed to medusa and the tree path, repository
        path, mode and content sha256 of every copied file, in
        <council root>/security-cache/<key>.json for CACHE_SECONDS. A later scan with the same key reads them instead of
        running medusa; any edit of a scanned file, of medusa or of a script
        misses. The folder is used only when it is a directory of the current
        user that neither group nor others may write, an entry only when it
        is a regular file of the current user.

Exit codes:
    0 security 100, 1 a critical finding, 2 usage error, 3 under 100 without a
    critical finding, 4 medusa missing, its report or RULES unreadable, its
    run incomplete (RERUN, CAPPED, ERRED or past --deadline), a scanned file it never
    covers, a diff of files not covered only, a medusa inside the repository
    or another than --package-sha256 names: review the diff by hand.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import signal
import sys
import tempfile
from pathlib import Path
from typing import NamedTuple

from confine import lead
from launch import (
    CEILING,
    DEADLINE,
    MEDUSA,
    TIMEOUT,
    Budget,
    Foreign,
    Incomplete,
    Stopped,
    medusa,
)
from ledger import accept, judgements, listed, separated
from memory import DAY, annotated, ranked
from rulebook import package
from shelf import shelf
from staging import fail, git
from sweep import Tool, scan
from verdict import (
    UNKNOWN,
    Result,
    Uncovered,
    Unreadable,
    document,
    exit_code,
    opened,
    parted,
    plural,
    text,
)
from words import definitions, texts

import quality
from quality.agent import diff, state

DESCRIPTION = "Scan the files a change touches with MEDUSA and fold the findings into one security percentage."
HAND = (
    "review trust boundaries, secrets and injection in the diff by hand, "
    "then pass --security '~<n>' to kvb-quality-score"
)
UNSCORED = 4
PINS = "pins.json"


class Places(NamedTuple):
    """
    Attributes:
        council: the council root of quality.agent.state.
        listing: its accepted-findings ledger.
        pins: the pin manifest of Quality's pinned tool set.
    """

    council: Path
    listing: Path
    pins: Path


def places() -> Places:
    """Returns:
        the state and tool paths of Quality's package.
    """
    council = state.root()
    return Places(council, council / state.ACCEPTED, Path(quality.__file__).with_name(PINS))


def seconds(text: str) -> int:
    if not text.isdecimal() or not 1 <= int(text) <= CEILING:
        raise argparse.ArgumentTypeError(f"want whole seconds from 1 to {CEILING}, got {text!r}")
    return int(text)


def options() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=DESCRIPTION)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--base", required=True)
    form = parser.add_mutually_exclusive_group()
    form.add_argument("--json", dest="form", action="store_const", const=document)
    form.add_argument("--open", dest="form", action="store_const", const=opened)
    parser.add_argument("--no-cache", action="store_true")
    parser.add_argument("--package-sha256")
    parser.add_argument("--timeout", type=seconds, default=TIMEOUT)  # nocheck: clean.default-value -- --timeout is optional by contract, TIMEOUT its documented value
    parser.add_argument("--deadline", type=seconds, default=DEADLINE)  # nocheck: clean.default-value -- --deadline is optional by contract, DEADLINE its documented value
    return parser.parse_args()


def repository(repo: str, base: str) -> Path:
    """Returns:
        the top level of the git work tree at repo; exit 2 when repo is no
        directory or base names no commit.
    """
    folder = Path(repo)
    if not folder.is_dir():
        fail(f"{folder} is not a directory")
    root = Path(git(folder, "rev-parse", "--show-toplevel").removesuffix("\n"))
    try:
        diff.isolated_git(root, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}")
    except diff.DiffError:
        fail(f"unknown ref {base!r}")
    if not folder.resolve().is_relative_to(root.resolve()):
        fail(f"git takes {root} for the work tree of {folder}: unset core.worktree in its config")
    return root


def problem(reason: str, as_json: bool) -> int:
    print(json.dumps({"security": None, "problem": reason}) if as_json else quality.printable(f"🛡️ security – ({reason}: {HAND})"))
    return UNSCORED


def rules() -> int:
    """Returns:
        0 once every accepted rule is printed, the most accepted first, with
        what it looks for by medusa's rule files or else by its rows; a reader that stops early, as head does, ends it quietly.
    """
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    argparse.ArgumentParser(prog="security.py rules", description="List how often each rule was accepted.").parse_args(sys.argv[2:])
    ranking = ranked(listed())
    own = []
    with contextlib.suppress(quality.QualityError):
        tool = medusa(places().pins)
        own = lead(tool[0], MEDUSA, []) if tool else []
    with tempfile.TemporaryDirectory(prefix="kvb-security-") as work:
        folder = package(own, Path(work), {**os.environ, "HOME": work})
    known = definitions(folder, {entry["rule"] for entry in ranking}) if folder else {}
    for entry in ranking:
        told = texts(known.get(entry["rule"], []))
        said = told[0] if told else entry["description"] or UNKNOWN
        count = f"{entry['count']}x in {plural(entry['files'], 'file')}, last {(entry['date'] or UNKNOWN)[:DAY]}"
        print(quality.printable(f"{count}: {entry['rule']}: {said}"))
    return 0


def main() -> int:
    args = options()
    root = repository(args.repo, args.base)
    found = places()
    subject, own, others = judgements(root)
    cache = None if args.no_cache or args.package_sha256 else shelf(found.council)
    tool = medusa(found.pins)
    if tool is None:
        return problem("medusa missing", args.form is not None)
    print(f"security: medusa {tool[0]} from {tool[1]}", file=sys.stderr)
    try:
        scanned = scan(Tool(tool[0], args.package_sha256), root, args.base, cache, Budget(args.timeout, args.deadline))
    except Foreign as error:
        return problem(f"medusa refused: {error}", args.form is not None)
    except Unreadable as error:
        return problem(f"medusa report unreadable: {error}", args.form is not None)
    except Incomplete as error:
        return problem(f"medusa run incomplete, nothing cached, {error}", args.form is not None)
    except Uncovered as error:
        return problem(f"medusa never covers this diff, nothing cached: {error}", args.form is not None)
    named, other_words = parted(scanned.found)
    counted, passed = separated(named, {key for key, _row in own})
    result = Result(scanned.files, annotated(counted, own, others), passed, scanned.missed, scanned.unfollowed, subject, other_words)
    print(json.dumps(args.form(result)) if args.form else text(result))
    return exit_code(result.found)


if __name__ == "__main__":
    try:
        if sys.argv[1:2] == ["accept"]:
            sys.exit(accept(sys.argv[2:], places().listing))
        sys.exit(rules() if sys.argv[1:2] == ["rules"] else main())
    except Stopped as stopped:
        signal.signal(stopped.args[0], signal.SIG_DFL)
        os.kill(os.getpid(), stopped.args[0])
