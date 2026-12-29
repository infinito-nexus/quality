import os
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from quality import QualityError, db, dbhome, environment
from quality.adapters import REGISTRY, Collector, Runtime, reads_by_name
from quality.adapters.base import thread_environment
from quality.adapters.builtin import (
    changed_folders,
    folder_items,
    prefix_groups,
    tree_children,
)
from quality.adapters.memory import sized
from quality.adapters.unbundled import reads_worktree, uncovered_notes, worktree_tools
from quality.agent.scratch import Scratch
from quality.baseside import comparing
from quality.bots.offline import bot_hits
from quality.changedlines import changed_lines
from quality.declared import limits, refuse_unfit
from quality.declared.ownruff import without_known
from quality.environment import (
    git_hardening,
    open_repository,
    tool_environment,
    validated_path,
)
from quality.fixturecopy import fixture_copies
from quality.gate import baseline_of, code_hit, merge_baselines, new_hits
from quality.history import finding_key, history_hits
from quality.ignorefile import audit_lines, planned_notes, refuse_stale, stale_names
from quality.legal import answers, index, registry
from quality.legal.checks import split_unchecked, unchecked_notes
from quality.limit.board import BOARD
from quality.options import Options
from quality.optout import (
    checked_entries,
    not_covered_notes,
    switch_off,
    tier_notes,
)
from quality.repo import Repo
from quality.report import (
    Outcome,
    architecture_of,
    legal_of,
    unchecked_of,
    unparsed_notes,
    without_changed_only,
)
from quality.ruledata import (
    BINARY_GUARD,
    FOLDER_ITEMS,
    PREFIX_GROUPS,
    SIZE_GUARD,
    RuleData,
    load,
    locate,
)
from quality.snapshot import (
    BINARY,
    Snapshot,
    catalogue,
    control_notes,
    materialize,
    refuse_control_names,
)
from quality.ux.scope import interface_paths
from quality.waivers import (
    base_side_entries,
    finding_notes,
    hard_waivers,
    side_entries,
    suppressed,
    unwaived,
)

FAST = "fast"
DEEP = "deep"
FAST_TIER = (FAST,)
ALL_TIERS = (FAST, DEEP)
COVERAGE = "coverage"
MODE_TIERS = {"staged": FAST_TIER, "base": ALL_TIERS, "all": ALL_TIERS, COVERAGE: ()}
DEEP_MODES = tuple(mode for mode, tiers in MODE_TIERS.items() if DEEP in tiers)
LAZY_MODES = ("staged",)
HEAD_ONLY_NOTE = "HEAD only: history not scanned"


def tier_of(rule) -> str:
    return rule.tier or FAST


