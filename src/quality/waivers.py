import posixpath
from dataclasses import replace
from pathlib import Path

from quality import QualityError
from quality.adapters.astgrep import SHARED_FILE
from quality.adapters.unbundled import uncovered_ids
from quality.declared import content
from quality.directives import declared_comment
from quality.fixturecopy import copy_note
from quality.gate import code_hit
from quality.generic.delivery.rights import CALLER_RIGHTS, rights_note
from quality.ignorefile import entry_lines, folder_entries, folder_lines, split_ignored
from quality.ignorefile import parse as parse_ignore
from quality.repo import IGNORE_FILE, NOCHECK_FILE
from quality.report import sorted_hits, without_changed_only
from quality.ruledata import (
    COMMENTS,
    FIXTURE_COPY,
    REFUSED_WAIVER,
    RULE_DIR,
    UNUSED_NOCHECK,
    RuleData,
    gitignore_spec,
    read_yaml,
    require,
)
from quality.suppress import DECLARATION_FILE, idle, nocheck_rule, split_nocheck

NOCHECK_BYTES = b"nocheck:"
AST_GREP = "ast-grep"


def side_entries(data: RuleData, snapshot) -> tuple:
    """
    Args:
        data: Rule data of the run.
        snapshot: One side of the check.

    Returns:
        Its `.qualityignore.yml` entries, then those followed by the entries
        of its `.nocheck` files.

    Raises:
        QualityError: Such a file is malformed or over the size limit, or the
            `.qualityignore.yml` is a symlink.
    """
    entries = parse_ignore(snapshot.ignore_data(), data)
    return entries, entries + folder_entries(snapshot.nocheck_data(), data)


def base_side_entries(repo, data: RuleData, base: str) -> list:
    """
    Args:
        repo: The repository under check.
        data: Rule data of the run.
        base: A commit.

    Returns:
        The `.qualityignore.yml` entries at that commit, none where it holds
        no readable file.
    """
    try:
        blob = repo.blob_at(base, IGNORE_FILE, data.limit("blob_max_bytes"))
        return parse_ignore(blob, data)
    except QualityError:
        return []


def base_waived(data: RuleData, entry) -> bool:
    """
    Args:
        data: Rule data of the run.
        entry: A head-side `.qualityignore.yml` entry.

    Returns:
        Whether it names a rule whose waivers --waivers-from reads from the
        base side, so the head entry is never consulted and cannot be stale.
    """
    return any(rule.waived_from_base() for rule in data.members(entry.rule))


def hard_waivers(repo, data: RuleData, ref: str | None, head_entries: list) -> tuple:
    """
    Args:
        repo: The repository under check.
        data: Rule data of the run.
        ref: The --waivers-from ref, or None.
        head_entries: The head side's `.qualityignore.yml` entries.

    Returns:
        The entries consulted for hard and changed_only rules, the head's
        without a ref, else those at the merge base with it, and the head
        entries that are then never consulted.
    """
    if ref is None:
        return head_entries, []
    base = base_side_entries(repo, data, repo.merge_base(ref))
    return base, [entry for entry in head_entries if base_waived(data, entry)]


def unused_nochecks(data: RuleData, snapshot, paths: list, applied: list) -> list:
    """
    Args:
        data: Rule data of the run.
        snapshot: Snapshot holding the files.
        paths: Files of this run.
        applied: NocheckLine records of the nochecks that named a finding
            of their line, applied or withheld.

    Returns:
        One finding per nocheck that waived nothing on its line although
        a rule it names ran on the file, or although no rule it names can
        fire there in any run; none when --rule leaves this check out. A
        nocheck naming an unwaivable rule is left to refused_waivers(), one
        naming a rule the repository leaves unjudged or a rule of a tool the
        run left uncovered is never judged.
    """
    rule = data.runner_rule(UNUSED_NOCHECK)
    if not data.runs(rule):
        return []
    used = {(item.path, item.line) for item in applied}
    refused = data.unwaivable_ids()
    own = declared_directives(data, snapshot)
    files = {path: snapshot.kinds_of(path) for path in paths if NOCHECK_BYTES in snapshot.data(path)}
    able = able_ids(data, files)
    uncovered = uncovered_ids(snapshot, data.bindings()) | snapshot.unjudged
    return [
        code_hit(rule, path, line, "", snapshot)
        for path in files
        for line, comment in waiver_comments(snapshot, path, own).items()
        if (path, line) not in used
        and nocheck_rule(comment) not in refused
        and idle(nocheck_rule(comment), snapshot.ran.get(path, set()) - uncovered, able.get(path, set()) | uncovered)
    ]


