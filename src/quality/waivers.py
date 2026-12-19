import posixpath

from quality import QualityError
from quality.adapters.unbundled import uncovered_ids
from quality.fixturecopy import copy_note
from quality.gate import code_hit
from quality.ignorefile import entry_lines, folder_lines, split_ignored
from quality.ignorefile import parse as parse_ignore
from quality.repo import IGNORE_FILE, NOCHECK_FILE
from quality.report import sorted_hits
from quality.ruledata import (
    COMMENTS,
    FIXTURE_COPY,
    REFUSED_WAIVER,
    UNUSED_NOCHECK,
    RuleData,
    gitignore_spec,
    require,
)
from quality.suppress import (
    DECLARATION_FILE,
    declared_comment,
    idle,
    nocheck_rule,
    split_nocheck,
)

NOCHECK_BYTES = b"nocheck:"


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
        blob = repo.ignore_blob(base, data.limit("blob_max_bytes"))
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
        naming a rule of a tool the run left uncovered is never judged.
    """
    rule = data.runner_rule(UNUSED_NOCHECK)
    if not data.runs(rule):
        return []
    used = {(item.path, item.line) for item in applied}
    refused = data.unwaivable_ids()
    own = declared_directives(data, snapshot)
    files = {path: snapshot.kinds_of(path) for path in paths if NOCHECK_BYTES in snapshot.data(path)}
    able = able_ids(data, files)
    uncovered = uncovered_ids(snapshot, data.bindings())
    return [
        code_hit(rule, path, line, "", snapshot)
        for path in files
        for line, comment in waiver_comments(snapshot, path, own).items()
        if (path, line) not in used
        and nocheck_rule(comment) not in refused
        and idle(nocheck_rule(comment), snapshot.ran.get(path, set()), able.get(path, set()) | uncovered)
    ]


def declared_directives(data: RuleData, snapshot):
    """
    Args:
        data: Rule data of the run.
        snapshot: Snapshot under check.

    Returns:
        A predicate on a comment's text: True where the comment is a
        directive the snapshot's .quality/comments.yml declares.
    """
    found = None
    if DECLARATION_FILE in snapshot.files:
        found = declared_comment(require(data.tool("ast-grep"), COMMENTS, "tools.yml ast-grep"), snapshot.data(DECLARATION_FILE))
    return lambda comment: found is not None and found.fullmatch(comment) is not None


def waiver_comments(snapshot, path: str, own) -> dict:
    """
    Args:
        snapshot: Snapshot holding the file.
        path: One file of the run.
        own: Predicate on a comment's text, True for a declared directive.

    Returns:
        Line to comment text of the file's comments that are no declared
        directive.
    """
    return {line: comment for line, comment in snapshot.comments(path).items() if not own(comment)}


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
    own = declared_directives(data, snapshot)
    return [
        code_hit(rule, path, line, name, snapshot)
        for path in paths
        for name, line in named_waivers(snapshot, path, own)
        if name in refused
    ]


def named_waivers(snapshot, path: str, own) -> list:
    """
    Args:
        snapshot: Snapshot holding the file.
        path: One file of the run.
        own: Predicate on a comment's text, True for a declared directive.

    Returns:
        (name, line) per waiver the file holds: its `.nocheck` lines, or
        its inline nochecks, leaving out declared directives, plus, for the
        ignore file, its entries.
    """
    data = snapshot.data(path)
    if posixpath.basename(path) == NOCHECK_FILE:
        return [(match["rule"], number) for number, match in folder_lines(data)]
    entries = entry_lines(data) if path == IGNORE_FILE else []
    if NOCHECK_BYTES not in data:
        return entries
    return entries + [(nocheck_rule(comment), line) for line, comment in waiver_comments(snapshot, path, own).items()]


def refusal_note(hit) -> str:
    return f"{hit.rule.id}: {hit.path}:{hit.line} names {hit.message}, which takes no waiver"


def finding_notes(hits: list) -> list:
    """
    Args:
        hits: Findings the report lists.

    Returns:
        One note per fixture copy naming the copied static file and per
        refused waiver naming the rule it names, in report order; repository
        paths and rule ids only.
    """
    return [note for hit in sorted_hits(hits) if (note := finding_note(hit)) is not None]


def finding_note(hit) -> str | None:
    if hit.rule.enforcer == FIXTURE_COPY:
        return copy_note(hit)
    if hit.rule.enforcer == REFUSED_WAIVER:
        return refusal_note(hit)
    return None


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
    generated = unused_nochecks(data, snapshot, paths, nocheck + withheld) + refused_waivers(data, snapshot, paths)
    unused, waived = split_ignored(generated, *entries)
    return kept, unused, ignored + [entry for entry in waived if entry not in ignored], nocheck
