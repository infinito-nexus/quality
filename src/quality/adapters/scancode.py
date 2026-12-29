import json
import re
from multiprocessing.connection import Listener
from pathlib import PurePosixPath

from quality import QualityError
from quality.adapters.base import Command, all_files
from quality.adapters.memory import MIB
from quality.legal import answers
from quality.legal.origin import Scan, licence_files, origin_hits
from quality.legal.recall import INPUT, PROCESSES, Recall, in_time, told
from quality.ruledata import require

TOOL = "tools.yml scancode"
STEM = "file"
SUFFIX = re.compile(r"\.[A-Za-z0-9]{1,16}")
NOTICE_SIGN = re.compile(r"(?i:copyright)|©|\((?i:c)\)\s*(?:\d{4}|[A-Z][A-Za-z])")
SPDX_ID = "1-spdx-id"
ORIGIN_KINDS = ("is_license_text", "is_license_notice")
TIMEOUT = "ERROR: Processing interrupted: timeout after "
SOFT_SHARE = 2.5
LIMIT = "--timeout"
IN_PROCESS = [PROCESSES, "0"]
FILES_PER_PROCESS = 8


def unix_sockets() -> bool:
    try:
        Listener(family="AF_UNIX").close()
    except OSError:
        return False
    return True


def processes(threads: int, files: int) -> list:
    """
    Args:
        threads: The run's thread cap.
        files: How many files the run scans.

    Returns:
        --processes with one worker per FILES_PER_PROCESS files, at most the
        cap. Below two workers scancode runs in-process: each worker loads
        the licence index once more, which takes as long as scanning that
        many files. So it does where no AF_UNIX listener opens, as in a
        sandbox: its pool starts through multiprocessing's forkserver, which
        listens on one.
    """
    workers = min(threads, files // FILES_PER_PROCESS)
    return [PROCESSES, str(workers)] if workers > 1 and unix_sockets() else IN_PROCESS


def last_line(log: bytes) -> str:
    lines = log.decode("utf-8", "replace").strip().splitlines()
    return lines[-1] if lines else "no error output"


def soft_limit(file_timeout: int) -> int:
    """
    Args:
        file_timeout: Seconds each scanner of scancode may take on one file.

    Returns:
        The seconds after which its licence scanner ends early and reports
        what it found until then, without an error.
    """
    return int(file_timeout / SOFT_SHARE)


def recalled(settings: dict):
    """
    Args:
        settings: The tool's entry in tools.yml with the values of this run.

    Returns:
        What runs scancode in place of process.run(): it starts it only for
        the files whose answer the user's store does not hold. None for a run
        without a store.
    """
    store = answers.opened(require(settings, "scan_store", "runtime"), require(settings, "store_mib", TOOL) * MIB)
    if store is None:
        return None
    limit = soft_limit(require(settings, "file_timeout", TOOL))
    return Recall(store, require(settings, "exit_codes", TOOL), limit, processes, require(settings, "part_files", TOOL)).run


def commands(bound: list, settings: dict, _empty_file) -> list:
    """
    Args:
        bound: The legal.foreign-* rules with their files.
        settings: The tool's entry in tools.yml with the values of this run.
        _empty_file: Unused.

    Returns:
        One command reporting licence detections at or above the
        `license_score` of tools.yml, the kind of each licence rule that
        matched, copyright holders and the seconds each scanner took per file
        as JSON on stdout, with the --processes of processes().
    """
    files = all_files(bound)
    prefix = [
        "--license",
        "--copyright",
        "--license-references",
        "--strip-root",
        "--timing",
        "--quiet",
        *processes(require(settings, "threads", "runtime"), len(files)),
        "--license-score",
        str(require(settings, "license_score", TOOL)),
        LIMIT,
        str(require(settings, "file_timeout", TOOL)),
        "--json",
        "-",
        "--",
    ]
    return [Command(prefix, files, bound)]


def staged(command: Command, snapshot) -> list:
    return list(dict.fromkeys([*command.files, *licence_files(command, snapshot)]))


def staged_name(path: str) -> str:
    """
    Args:
        path: A file of the chunk.

    Returns:
        The name its copy goes by: a fixed stem, so that no name scancode
        skips as a version control file (.gitignore, .gitattributes, CVS)
        hides a file, plus the file's suffix when it is plain, for scancode's
        type guess.
    """
    suffix = PurePosixPath(path).suffix
    return STEM + suffix if SUFFIX.fullmatch(suffix) else STEM


def operands(command: Command, snapshot, work) -> list:
    """
    Args:
        command: One chunk.
        snapshot: Snapshot holding its files.
        work: Empty working directory of the run, removed afterwards.

    Returns:
        The one input folder, holding each file of the chunk and the nearest
        licence file of each as <index>/<staged_name()>. A binary blob is
        staged empty.
    """
    for index, path in enumerate(staged(command, snapshot)):
        folder = work / INPUT / str(index)
        folder.mkdir(parents=True)
        text = snapshot.text(path)
        (folder / staged_name(path)).write_bytes(b"" if text is None else text)
    return [INPUT]


def carries_licence(match: dict, rules: dict) -> bool:
    """
    Args:
        match: One match of a licence detection.
        rules: Identifier to rule of the report's license_rule_references.

    Returns:
        Whether the match is a licence text or notice, which a file holding
        licensed material carries. An SPDX identifier, which
        legal.license-declared judges, and a reference, tag or intro, which
        only names a licence, are not. scancode renames the synthetic rule of
        an SPDX identifier in its references, so that matcher is told apart by
        name; any other rule the references lack raises KeyError.
    """
    if match["matcher"] == SPDX_ID:
        return False
    rule = rules[match["rule_identifier"]]
    return any(rule[kind] for kind in ORIGIN_KINDS)


def timed_out(entry: dict) -> bool:
    """
    Args:
        entry: One file of scancode's JSON report.

    Returns:
        Whether scancode reported errors for it and every one is its per-file
        timeout.
    """
    errors = entry["scan_errors"]
    return bool(errors) and all(TIMEOUT in error for error in errors)


def scan_of(entry: dict, rules: dict, limit: int) -> Scan | None:
    """
    Args:
        entry: One file of scancode's JSON report.
        rules: Identifier to rule of the report's license_rule_references.
        limit: The soft_limit() of the run.

    Returns:
        Its licence detections holding a licence text or notice as (SPDX
        expression, first line of such a match), its holders_of() and whether
        every scanner was in_time(); None when scancode timed out on it.

    Raises:
        QualityError: scancode could not scan the file for another reason.
    """
    if timed_out(entry):
        return None
    if entry["scan_errors"]:
        raise QualityError("scancode could not scan a file, so it stays unchecked")
    found = [
        (item["license_expression_spdx"], [match["start_line"] for match in item["matches"] if carries_licence(match, rules)])
        for item in entry["license_detections"]
    ]
    licences = [(expression, min(lines)) for expression, lines in found if lines]
    return Scan(licences, holders_of(entry), in_time(entry["scan_timings"], limit))


def holders_of(entry: dict) -> list:
    """
    Args:
        entry: One file of scancode's JSON report.

    Returns:
        Its copyright holders as (holder, line) whose statement holds
        `Copyright`, `©` or `(c)` followed by a year or a capitalised name.
    """
    genuine = {item["start_line"] for item in entry["copyrights"] if NOTICE_SIGN.search(item["copyright"])}
    return [(item["holder"], item["start_line"]) for item in entry["holders"] if item["start_line"] in genuine]


def parse(stdout: bytes, command: Command, snapshot) -> list:
    """
    Args:
        stdout: scancode's JSON report.
        command: The command that produced it.
        snapshot: Snapshot the files came from.

    Returns:
        The findings of legal.origin.origin_hits() over the files of this
        chunk, a file scancode timed out on mapped to None; a file of the
        chunk the report leaves out raises KeyError there, and so does a file
        without its times.

    Raises:
        QualityError: scancode wrote no report, named with the last line of
            its stderr, reported an error no file carries, or could not scan a
            file for another reason than its timeout.
    """
    try:
        document = json.loads(stdout)
    except ValueError as error:
        raise QualityError(f"scancode wrote no report, so its files stay unchecked: {last_line(command.log)}") from error
    if not told(document):
        raise QualityError("scancode reported an error, so a file stays unchecked")
    paths = staged(command, snapshot)
    limit = soft_limit(int(command.prefix[command.prefix.index(LIMIT) + 1]))
    rules = {rule["identifier"]: rule for rule in document["license_rule_references"]}
    scanned = {
        paths[int(PurePosixPath(entry["path"]).parts[0])]: scan_of(entry, rules, limit)
        for entry in document["files"]
        if entry["type"] == "file"
    }
    return origin_hits(command, snapshot, scanned)