@dataclass(frozen=True, eq=False)
class Session:
    data: RuleData
    repo: Repo
    collector: Collector
    scratch: Path
    tiers: tuple
    bundle: db.Bundle | None
    notes: list
    workflows: list
    lazy: bool
    visibility: str | None = None

    def collect(self, snapshot: Snapshot, paths: list, predicate, base_side: bool) -> list:
        """
        Args:
            snapshot: Snapshot holding the files.
            paths: Files to check.
            predicate: Selects the rules of this run among those of the mode's tiers,
                or None for all of them.
            base_side: True for a parent of the differential gate: a failing tool
                leaves that side without its findings, and skipped files are not named.

        Returns:
            All findings, unfiltered. Files a tool skipped and tools missing on the
            checked side and tools that failed on the base side are added to the notes.
            The base side leaves out every tool reading the work tree and records it
            as uncovered, so no nocheck naming its rules is judged unused there.
        """
        hits, skipped, failures = self.collector.collect(
            snapshot,
            paths,
            lambda rule: tier_of(rule) in self.tiers and (predicate is None or predicate(rule)) and not (base_side and reads_worktree(rule, REGISTRY)),
            base_side,
        )
        if base_side:
            snapshot.uncovered.update(worktree_tools(self.data.bindings(), REGISTRY))
            lines = [f"base side failed, so every finding of that tool counts as new: {failure}" for failure in failures]
        else:
            lines = [f"unchecked: {item.path}: {item.reason}" for item in skipped] + uncovered_notes(snapshot, self.data.bindings())
        self.notes.extend(line for line in dict.fromkeys(lines) if line not in self.notes)
        return hits

    def database_notes(self) -> list:
        return [] if self.bundle is None else [self.bundle.note()]

    def file_gap_rules(self) -> set:
        return {rule.id for rule in self.data.rules if rule.file_gap() and tier_of(rule) in self.tiers and self.data.runs(rule)}

    def snapshot(self, entries: list, label: str) -> Snapshot:
        build = catalogue if self.lazy else materialize
        return build(
            self.repo,
            entries,
            self.scratch / label,
            self.data.limit("blob_max_bytes"),
            self.data.kinds,
        )

    def checked_side(self, entries: list, base: str | None) -> Snapshot:
        """
        Args:
            entries: Tree or index entries of the checked side.
            base: The commit whose time limit rules the run, or None for the
                checked side's own.

        Returns:
            Its snapshot, built under that limit.
        """
        settings = self.snapshot([entry for entry in entries if entry.path == limits.PATH], "limits")
        refuse_unfit(settings)
        BOARD.allow(limits.ruling_seconds(settings, base, self.data.limit("blob_max_bytes")))
        head = self.snapshot(entries, "head")
        refuse_unfit(head)
        return head

    def oversized(self, snapshot: Snapshot, paths: list) -> list:
        """
        Args:
            snapshot: Snapshot the paths were left unread in.
            paths: Unchecked paths of this run.

        Returns:
            One finding per path named like code or like a lockfile a rule of the
            running tiers reads.
        """
        return self.unread_code(SIZE_GUARD, snapshot, paths)

    def binary_code(self, snapshot: Snapshot) -> list:
        """
        Args:
            snapshot: Snapshot the secret scanner ran on.

        Returns:
            One finding per path named like code whose content the secret
            scanner skipped as binary.
        """
        paths = sorted(path for path, reason in snapshot.unread.items() if reason == BINARY)
        return self.unread_code(BINARY_GUARD, snapshot, paths)

    def unread_code(self, enforcer: str, snapshot: Snapshot, paths: list) -> list:
        rule = self.data.runner_rule(enforcer)
        return [
            code_hit(rule, path, None, "", snapshot)
            for path in paths
            if self.data.runs(rule) and (self.data.kinds.code_name(path) or self.read_by_name(path))
        ]

    def read_by_name(self, path: str) -> bool:
        return any(
            tier_of(binding.rule) in self.tiers and reads_by_name(binding, path)
            for bindings in self.data.bindings().values()
            for binding in bindings
        )

    def structure(self, snapshot: Snapshot, folders: list | None, changed: set | None) -> list:
        """
        Args:
            snapshot: Snapshot of a whole tree or index.
            folders: Folders to measure, or None for every folder.
            changed: Paths a fixture copy pair needs one of, or None for every pair.

        Returns:
            Folder size, prefix group and fixture copy findings of those
            folders and paths, of the checks --rule keeps.
        """
        children = tree_children(snapshot)
        chosen = sorted(children) if folders is None else folders
        found = folder_items(self.data.runner_rule(FOLDER_ITEMS), children, chosen) + prefix_groups(
            self.data.runner_rule(PREFIX_GROUPS), children, chosen
        )
        found += fixture_copies(self.data, snapshot, changed)
        return [hit for hit in found if self.data.runs(hit.rule)]

    def pending_notes(self, tiers: tuple) -> list:
        return [f"not checked: {rule.id} needs {', '.join(rule.pending_tools())}" for rule in self.data.pending_rules(tiers)]


@dataclass(frozen=True, eq=False)
class Plan:
    head: Snapshot
    changes: list
    parents: list
    diff: Callable
    soft_entries: list
    hard_entries: list
    added: Callable


def needs_database(data: RuleData, tiers: tuple) -> bool:
    return any(
        data.tools.get(tool, {}).get("database")
        and any(tier_of(binding.rule) in tiers for binding in bindings)
        for tool, bindings in data.bindings().items()
    )


def open_database(options: Options, data: RuleData, tiers: tuple, repository: str) -> db.Bundle | None:
    if not needs_database(data, tiers):
        return None
    dbhome.refuse_checked(options.db, os.environ, repository)
    heal = environment.from_outside("trivy", repository, lambda: update_database(options.db, options.rules)) if options.update_missing else None
    bundle = dbhome.open_healed(dbhome.bundle_root(options.db, os.environ), data.limit("db_max_age_days"), dbhome.utc_now, heal)
    db.warn_if_aging(bundle, data.limit("db_warn_age_days"), data.limit("db_max_age_days"), dbhome.utc_now())
    return bundle