def declared_directives(data: RuleData, snapshot):
    """
    Args:
        data: Rule data of the run.
        snapshot: Snapshot under check.

    Returns:
        A predicate on a file, a comment's 1-based line and its text: True
        where the comment is a directive the snapshot's
        .quality/comments.yml declares, for a file of a language its group
        names, at the place its group allows.

    Raises:
        QualityError: The declaration is malformed, names an unknown
            language or holds a spelling without a linear-time match.
    """
    written = content(snapshot, DECLARATION_FILE)
    if written is None:
        return lambda *_: False
    settings = data.tool(AST_GREP)
    shared = read_yaml(Path(require(settings, RULE_DIR, "tools.yml ast-grep")) / SHARED_FILE)
    declared = declared_comment(
        require(settings, COMMENTS, "tools.yml ast-grep"),
        written,
        set(require(shared, "languages", SHARED_FILE)),
    )

    held = {}

    def own(path: str, line: int, comment: str) -> bool:
        if path not in held:
            held[path] = ast_languages(data, path, snapshot.kinds_of(path))
        start = (line - 1, max(snapshot.lines(path)[line - 1].rfind(comment), 0))
        return any(
            entry["languages"] is None or held[path] & set(entry["languages"])
            for entry in declared.placed(comment, start, snapshot, path)
        )

    return own


def ast_languages(data: RuleData, path: str, kinds: frozenset) -> set:
    """
    Args:
        data: Rule data of the run.
        path: One file.
        kinds: Every kind of the file.

    Returns:
        The ast-grep languages whose rules bind the file.
    """
    return {
        binding.settings["language"]
        for binding in data.every_binding()
        if binding.tool == AST_GREP
        and not binding.rule.excludes(path)
        and binding.binds(data.visible_kinds(binding, path, kinds))
    }


def waiver_comments(snapshot, path: str, own) -> dict:
    """
    Args:
        snapshot: Snapshot holding the file.
        path: One file of the run.
        own: Predicate on a path, a line and a comment's text, True for a
            declared directive.

    Returns:
        Line to comment text of the file's comments that are no declared
        directive.
    """
    return {line: comment for line, comment in snapshot.comments(path).items() if not own(path, line, comment)}


def able_ids(data: RuleData, files: dict) -> dict:
    """
    Args:
        data: Rule data of the run.
        files: Path to every kind of the file.

    Returns:
        Path to the ids of every rule that can fire on it, a binding whose
        enforcer names `files` patterns counting only for the files they
        match, as the run selects them.
    """
    found = {}
    for binding in data.every_binding():
        patterns = binding.settings.get("files")
        named = None if patterns is None else gitignore_spec(patterns)
        chosen = {path: kinds for path, kinds in files.items() if named is None or named.match_file(path)}
        for path, ids in data.ids_per_path([binding], chosen).items():
            found.setdefault(path, set()).update(ids)
    return found


def refused_waivers(data: RuleData, snapshot, paths: list) -> list:
    """
    Args:
        data: Rule data of the run.
        snapshot: Snapshot holding the files.
        paths: Files of this run.

    Returns:
        One finding per inline nocheck, `.nocheck` line or ignore file entry
        whose name equals the id of a rule the catalogue marks
        `waivable: false`, at its own line, its message that name; a group
        name is never refused. Where --rule leaves this check out, only the
        waivers naming a selected rule.
    """
    rule = data.runner_rule(REFUSED_WAIVER)
    refused = frozenset(name for name in data.unwaivable_ids() if data.runs(rule) or name in data.selected)
    if not refused:
        return []
    return [
        code_hit(rule, path, line, name, snapshot)
        for path in paths
        for name, line in named_waivers(snapshot, path)
        if name in refused
    ]


