import base64
import json
import os
import re

from quality import QualityError
from quality.adapters.base import Command, known_path, thread_args
from quality.declared import content
from quality.gate import code_hit
from quality.linearre import Automaton, Overworked
from quality.ruledata import require
from quality.shellview import code_view
from quality.suppress import (
    DECLARATION_FILE,
    PATTERN_STEPS,
    PRAGMAS_ALLOWED,
    declaration,
)

PRAGMA_WORK = "pragma_work"


def commands(bound: list, settings: dict, _empty_file) -> list:
    """
    Args:
        bound: Rules with their files.
        settings: The tool's entry in tools.yml with the values of this run.
        _empty_file: Unused.

    Returns:
        One command per rule. A rule setting `multiline` lets its pattern span
        lines; a rule setting `pcre2` gets look-around; a `pattern` list
        matches any of its patterns. --threads carries the run's thread cap.
    """
    return [
        Command(
            [
                "--no-config",
                *thread_args(settings, "--threads"),
                "--no-ignore",
                "--hidden",
                "--json",
                *(["--multiline"] if item.binding.settings.get("multiline") else []),
                *(["--pcre2"] if item.binding.settings.get("pcre2") else []),
                *regexps(require(item.binding.settings, "pattern", f"enforcer of {item.binding.rule.id}")),
                "--",
            ],
            item.files,
            [item],
        )
        for item in bound
    ]


def regexps(pattern) -> list:
    """
    Args:
        pattern: One pattern, or a list of patterns.

    Returns:
        One --regexp option per pattern.
    """
    return [argument for item in ([pattern] if isinstance(pattern, str) else pattern) for argument in ("--regexp", item)]


def operands(command: Command, snapshot, work) -> list:
    """
    Args:
        command: One chunk.
        snapshot: Snapshot holding its files.
        work: Empty working directory of the run, removed afterwards.

    Returns:
        The files under their own paths in the working directory: the
        code_view() copy when the rule sets `code_view` with its `levels` and
        `window`, else a hard link.
    """
    binding = command.bound[0].binding
    view = binding.settings.get("code_view")
    for path in command.files:
        staged = work / path
        staged.parent.mkdir(parents=True, exist_ok=True)
        if view:
            where = f"code_view of {binding.rule.id}"
            levels, window = require(view, "levels", where), require(view, "window", where)
            staged.write_bytes(code_view(snapshot.data(path), levels, window))
        else:
            os.link(snapshot.file(path), staged)
    return list(command.files)


def refuse(result, settings: dict, command: Command) -> None:
    """
    Args:
        result: The finished run.
        settings: The tool's entry in tools.yml.
        command: The command that ran, for one rule.

    Raises:
        QualityError: ripgrep gave up on a file, as on a line too long for
            the pattern, named with the rule.
    """
    if result.code in require(settings, "exit_codes", "tools.yml rg"):
        return
    for line in result.stderr.splitlines():
        path = next((path for path in command.files if line.startswith(os.fsencode(f"rg: {path}: "))), None)
        if path is not None:
            raise QualityError(f"rg could not search {path} for {command.bound[0].binding.rule.id}, so it stays unchecked; one very long line is enough")


def reported_bytes(field: dict) -> bytes:
    return field["text"].encode() if "text" in field else base64.b64decode(field["bytes"])


def reported_path(data: dict) -> str:
    return os.fsdecode(reported_bytes(data["path"]))


def match_rows(data: dict) -> list:
    """
    Args:
        data: One match event of ripgrep's JSON output.

    Returns:
        The line each match starts on.
    """
    text = reported_bytes(data["lines"])
    first = data["line_number"]
    rows = set()
    row = first
    seen = 0
    for start in sorted(item["start"] for item in data["submatches"]):
        row += text.count(b"\n", seen, start)
        seen = start
        rows.add(row)
    return sorted(rows or {first})  # nocheck: clean.default-value -- an event without submatches starts on its first line


def inside_comment(pattern: str, snapshot, path: str, row: int) -> bool:
    comment = snapshot.comment(path, row)
    return comment is not None and re.search(pattern, comment) is not None


def allowed_pragmas(settings: dict, snapshot, where: str) -> list:
    """
    Args:
        settings: The rule's enforcer settings.
        snapshot: Snapshot under check.
        where: The enforcer, named in the error of a missing key.

    Returns:
        Each allowed pragma regex of the snapshot's .quality/comments.yml
        with the `pattern_steps` cap of the settings it runs under; none
        unless the settings set `declared_pragmas`.

    Raises:
        QualityError: The settings set `declared_pragmas` without
            `pattern_steps`, or suppress.declaration() refuses the file.
    """
    data = content(snapshot, DECLARATION_FILE) if settings.get("declared_pragmas") else None
    if data is None:
        return []
    cap = require(settings, PATTERN_STEPS, where)
    return [(pattern, cap) for pattern in declaration(data, None, cap)[PRAGMAS_ALLOWED]]


def pragma_automaton(settings: dict, snapshot, where: str) -> Automaton | None:
    """
    Args:
        settings: The rule's enforcer settings.
        snapshot: Snapshot under check, which keeps the automaton, so its
            `pragma_work` counts over every file and chunk of the run.
        where: The enforcer, named in the error of a missing key.

    Returns:
        The automaton of the allowed pragma regexes, or None without any.

    Raises:
        QualityError: See allowed_pragmas(), or the regexes alone expand to
            more steps than `pragma_work`.
    """
    if where not in snapshot.automata:
        allowed = allowed_pragmas(settings, snapshot, where)
        snapshot.automata[where] = None
        if allowed:
            work = require(settings, PRAGMA_WORK, where)
            patterns = tuple(pattern for pattern, _ in allowed)
            try:
                snapshot.automata[where] = Automaton(patterns, require(settings, PATTERN_STEPS, where), work)
            except Overworked:
                raise QualityError(f"the allowed pragmas of {DECLARATION_FILE} exceed pragma_work {work}") from None
    return snapshot.automata[where]


def excused(allowed: Automaton | None, snapshot, path: str, row: int) -> bool:
    """
    Args:
        allowed: See pragma_automaton().
        snapshot: Snapshot under check.
        path: File of the match.
        row: Line of the match.

    Returns:
        Whether the comment on the line matches an allowed regex.

    Raises:
        QualityError: The allowed regexes cost the comments of the run more
            steps than `pragma_work`.
    """
    comment = snapshot.comment(path, row)
    if allowed is None or comment is None:
        return False
    try:
        return bool(allowed.matches(comment))
    except Overworked:
        raise QualityError(f"{path}:{row}: the allowed pragmas of {DECLARATION_FILE} exceed pragma_work on the comments of this run") from None


def parse(stdout: bytes, command: Command, snapshot) -> list:
    binding = command.bound[0].binding
    pattern = binding.settings["pattern"]
    where = f"enforcer of {binding.rule.id}"
    allowed = pragma_automaton(binding.settings, snapshot, where)
    hits = []
    for line in stdout.splitlines():
        event = json.loads(line)
        if event["type"] != "match":
            continue
        path = known_path(reported_path(event["data"]), snapshot)
        comment_only = binding.settings.get("comment_only")
        for row in match_rows(event["data"]):
            if comment_only and not inside_comment(pattern, snapshot, path, row):
                continue
            if not excused(allowed, snapshot, path, row):
                hits.append(code_hit(binding.rule, path, row, "", snapshot))
    return hits
