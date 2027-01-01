#!/usr/bin/env kvb-quality-python
from __future__ import annotations

import sys
from pathlib import Path
from typing import NamedTuple

from confine import (
    LINTERS,
    lead,
    linters,
    named,
    passed,
    proven,
    room,
    silent,
    surroundings,
)
from launch import (
    KNOB,
    MEDUSA,
    Budget,
    Foreign,
    Incomplete,
    advice,
    host_workers,
    medusa_run,
)
from rulebook import Rules, capped, package, rules, sealed, taken
from shelf import keyed, recalled, remember
from staging import changed, copy, oversized, relocated, sized
from verdict import Uncovered, Unreadable, cut, findings, shown, uncovered

from quality import QualityError
from quality.agent.repository import own_roots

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


class Scanned(NamedTuple):
    """
    Attributes:
        files: the count of files medusa scanned.
        found: their findings.
        missed: the repository paths of the changed files that could not be
            read or that medusa never takes up.
        unfollowed: the changed links, submodules and nested repositories.
        linters: each of LINTERS to whether it found a known fault; empty when
            the change holds no file for medusa.
    """

    files: int
    found: list
    missed: list
    unfollowed: list
    linters: dict


class Job(NamedTuple):
    """
    Attributes:
        start: how medusa is started.
        work: the private folder of the scan, holding tree, reports and
            surroundings().
        env: medusa's environment.
        names: the tree path of every copied file to its repository path.
        sizes: sized() of every file medusa takes up, by repository path.
    """

    start: Start
    work: Path
    env: dict
    names: dict
    sizes: dict


def led(tool: Tool, roots: list[Path]) -> list[str]:
    """Returns:
        lead() of tool's medusa; Foreign when it lies inside roots.
    """
    try:
        return lead(tool.medusa, MEDUSA, roots)
    except QualityError as error:
        raise Foreign(str(error)) from None


def started(tool: Tool, own: list[str], work: Path, env: dict[str, str]) -> Start:
    """Returns:
        how tool's medusa is started: the executable itself, by own, its
        led(), since env's PATH does not hold its interpreter, or for a tool
        with a seal ENTRY of a private copy of its package, run by that
        interpreter from the folder that holds the copy, so neither the code
        of the script on PATH nor a package changed after the check runs;
        Foreign when the copy has another seal. The script still picks that
        interpreter, which no seal covers.
    """
    folder = package(own, work, env)
    if tool.seal is None:
        return Start([*own, tool.medusa], work, folder)
    if folder is None:
        raise Foreign(f"{tool.medusa} starts no interpreter that imports a medusa package")
    private = work / "sealed"
    try:
        seal = sealed(folder, private / "medusa")
    except OSError as error:
        raise Foreign(f"{folder} cannot be read ({error.strerror})") from None
    if seal != tool.seal:
        raise Foreign(f"{folder} has the sha256 {seal}, not {tool.seal}")
    return Start([own[0], *ENTRY], private, private / "medusa")


def prepared(names: dict[str, str], unread: list[str], tree: Path, known: Rules | None) -> tuple[dict[str, str], dict, list[str]]:
    """Returns:
        names after relocated(), sized() of every file medusa takes up by its
        repository path and the repository paths of the rest, unread among
        them; Uncovered
        without known rules, when two files got one tree path, when medusa
        takes up none of the files, or for a file over medusa's limits, which
        no run ever covers.
    """
    if known is None:
        raise Uncovered("medusa's own types, exclusions and limits are unreadable from its source")
    every = set(names.values())
    names, withdrawn = relocated(names, tree, known)
    if len(names) + withdrawn != len(every):
        raise Uncovered(f"only {len(names)} of {len(every) - withdrawn} files kept a tree path of their own")
    sizes = {names[scratch]: size for scratch, size in sized(tree).items() if taken(scratch, known)}
    missed = sorted([*every - sizes.keys(), *unread])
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


def scan(tool: Tool, root: Path, base: str, cache: Path | None, budget: Budget) -> Scanned:
    """Returns:
        what one scan of the files changed since base covers and finds; the
        findings of a complete run are cached in cache.

    Raises:
        Uncovered: none of the changed files could be read, or as prepared()
            and ran() have it.
        Incomplete: TMPDIR has no room(), or as ran() has it.
        Foreign: tool lies inside the repository or has another seal.
    """
    with room() as work:
        tree, active = work / "tree", work / "venv"
        tree.mkdir()
        names, unread, unfollowed = copy(root, changed(root, base, work / "index"), tree)
        (active / "bin").mkdir(parents=True)
        if not names and unread:
            raise Uncovered(f"none of its files could be read, not covered: {shown(unread)}")
        if not names:
            return Scanned(0, [], [], unfollowed, {})
        roots = own_roots(root)
        own = led(tool, roots)
        there = linters(active / "bin", roots, own)
        env = {**surroundings(work, active, roots), KNOB: str(budget.timeout)}
        found = proven(there, active / "bin", work, env)
        print("\n".join(filter(None, [passed(there), silent(there, found), named(found)])), file=sys.stderr)
        start = started(tool, own, work, env)
        names, sizes, missed = prepared(names, unread, tree, rules(start.package))
        key = keyed([tool.medusa, *found.values()], tree, names, missed, env)
        hits = recalled(cache, key) if cache else None
        if hits is None:
            hits = ran(Job(start, work, env, names, sizes), budget.deadline)
            if cache:
                remember(cache, key, hits)
        return Scanned(len(sizes), hits, missed, unfollowed, {name: name in found for name in LINTERS})
