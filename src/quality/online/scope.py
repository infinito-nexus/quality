import posixpath
from dataclasses import dataclass
from pathlib import Path

from quality.declared.pinfile import PATH as PINS_FILE
from quality.repo import IGNORE_FILE, NOCHECK_FILE, Repo
from quality.ruledata import RuleData
from quality.snapshot import Snapshot, materialize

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
    """

    head: Snapshot
    paths: list
    parents: list


def holds_waivers(entry) -> bool:
    return posixpath.basename(entry.path) in CONTROL_FILES


def sides_of(repo: Repo, options) -> tuple:
    """
    Args:
        repo: The repository under check.
        options: The Options of `quality check`.

    Returns:
        The files of the side under check and those of each side the change
        starts from, none under --all. A file staged from now on is in none.
    """
    if options.mode == "base":
        return repo.tree_entries("HEAD"), [repo.tree_entries(repo.merge_base(options.ref))]
    entries = repo.index_entries()
    if options.mode == "all":
        return entries, []
    merged = repo.merge_head()
    starts = [repo.head() or repo.empty_tree(), *([merged] if merged else [])]
    return entries, [repo.tree_entries(start) for start in starts]


def changed(before: list, after: list) -> set:
    return {entry.path for entry in set(before) ^ set(after)}


def scope_of(repo: Repo, data: RuleData, sides: tuple, scratch: Path) -> Scope:
    """
    Args:
        repo: The repository under check.
        data: Rule data of the run.
        sides: See sides_of().
        scratch: Empty directory for the snapshots.

    Returns:
        What the run looks at.
    """

    def side(entries: list, wanted: set | None, label: str) -> Snapshot:
        kept = [entry for entry in entries if wanted is None or entry.path in wanted or holds_waivers(entry)]
        return materialize(repo, kept, scratch / label, data.limit("blob_max_bytes"), data.kinds)

    entries, starts = sides
    if not starts:
        head = side(entries, None, "head")
        return Scope(head, head.paths(), [])
    changes = [changed(start, entries) for start in starts]
    head = side(entries, changes[0], "head")
    parents = [side(start, changes[0] | change, f"start-{index}") for index, (start, change) in enumerate(zip(starts, changes, strict=True))]
    return Scope(head, sorted(changes[0] & head.files.keys()), parents)
