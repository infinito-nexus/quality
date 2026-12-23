import posixpath
from dataclasses import dataclass
from pathlib import Path

from quality.declared.pinfile import PATH as PINS_FILE
from quality.repo import IGNORE_FILE, NOCHECK_FILE, Repo
from quality.ruledata import RuleData
from quality.snapshot import Snapshot, materialize
from quality.waivers import base_side_entries, hard_waivers, side_entries

CONTROL_FILES = frozenset({IGNORE_FILE, NOCHECK_FILE, posixpath.basename(PINS_FILE)})


@dataclass(frozen=True)
class Scope:
    """
    Args:
        head: The side under check: the whole index under --all, else the
            files the change touches, with the files that hold waivers.
        paths: Files of the run.
        parents: The same files on each side the change starts from, none
            under --all.
        hard: The ignore entries a hard rule heeds: under --base and with
            --waivers-from those of the base side, so no change waives its
            own finding.
    """

    head: Snapshot
    paths: list
    parents: list
    hard: list


def waiver_files(repo: Repo, data: RuleData, scratch: Path) -> Snapshot:
    """
    Args:
        repo: The repository under check.
        data: Rule data of the run.
        scratch: Empty directory for the snapshot.

    Returns:
        The files of the index that hold waivers.
    """
    return materialize(repo, [entry for entry in repo.index_entries() if holds_waivers(entry)], scratch / "waivers", data.limit("blob_max_bytes"), data.kinds)


def holds_waivers(entry) -> bool:
    return posixpath.basename(entry.path) in CONTROL_FILES


def scope_of(repo: Repo, data: RuleData, options, tree: str | None, scratch: Path) -> Scope:
    """
    Args:
        repo: The repository under check.
        data: Rule data of the run.
        options: The Options of `quality check`.
        tree: The tree the report of an --all check names, or None where
            the index matches none.
        scratch: Empty directory for the snapshots.

    Returns:
        What the run looks at.
    """

    def side(entries: list, wanted: set | None, label: str) -> Snapshot:
        kept = [entry for entry in entries if wanted is None or entry.path in wanted or holds_waivers(entry)]
        return materialize(repo, kept, scratch / label, data.limit("blob_max_bytes"), data.kinds)

    if options.mode == "all":
        head = side(repo.index_entries() if tree is None else repo.tree_entries(tree), None, "head")
        return Scope(head, head.paths(), [], hard_waivers(repo, data, options.waivers, side_entries(data, head)[0])[0])
    starts, diff, entries = change_of(repo, options)
    wanted = names_of(diff(starts[0]))
    head = side(entries(), wanted, "head")
    parents = [side(repo.tree_entries(start), wanted | names_of(diff(start)), f"start-{index}") for index, start in enumerate(starts)]
    hard = base_side_entries(repo, data, starts[0]) if options.mode == "base" else side_entries(data, head)[0]
    return Scope(head, sorted(wanted & head.files.keys()), parents, hard)


def change_of(repo: Repo, options) -> tuple:
    """
    Args:
        repo: The repository under check.
        options: The Options of a --staged or --base check.

    Returns:
        The revisions the change starts from, a function from one of them
        to the Change records since, and one that reads the entries it ends
        at. Read after those records, they hold each file staged meanwhile.
    """
    if options.mode == "base":
        return [repo.merge_base(options.ref)], lambda start: repo.range_changes(start, "HEAD"), lambda: repo.tree_entries("HEAD")
    merged = repo.merge_head()
    starts = [repo.head() or repo.empty_tree(), *([merged] if merged else [])]
    return starts, repo.staged_changes, repo.index_entries


def names_of(changes: list) -> set:
    return {name for change in changes for name in (change.path, change.old_path) if name}