def open_session(options: Options, scratch: Path) -> Session:
    rules_dir = locate(options.rules)
    data = load(rules_dir).select(options.selected)
    threads = sized(options.threads, data.tools, data.limit("memory_share"))
    path_value = validated_path(os.environ)
    repo = open_repository(options.cwd, data.limit("git_timeout"), path_value, os.environ)
    tiers = MODE_TIERS[options.mode]
    bundle = open_database(options, data, tiers, repo.root)
    BOARD.begin()
    home = scratch / "home"
    home.mkdir()
    empty_file = scratch / "empty.yaml"
    empty_file.touch()
    empty_json = scratch / "empty.json"
    empty_json.write_text("{}\n", encoding="utf-8")
    resources = {
        "rules_dir": rules_dir.resolve(),
        "database": bundle,
        "work_dir": scratch,
        "empty_json": empty_json,
        "threads": threads,
        "memory_share": data.limit("memory_share"),
        "licenses": index.source(options.db, os.environ, repo.root),
        "scan_store": answers.place(options.scan_store, os.environ, repo.root),
    }
    runtime = Runtime(
        path_value,
        {**tool_environment(os.pathsep.join(environment.outside(path_value, [Path(repo.root).resolve()])), home, bundle), **git_hardening(repo.env), **thread_environment(threads)},
        empty_file,
        Path(repo.root).resolve(),
        options.verbose,
        resources,
    )
    return Session(data, repo, Collector(data, runtime), scratch, tiers, bundle, [], [], options.mode in LAZY_MODES, options.visibility)


def update_database(option: str | None, rules: str | None, repositories: list | None = None) -> tuple:
    """
    Args:
        option: The --db value, or None for the default location.
        rules: The --rules value, or None for the packaged rule data.
        repositories: The --licenses repositories whose pins get their
            registry licences in a rebuilt licence index, or None to carry
            the previous bundle's index over unchanged.

    Returns:
        The fetched bundle and one line per count of pins left without
        licence data.
    """
    data = load(locate(rules))
    root = dbhome.bundle_root(option, os.environ)
    if not option:
        db.guard_cache(root.parent)
    path_value = validated_path(os.environ)
    if repositories is None:
        return db.update(root, data, path_value, os.environ, index.carried(root)), []
    packages, skipped = registry.licence_packages(data, path_value, repositories, os.environ)
    bundle = db.update(root, data, path_value, os.environ, lambda work: index.write_index(work, packages))
    return bundle, skipped


def parent_baseline(session: Session, plan: Plan, parent: str, index: int):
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


def named_paths(plan: Plan) -> set:
    return {path for change in plan.changes for path in (change.path, change.old_path) if path}


def plan_folders(plan: Plan) -> list:
    return changed_folders(named_paths(plan))


def ungated(hit) -> bool:
    return hit.rule.hard or hit.absolute


def judged(session: Session, plan: Plan, notes: list) -> Outcome:
    """
    Args:
        session: The running check.
        plan: Head snapshot, its changes and the parents to compare with.
        notes: Lines the report carries along.

    Returns:
        Hard and unread-file findings absolute, all other findings through the
        differential gate, the architecture and legal scores of those
        findings, and the files the UX score covers; unchecked legal
        findings become notes.
    """
    changed = {change.path for change in plan.changes}
    notes = notes + control_notes(plan.head, plan.changes)
    oversize = [path for path in plan.head.unchecked if path in changed]
    paths = touched_paths(plan)
    hits = session.collect(plan.head, paths, None, False)
    hits += session.oversized(plan.head, oversize) + session.binary_code(plan.head)
    hits += session.structure(plan.head, plan_folders(plan), changed) + bot_hits(session, plan.head, True, named_paths(plan))
    refuse_stale(stale_names(plan.soft_entries, hits, set(paths), session.file_gap_rules()))
    waivers = (plan.soft_entries, plan.hard_entries, lambda gaps: added_lines(session, plan, gaps))
    kept, unused, ignored, nocheck = suppressed(session.data, plan.head, paths, hits, waivers)
    kept += unused
    findings = [hit for hit in kept if ungated(hit)]
    soft = [hit for hit in kept if not ungated(hit)]
    if soft:
        findings += new_hits(soft, plan_baseline(comparing(session, soft), plan), added_lines(session, plan, soft))
    findings, undecided = split_unchecked(without_known(findings, hits, session.data.bindings()))
    unchecked = unchecked_of(plan.head, changed)
    scores = (architecture_of(findings), legal_of(findings, undecided))
    interface = interface_paths(session, plan.head, plan.changes)
    return Outcome(findings, ignored, nocheck, unchecked, notes + unchecked_notes(undecided), [], sorted(plan.head.unparsed), *scores, None, interface)


def added_lines(session: Session, plan: Plan, hits: list) -> dict:
    """
    Args:
        session: The running check.
        plan: The plan whose `added` diffs one list of paths.
        hits: Soft findings the gate orders, or the findings whose nocheck
            the head side may not hold.

    Returns:
        changed_lines() of the plan's changes, a file the patch leaves out
        counting as added on every line.
    """
    return changed_lines(plan.changes, plan.added, hits, session.data.limit("argv_max_bytes"))


def touched_paths(plan: Plan) -> list:
    return sorted(
        change.path
        for change in plan.changes
        if change.status != "deleted" and change.path in plan.head.files
    )


