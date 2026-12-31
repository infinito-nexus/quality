import functools
from dataclasses import dataclass, replace

from quality.adapters import Collector
from quality.adapters.builtin import changed_folders
from quality.bots.offline import bot_hits
from quality.gate import baseline_of, merge_baselines
from quality.ruledata import BUILTIN, REFUSED_WAIVER, UNUSED_NOCHECK, RuleData
from quality.snapshot import catalogue
from quality.waivers import unwaived

WAIVER_CHECKS = (UNUSED_NOCHECK, REFUSED_WAIVER)


@dataclass(frozen=True, eq=False)
class Compared(RuleData):
    """
    Args:
        whole: The rule data of the checked side, which `selected` narrows
            to the rules the gate compares.
    """

    whole: RuleData

    def bindings(self) -> dict:
        """
        Returns:
            Tool to the bindings a parent runs. An external tool that one
            compared rule binds keeps every binding it has on the checked
            side, so its command and its gaps stay those of a full run; the
            builtin checks run one by one, so only the compared ones stay.
        """
        kept = {tool: self.answering(tool, bindings) for tool, bindings in self.whole.bindings().items()}
        return {tool: bindings for tool, bindings in kept.items() if bindings}

    def answering(self, tool: str, bindings: list) -> list:
        compared = [binding for binding in bindings if self.runs(binding.rule)]
        return compared if tool == BUILTIN or not compared else bindings


def comparing(session, soft: list):
    """
    Args:
        session: The running check.
        soft: Head-side findings the gate compares with the parents.

    Returns:
        The session a parent is judged with. The gate compares findings of
        one rule only with findings of the same rule, so a rule without a
        finding in soft is left out there. A nocheck counts as unused only
        after every rule ran, so a finding of WAIVER_CHECKS keeps them all.
    """
    rules = {hit.rule.id: hit.rule for hit in soft}
    if any(rule.enforcer in WAIVER_CHECKS for rule in rules.values()):
        return session
    data = Compared(**{**vars(session.data), "selected": frozenset(rules), "whole": session.data})
    return replace(session, data=data, collector=Collector(data, session.collector.runtime))


def earlier(session, parents: list):
    """
    Args:
        session: The running check.
        parents: The commits the checked side is compared with.

    Returns:
        A function to the Snapshot of each parent, none of its files written
        yet, for a rule that asks what stood there before. The first call
        reads the trees, and a run without such a rule never does.
    """

    @functools.cache
    def snapshots() -> list:
        limit = session.data.limit("blob_max_bytes")
        return [
            catalogue(session.repo, session.repo.tree_entries(parent), session.scratch / f"before-{index}", limit, session.data.kinds)
            for index, parent in enumerate(parents)
        ]

    return snapshots


def touched_paths(plan) -> list:
    """
    Args:
        plan: The checked side with its changes.

    Returns:
        The changed files that stand on that side, in path order.
    """
    return sorted(
        change.path
        for change in plan.changes
        if change.status != "deleted" and change.path in plan.head.files
    )


def parent_baseline(session, plan, parent: str, index: int):
    snapshot = session.snapshot(session.repo.tree_entries(parent), f"base-{index}")
    renames_back = {change.path: change.old_path for change in plan.diff(parent) if change.status == "renamed"}
    wanted = {
        renames_back.get(change.path, change.path)  # nocheck: clean.default-value -- a path that was not renamed keeps its name
        for change in plan.changes
        if change.status != "deleted"
    }
    wanted |= {change.old_path for change in plan.changes if change.old_path}
    paths = sorted(path for path in wanted if path in snapshot.files)
    hits = session.collect(snapshot, paths, None, True)
    hits += session.structure(snapshot, plan_folders(plan), wanted) + bot_hits(session, snapshot, False, ())
    renames = {old: new for new, old in renames_back.items()}
    kept, notes = unwaived(session.data, snapshot, paths, hits, (plan.soft_entries, plan.hard_entries, renames))
    session.notes.extend(notes)
    return baseline_of(kept, renames)


def named_paths(plan) -> set:
    return {path for change in plan.changes for path in (change.path, change.old_path) if path}


def plan_folders(plan) -> list:
    return changed_folders(named_paths(plan))


def plan_baseline(session, plan):
    return merge_baselines(
        [parent_baseline(session, plan, parent, index) for index, parent in enumerate(plan.parents)]
    )
