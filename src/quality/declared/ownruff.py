import json
import os
import posixpath
import re
import shutil
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path

from quality.adapters.base import Command, all_files, known_path, relative
from quality.adapters.ruff import PYTHON_SUFFIXES, folders_above
from quality.declared.ruffsettings import (
    PYPROJECT,
    RUFF,
    TREE,
    chain_of,
    met_on_the_way,
    refusal,
    settings_of,
)
from quality.gate import code_hit
from quality.ruledata import require

TOOL = "own-ruff"
SEPARATOR = "; "
EXECUTABLE = "100755"
CAUSES = (
    (re.compile(rb"Required version `"), "required-version does not admit the bundled ruff"),
    (re.compile(rb"unknown field `([\w-]{1,64})`"), "the bundled ruff knows no setting {}"),
    (re.compile(rb"Unknown rule selector `([\w-]{1,64})`"), "the bundled ruff knows no rule {}"),
    (re.compile(rb"Rule `([\w-]{1,64})` was removed"), "the bundled ruff knows no rule {}"),
)
REFUSED = "the bundled ruff refuses these settings"
OVERDUE = "the bundled ruff ran past its time limit"
ARGUMENTS = (
    "check",
    "--no-cache",
    "--no-fix",
    "--no-fix-only",
    "--no-respect-gitignore",
    "--no-force-exclude",
    "--output-format",
    "json",
    "--",
)


@dataclass(frozen=True, eq=False)
class Group:
    """
    Args:
        config: The settings file closest to every file of the group.
        files: Those files.
    """

    config: str
    files: list


def groups_of(files: list, snapshot) -> list:
    known = {}
    grouped = {}
    for path in files:
        config = settings_of(path, snapshot, known)
        if config is not None:
            grouped.setdefault(config, []).append(path)
    return [Group(config, members) for config, members in sorted(grouped.items())]


def uncover(bound: list, snapshot, reason: str) -> None:
    tool = bound[0].binding.tool
    said = snapshot.uncovered[tool].split(SEPARATOR) if tool in snapshot.uncovered else []
    snapshot.uncovered[tool] = SEPARATOR.join(dict.fromkeys([*said, reason]))


def applies(bound: list, snapshot) -> bool:
    """
    Args:
        bound: The rule with its files.
        snapshot: Snapshot holding them; its `uncovered` gains the reason of
            every refused settings file.

    Returns:
        True when ruff may run with a settings file that governs one of them.
    """
    reasons = [refusal(group.config, snapshot) for group in groups_of(all_files(bound), snapshot)]
    for reason in reasons:
        if reason is not None:
            uncover(bound, snapshot, reason)
    return None in reasons


def accepted(snapshot, files: list) -> list:
    return [group for group in groups_of(files, snapshot) if refusal(group.config, snapshot) is None]


def declared(settings: dict, snapshot) -> dict:
    """
    Args:
        settings: The tool's entry in tools.yml.
        snapshot: Snapshot ruff runs on.

    Returns:
        The entry plus `groups`, which maps files to the groups ruff runs on.
    """
    return {**settings, "groups": partial(accepted, snapshot)}


def commands(bound: list, settings: dict, _config_file) -> list:
    """
    Args:
        bound: The rule with its files.
        settings: The tool's entry with the values declared() adds.
        _config_file: Unused; ruff finds the settings in its tree.

    Returns:
        One command per settings file, over the files it governs.
    """
    groups = require(settings, "groups", TOOL)(all_files(bound))
    return [Command(list(ARGUMENTS), group.files, bound) for group in groups]


def place(snapshot, path: str, target: Path) -> None:
    """
    Args:
        snapshot: Snapshot holding the file.
        path: The file.
        target: Where ruff finds it: a link, or a copy with the executable
            bit git records, which the EXE rules read.
    """
    if snapshot.files[path].mode == EXECUTABLE:
        shutil.copyfile(snapshot.file(path), target)
        target.chmod(0o755)
    else:
        os.link(snapshot.file(path), target)