def plan_baseline(session: Session, plan: Plan):
    return merge_baselines(
        [parent_baseline(session, plan, parent, index) for index, parent in enumerate(plan.parents)]
    )


def check_all(session: Session, options: Options) -> Outcome:
    base = None if options.waivers is None else session.repo.merge_base(options.waivers)
    head = session.checked_side(session.repo.index_entries(), base)
    tree = session.repo.index_tree()
    if not head.files and not head.unchecked:
        raise QualityError("--all found zero files in the index")
    refuse_control_names(head.unread)
    disabled = switch_off(session.collector, head)
    hits = session.collect(head, head.paths(), None, False)
    hits += session.oversized(head, head.unchecked) + session.binary_code(head)
    hits += session.structure(head, None, None) + bot_hits(session, head, True, ())
    head_entries, soft = side_entries(session.data, head)
    entries, unread = hard_waivers(session.repo, session.data, options.waivers, head_entries)
    kept, unused, ignored, nocheck = suppressed(session.data, head, head.paths(), hits, (soft, entries, None))
    checked = checked_entries(session.data, soft, {**disabled, **head.uncovered}, head.unjudged)
    refuse_stale([entry for entry in checked if entry not in ignored and entry not in unread])
    findings, undecided = split_unchecked(without_known(without_changed_only(kept + unused), hits, session.data.bindings()))
    notes = session.database_notes() + planned_notes(head_entries, head.tracked, session.data) + not_covered_notes(disabled) + session.pending_notes(ALL_TIERS) + unparsed_notes(kept) + unchecked_notes(undecided)
    if session.repo.is_shallow():
        notes.append(HEAD_ONLY_NOTE)
    pending = [rule.id for rule in session.data.pending_rules(ALL_TIERS)]
    return Outcome(findings, ignored, nocheck, unchecked_of(head, None), notes, pending, sorted(head.unparsed), None, None, tree, None, tuple(sorted(head.tools)))


def check_staged(session: Session, _options: Options) -> Outcome:
    repo = session.repo
    first_parent = repo.head() or repo.empty_tree()
    changes = repo.staged_changes(first_parent)
    notes = session.pending_notes(FAST_TIER) + tier_notes(session.data, DEEP, DEEP_MODES)
    if not changes:
        return Outcome([], [], [], [], notes, [], [], architecture_of([]), legal_of([], []), None, frozenset())
    head = session.checked_side(repo.index_entries(), None)
    merge_head = repo.merge_head()
    parents = [first_parent, merge_head] if merge_head else [first_parent]
    entries, soft = side_entries(session.data, head)
    plan = Plan(head, changes, parents, repo.staged_changes, soft, entries, lambda paths: repo.added_lines(first_parent, None, paths))
    return judged(session, plan, notes)


def check_base(session: Session, options: Options) -> Outcome:
    repo = session.repo
    base = repo.merge_base(options.ref)
    refuse_control_names(path for commit in repo.commits(base) for path in repo.touched_paths(commit))
    changes = repo.range_changes(base, "HEAD")
    head_tree = repo.tree_entries("HEAD")
    head = session.checked_side(head_tree, base)
    head_entries, soft = side_entries(session.data, head)
    base_entries = base_side_entries(repo, session.data, base)
    notes = session.database_notes() + audit_lines(base_entries, head_entries) + session.pending_notes(ALL_TIERS)

    def diff(parent: str) -> list:
        return repo.range_changes(parent, "HEAD")

    plan = Plan(head, changes, [base], diff, soft, base_entries, lambda paths: repo.added_lines(base, "HEAD", paths))
    outcome = judged(session, plan, notes)
    head_blobs = {(entry.path, entry.oid) for entry in head_tree}
    history = history_hits(session, base, base_entries, head_blobs)
    findings = [hit for hit in outcome.findings if finding_key(hit) not in history.at_head]
    return replace(
        outcome,
        findings=findings + history.found,
        ignored=outcome.ignored + [item for item in history.ignored if item not in outcome.ignored],
        unchecked=sorted({*outcome.unchecked, *history.unchecked}),
    )


HANDLERS = {"all": check_all, "base": check_base, "staged": check_staged}


def check(options: Options) -> Outcome:
    """
    Args:
        options: Mode and settings from the command line.

    Returns:
        The finished outcome.

    Raises:
        QualityError: Usage, configuration, missing tool or fail-closed abort.
    """
    with Scratch("quality-", None) as scratch:
        session = open_session(options, scratch)
        session.repo.assert_no_conflict()
        outcome = HANDLERS[options.mode](session, options)
        return replace(outcome, notes=[*outcome.notes, *session.notes, *finding_notes(outcome.findings)], workflows=tuple(session.workflows))
