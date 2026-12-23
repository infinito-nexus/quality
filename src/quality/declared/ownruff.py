import errno
import json
import os
import posixpath
import re
import resource
import shutil
import time
from dataclasses import dataclass, replace
from pathlib import Path

from quality.adapters.base import Command, all_files, known_path
from quality.adapters.ruff import PYTHON_SUFFIXES, folders_above
from quality.declared.ruffsettings import (
    PYPROJECT,
    RUFF,
    TREE,
    chain_of,
    met_on_the_way,
    outer_settings,
    refusal,
    settings_of,
    swallowing,
)
from quality.gate import code_hit
from quality.process import Unfinished, run_bounded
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
OVERDUE = "the bundled ruff did not finish"
TOO_LONG = "a path is too long for the temporary folder"
SWALLOWED = "a pattern matches the random name of the temporary folder, another run may cover the files"
LATE = "the time for all settings files ran out before the last one"
LIMITS = {resource.RLIMIT_AS: 2 << 30, resource.RLIMIT_FSIZE: 128 << 20}
ARGUMENTS = (
    "check",
    "--no-cache",
    "--no-fix",
    "--no-fix-only",
    "--no-respect-gitignore",
    "--no-force-exclude",
    "--output-format",
    "gitlab",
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


def failures_of(snapshot) -> list:
    """
    Args:
        snapshot: Snapshot ruff ran on.

    Returns:
        What it left uncovered, as the failure of a tool on a base side.
    """
    return [f"{tool}: {reason}" for tool, reason in snapshot.uncovered.items() if tool == TOOL]


def applies(bound: list, snapshot) -> bool:
    """
    Args:
        bound: The rule with its files.
        snapshot: Snapshot holding them; its `uncovered` gains the reason of
            every refused settings file, also of one further above, whose
            `exclude` nobody then asks.

    Returns:
        True when ruff may run with a settings file that governs one of them.
    """
    configs = {group.config for group in groups_of(all_files(bound), snapshot)}
    outer = {above for config in configs for above in outer_settings(config, snapshot)}
    reasons = {config: refusal(config, snapshot) for config in sorted(configs | outer)}
    for reason in filter(None, reasons.values()):
        uncover(bound, snapshot, reason)
    return any(reasons[config] is None for config in configs)


def accepted(snapshot, files: list) -> list:
    return [group for group in groups_of(files, snapshot) if refusal(group.config, snapshot) is None]


def declared(settings: dict, snapshot) -> dict:
    """
    Args:
        settings: The tool's entry in tools.yml.
        snapshot: Snapshot ruff runs on.

    Returns:
        The entry plus that snapshot, which holds the settings files.
    """
    return {**settings, "snapshot": snapshot}


def commands(bound: list, settings: dict, _config_file):
    """
    Args:
        bound: The rule with its files.
        settings: The tool's entry with the values declared() adds.
        _config_file: Unused; ruff finds the settings in its tree.

    Yields:
        One command per settings file, over the files it governs, as long as
        the timeout of the tool has not passed for all of them together.
    """
    snapshot = require(settings, "snapshot", TOOL)
    end = time.monotonic() + require(settings, "timeout", TOOL)
    for group in accepted(snapshot, all_files(bound)):
        if time.monotonic() > end:
            uncover(bound, snapshot, LATE)
            return
        yield Command(list(ARGUMENTS), group.files, bound)


def bounded(argv: list, cwd: str, env: dict, timeout: float):
    return run_bounded(argv, cwd, env, timeout, LIMITS)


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


def grow(tree: Path, real: set, snapshot) -> None:
    """
    Args:
        tree: Folder to create.
        real: The files it holds as they are.
        snapshot: Snapshot holding every file. A submodule has a folder there.
    """
    submodules = snapshot.irregular - snapshot.files.keys()
    for folder in {posixpath.dirname(path) for path in snapshot.files} | submodules:
        (tree / folder).mkdir(parents=True, exist_ok=True)
    for path in snapshot.files:
        if path in real:
            place(snapshot, path, tree / path)
        elif path.endswith(PYTHON_SUFFIXES):
            (tree / path).touch()
        elif path in snapshot.links:
            (tree / path).mkdir()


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
        exists. The working directory holds no settings, so those the run
        takes as a whole are ruff's defaults.

    Raises:
        Unfinished: A path of the repository is too long for the tree, or a
            pattern of an opened settings file matches the random name of the
            working directory, so ruff would leave out every file.
    """
    config = settings_of(command.files[0], snapshot, {})
    projects = {posixpath.join(folder, PYPROJECT) for folder in folders_above(config)} - snapshot.irregular
    met = met_on_the_way(config, snapshot)
    opened = {path for outer in met for path in chain_of(outer, snapshot)}
    if any(swallowing(path, snapshot, work) for path in opened):
        raise Unfinished(SWALLOWED)
    real = {*command.files, *projects, *opened}
    try:
        grow(work / TREE, real, snapshot)
    except OSError as error:
        if error.errno != errno.ENAMETOOLONG:
            raise
        raise Unfinished(TOO_LONG) from None
    return [posixpath.join(TREE, posixpath.dirname(met[0]))]


def overdue(command: Command, snapshot, error: Unfinished) -> list:
    """
    Args:
        command: The command ruff did not finish within the tool's timeout
            and LIMITS, which its settings can cause and smaller chunks would
            not cure.
        snapshot: Snapshot holding its files; its `uncovered` gains the reason.
        error: What ended the run.

    Returns:
        No finding.
    """
    config = settings_of(command.files[0], snapshot, {})
    uncover(command.bound, snapshot, f"{config}: {OVERDUE}: {error}")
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
        stdout: ruff's report, or nothing when it refused the settings.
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
        path = known_path(item["location"]["path"].split("/", 1)[1], snapshot)
        if path in wanted:
            code, lines = item["check_name"], item["location"]["positions"]
            row, last = lines["begin"]["line"], lines["end"]["line"]
            hit = code_hit(rule, path, row, item["description"], snapshot)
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


def without_known(findings: list, hits: list, bindings: dict) -> list:
    """
    Args:
        findings: The findings of a run, after waivers and the gate, which
            needs both sides whole to tell an old finding from a new one.
        hits: Every finding of the checked side, before both.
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

    return [hit for hit in findings if not known(hit)]