def named_waivers(snapshot, path: str) -> list:
    """
    Args:
        snapshot: Snapshot holding the file.
        path: One file of the run.

    Returns:
        (name, line) per waiver the file holds: its `.nocheck` lines, or
        its inline nochecks plus, for the ignore file, its entries.
    """
    data = snapshot.data(path)
    if posixpath.basename(path) == NOCHECK_FILE:
        return [(match["rule"], number) for number, match in folder_lines(data)]
    entries = entry_lines(data) if path == IGNORE_FILE else []
    if NOCHECK_BYTES not in data:
        return entries
    return entries + [(nocheck_rule(comment), line) for line, comment in snapshot.comments(path).items()]


def refusal_note(hit) -> str:
    return f"{hit.rule.id}: {hit.path}:{hit.line} names {hit.message}, which takes no waiver"


def finding_notes(hits: list) -> list:
    """
    Args:
        hits: Findings the report lists.

    Returns:
        One note per fixture copy naming the copied static file and per
        refused waiver naming the rule it names, and per caller that gives
        too few rights one naming both jobs and one per line of the
        `permissions` it needs, in report order; repository paths, rule
        ids, job ids and names of rights only.
    """
    return [note for hit in sorted_hits(hits) for note in finding_note(hit)]


def finding_note(hit) -> list:
    if hit.rule.enforcer == FIXTURE_COPY:
        return [copy_note(hit)]
    if hit.rule.enforcer == REFUSED_WAIVER:
        return [refusal_note(hit)]
    return rights_note(hit) if hit.rule.id == CALLER_RIGHTS else []


def suppressed(data: RuleData, snapshot, paths: list, hits: list, waivers: tuple) -> tuple:
    """
    Args:
        data: Rule data of the run.
        snapshot: Snapshot the findings came from.
        paths: Files of this run.
        hits: Its findings.
        waivers: The soft and the hard `.qualityignore.yml` entries, then
            the `added` argument of split_nocheck().

    Returns:
        The findings left, the unused nochecks and refused waivers, the
        applied ignore entries and the applied nocheck lines. A nocheck
        withheld from a changed_only finding is not also an unused one.
    """
    *entries, added = waivers
    kept, ignored = split_ignored(hits, *entries)
    kept, nocheck, withheld = split_nocheck(kept, snapshot, added)
    unused, waived = split_ignored(waiver_findings(data, snapshot, paths, nocheck + withheld), *entries)
    return kept, unused, list(dict.fromkeys([*ignored, *waived])), nocheck


def waiver_findings(data: RuleData, snapshot, paths: list, applied: list) -> list:
    return unused_nochecks(data, snapshot, paths, applied) + refused_waivers(data, snapshot, paths)


def unwaived(data: RuleData, snapshot, paths: list, hits: list, head: tuple) -> tuple:
    """
    Args:
        data: Rule data of the run.
        snapshot: Snapshot of one parent.
        paths: Files of this run.
        hits: Its findings.
        head: The soft and the hard entries the head side applies, and the
            map of a renamed file's old path to its new one.

    Returns:
        The findings the gate compares, those on its waivers included, that
        neither a waiver of the parent nor one of those entries clears, and
        a note per kind of waiver of the parent that could not be judged.
    """
    notes = []
    soft, hard, _ = head
    try:
        soft = soft + side_entries(data, snapshot)[1]
    except QualityError as error:
        notes.append(f"base side failed, so its {IGNORE_FILE} and {NOCHECK_FILE} files waive no soft finding: {error}")
    kept, _ = split_ignored(hits, soft, hard)
    kept, nocheck, withheld = split_nocheck(kept, snapshot, None)
    try:
        kept += split_ignored(waiver_findings(data, snapshot, paths, nocheck + withheld), soft, hard)[0]
    except QualityError as error:
        notes.append(f"base side failed, so its unused nochecks are not judged: {error}")
    return [hit for hit in without_changed_only(open_where_moved(kept, head)) if not hit.rule.hard], notes


def open_where_moved(hits: list, head: tuple) -> list:
    """
    Args:
        hits: Findings of one parent.
        head: As for unwaived().

    Returns:
        Those the entries of the head side do not clear at the path the head
        side gives their file.
    """
    soft, hard, renames = head
    moved = [(hit, replace(hit, path=renames[hit.path])) for hit in hits if hit.path in renames]
    still_open = {id(copy) for copy in split_ignored([copy for _, copy in moved], soft, hard)[0]}
    cleared = {id(hit) for hit, copy in moved if id(copy) not in still_open}
    return [hit for hit in hits if id(hit) not in cleared]