def operands(command: Command, snapshot, work: Path) -> list:
    """
    Args:
        command: One chunk of a settings file's command.
        snapshot: Snapshot holding its files.
        work: Empty working directory of the run, removed afterwards.

    Returns:
        The folder of the outermost settings file met_on_the_way() names, in
        a tree of the snapshot's folders. It holds the chunk's files, the
        settings files ruff opens for them, each pyproject.toml above, read
        for `requires-python` alone, and an empty stand-in for every other
        Python file and link, since ruff looks up only whether a module
        exists. The working directory holds no
        settings, so those the run takes as a whole are ruff's defaults.
    """
    config = settings_of(command.files[0], snapshot, {})
    projects = {posixpath.join(folder, PYPROJECT) for folder in folders_above(config)} - snapshot.irregular
    met = met_on_the_way(config, snapshot)
    real = {*command.files, *projects, *(path for outer in met for path in chain_of(outer, snapshot))}
    tree = work / TREE
    for folder in {posixpath.dirname(path) for path in snapshot.files}:
        (tree / folder).mkdir(parents=True, exist_ok=True)
    for path in snapshot.files:
        if path in real:
            place(snapshot, path, tree / path)
        elif path.endswith(PYTHON_SUFFIXES):
            (tree / path).touch()
        elif path in snapshot.links:
            (tree / path).mkdir()
    return [posixpath.join(TREE, posixpath.dirname(met[0]))]


def overdue(command: Command, snapshot) -> list:
    """
    Args:
        command: The command ruff did not finish within the tool's timeout,
            which its settings can cause and smaller chunks would not cure.
        snapshot: Snapshot holding its files; its `uncovered` gains the reason.

    Returns:
        No finding.
    """
    config = settings_of(command.files[0], snapshot, {})
    uncover(command.bound, snapshot, f"{config}: {OVERDUE}")
    return []


def cause(log: bytes) -> str:
    """
    Args:
        log: What ruff wrote to stderr before it exited with an error.

    Returns:
        Why, in words of our own and at most the name of a setting or rule.
    """
    for pattern, reason in CAUSES:
        found = pattern.search(log)
        if found is not None:
            return reason.format(*(name.decode("utf-8", "replace") for name in found.groups()))
    return REFUSED


def parse(stdout: bytes, command: Command, snapshot) -> list:
    """
    Args:
        stdout: ruff's JSON, or nothing when it refused the settings.
        command: The command that ran, its log included.
        snapshot: Snapshot holding the files; its `uncovered` gains the
            reason of a refusal.

    Returns:
        One finding per diagnostic on a file of the command, with ruff's
        code as value and in its fingerprint, as a rule id is, and the lines
        ruff names as its side.
    """
    if not stdout:
        met = met_on_the_way(settings_of(command.files[0], snapshot, {}), snapshot)
        config = next((path for path in met if f"/{TREE}/{path}`".encode() in command.log), met[-1])
        uncover(command.bound, snapshot, f"{config}: {cause(command.log)}")
        return []
    rule = command.bound[0].binding.rule
    wanted = set(command.files)
    hits = []
    for item in json.loads(stdout):
        path = known_path(relative(item["filename"], snapshot.root.parent).split("/", 2)[2], snapshot)
        if path in wanted:
            code, row = item["code"], item["location"]["row"]
            hit = code_hit(rule, path, row, f"{code} {item['message']}", snapshot)
            last = item["end_location"]["row"]
            hits.append(replace(hit, value=code, source=f"{hit.source} {code}", side=(path, row, last)))
    return hits


def owners_of(bindings: dict) -> dict:
    """
    Args:
        bindings: Tool name to its rule bindings.

    Returns:
        ruff code to the catalogue rule that reports the same problem: the
        rule binding the code, or the one `same_as` names for another tool.
    """
    owners = {}
    for binding in bindings.get(TOOL, ()):
        owners |= require(binding.settings, "same_as", TOOL)
    for binding in bindings.get(RUFF, ()):
        codes = (*binding.settings.get("codes", ()), *binding.settings.get("always_reported", ()))
        owners |= dict.fromkeys(codes, binding.rule.id)
    return owners


def without_known(hits: list, bindings: dict) -> list:
    """
    Args:
        hits: Every finding of one side, before any waiver.
        bindings: Tool name to its rule bindings.

    Returns:
        The findings less those of the repository's settings that owners_of
        gives a catalogue rule which reports the same line or whole file.
    """
    owners = owners_of(bindings)
    reported = {(hit.rule.id, hit.path, hit.line) for hit in hits}

    def known(hit) -> bool:
        owner = owners.get(hit.value) if hit.tool == TOOL else None
        return any((owner, hit.path, line) in reported for line in (hit.line, None))

    return [hit for hit in hits if not known(hit)]
