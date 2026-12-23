#!/usr/bin/env kvb-quality-python
from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import NamedTuple

from launch import (
    KNOB,
    Budget,
    Foreign,
    Incomplete,
    advice,
    host_workers,
    medusa_run,
)
from rulebook import Rules, capped, interpreter, package, rules, sealed, taken
from shelf import keyed, recalled, remember
from staging import changed, copy, oversized, relocated, sized
from verdict import Uncovered, Unreadable, cut, findings, shown, uncovered

DECORATION = " \t!⚠️"
ENTRY = ("-E", "-m", "medusa")


class Tool(NamedTuple):
    """
    Attributes:
        medusa: the medusa executable.
        seal: the sealed() sha256 its package must have, None for any.
    """

    medusa: str
    seal: str | None


class Start(NamedTuple):
    """
    Attributes:
        command: the words that start medusa.
        cwd: the directory it runs in.
        package: the folder of the package it runs, None when unknown.
    """

    command: list
    cwd: Path
    package: Path | None


class Job(NamedTuple):
    """
    Attributes:
        start: how medusa is started.
        work: the temporary directory holding tree, reports and home.
        env: medusa's environment.
        names: the tree path of every copied file to its repository path.
        sizes: sized() of every file medusa takes up, by repository path.
    """

    start: Start
    work: Path
    env: dict
    names: dict
    sizes: dict


def started(tool: Tool, work: Path, env: dict[str, str]) -> Start:
    """Returns:
        how tool's medusa is started: the executable itself, or for a tool
        with a seal ENTRY of a private copy of its package, run by the
        interpreter of its shebang from the folder that holds the copy, so
        neither the code of the script on PATH nor a package changed after
        the check runs; Foreign when the copy has another seal. The script
        still picks that interpreter, which no seal covers.
    """
    folder = package(tool.medusa, work, env)
    if tool.seal is None:
        return Start([tool.medusa], work, folder)
    if folder is None:
        raise Foreign(f"{tool.medusa} starts no interpreter that imports a medusa package")
    private = work / "sealed"
    try:
        seal = sealed(folder, private / "medusa")
    except OSError as error:
        raise Foreign(f"{folder} cannot be read ({error.strerror})") from None
    if seal != tool.seal:
        raise Foreign(f"{folder} has the sha256 {seal}, not {tool.seal}")
    return Start([interpreter(tool.medusa)[0], *ENTRY], private, private / "medusa")


def prepared(names: dict[str, str], tree: Path, known: Rules | None) -> tuple[dict[str, str], dict, list[str]]:
    """Returns:
        names after relocated(), sized() of every file medusa takes up by its
        repository path and the repository paths of the rest; Uncovered
        without known rules, when medusa takes up none of the files, or for a
        file over medusa's limits, which no run ever covers.
    """
    if known is None:
        raise Uncovered("medusa's own types, exclusions and limits are unreadable from its source")
    names = relocated(names, tree, known)
    sizes = {names[scratch]: size for scratch, size in sized(tree).items() if taken(scratch, known)}
    missed = sorted(set(names.values()) - sizes.keys())
    if not sizes:
        raise Uncovered(f"medusa scans none of its files, not covered: {shown(missed)}")
    over = oversized(sizes, known)
    if over:
        raise Uncovered(over)
    return names, sizes, missed


def ran(job: Job, deadline: int) -> list[dict]:
    """Returns:
        the findings of one medusa run over the job's tree; Unreadable,
        Uncovered or Incomplete when its report proves less than a complete
        run over every file.
    """
    tree, reports = job.work / "tree", job.work / "reports"
    code, out, lasted = medusa_run(
        [*job.start.command, "scan", str(tree), "--format", "json", "-o", str(reports), "--no-cache",
         "--workers", str(host_workers())],
        job.start.cwd, job.env, deadline,
    )
    try:
        found, summary = findings(reports, tree, job.names, job.start.package)
    except Unreadable as error:
        raise Unreadable(f"{error} (medusa exit {code})") from None
    said = [line.replace(f"{tree}/", "").strip(DECORATION) for line in out.splitlines()]
    never = uncovered(said, summary, job.sizes)
    if never:
        raise Uncovered(never)
    short = cut(code, said, summary, job.sizes)
    if short:
        raise Incomplete(f"{advice(short, capped(job.start.package), lasted)}: {short}")
    return found


def scan(tool: Tool, root: Path, base: str, cache: Path | None, budget: Budget) -> tuple[int, list[dict], list[str]]:
    """Returns:
        the count of scanned files, their findings and the repository paths
        of the copied files medusa never takes up; the findings of a complete
        run are cached in cache; Foreign when tool's seal is another.
    """
    with tempfile.TemporaryDirectory(prefix="kvb-security-") as scratch:
        work = Path(scratch)
        tree, home = work / "tree", work / "home"
        tree.mkdir()
        home.mkdir()
        names = copy(root, changed(root, base), tree)
        if not names:
            return 0, [], []
        env = {**os.environ, "HOME": str(home), KNOB: str(budget.timeout)}
        start = started(tool, work, env)
        names, sizes, missed = prepared(names, tree, rules(start.package))
        key = keyed(tool.medusa, tree, names, missed, env)
        hit = recalled(cache, key) if cache else None
        if hit is not None:
            return len(sizes), hit, missed
        found = ran(Job(start, work, env, names, sizes), budget.deadline)
        if cache:
            remember(cache, key, found)
        return len(sizes), found, missed
