from quality.adapters.base import Bound
from quality.ruledata import RuleData, gitignore_spec

WHOLE_TREE = "whole_tree"


def selector(binding):
    """
    Args:
        binding: A rule bound to one tool.

    Returns:
        A test of path and kinds: the enforcer's `files` patterns when it names
        them, else the binding's kinds, `any` included.
    """
    patterns = binding.settings.get("files")
    if patterns is None:
        return lambda _path, path_kinds: binding.binds(path_kinds)
    spec = gitignore_spec(patterns)
    return lambda path, _path_kinds: spec.match_file(path)


def reads_by_name(binding, path: str) -> bool:
    """
    Args:
        binding: A rule bound to one tool.
        path: Path relative to the repository root.

    Returns:
        True only when the enforcer's `files` patterns match the path and
        the enforcer does not set `size_guard: false`.
    """
    settings = binding.settings
    guarded = settings.get("size_guard") is not False
    named = "files" in settings
    return guarded and named and selector(binding)(path, frozenset())


def bind_files(data: RuleData, bindings: list, kinds: dict, predicate) -> list:
    """
    Args:
        data: Rule data deciding which kinds of a file a binding sees.
        bindings: Rules bound to one tool.
        kinds: Path to every kind of the file.
        predicate: Selects the rules of this run.

    Returns:
        One Bound per binding with files: those its `files` patterns name, or
        those it binds by a kind the tool may see. One of bind_whole() is
        left out.
    """
    bound = []
    for binding in bindings:
        if predicate(binding.rule) and not binding.settings.get(WHOLE_TREE):
            selects = selector(binding)
            files = [
                path
                for path, path_kinds in kinds.items()
                if selects(path, data.visible_kinds(binding, path, path_kinds)) and not binding.rule.excludes(path)
            ]
            if files:
                bound.append(Bound(binding, files, {path: kinds[path] for path in files}))
    return bound


def whole_scope(snapshot, active: list) -> dict:
    """
    Args:
        snapshot: Snapshot a whole_snapshot tool reads.
        active: Its bindings the run selects.

    Returns:
        Path to kinds for the files those bindings can bind: none without an
        active binding, only the files their `files` patterns name when every
        one of them names patterns, else every file of the snapshot.
    """
    paths = snapshot.paths() if active else []
    if active and all(binding.settings.get("files") is not None for binding in active):
        tests = [selector(binding) for binding in active]
        paths = [path for path in paths if any(test(path, frozenset()) for test in tests)]
    snapshot.export(paths)
    return {path: snapshot.kinds_of(path) for path in paths}


def bind_whole(bindings: list, snapshot, predicate) -> list:
    """
    Args:
        bindings: Rules bound to one tool.
        snapshot: Snapshot of one side.
        predicate: As for bind_files().

    Returns:
        One Bound per binding whose enforcer sets `whole_tree` and whose
        `files` patterns name a file of the snapshot. Such a rule judges a
        file the change leaves out too, on both sides of a comparison, since
        its answer depends on others, such as the workflow that calls quality.
    """
    active = [binding for binding in bindings if binding.settings.get(WHOLE_TREE) and predicate(binding.rule)]
    kinds = whole_scope(snapshot, active)
    bound = [Bound(binding, named(binding, kinds), {path: kinds[path] for path in named(binding, kinds)}) for binding in active]
    return [item for item in bound if item.files]


def named(binding, paths) -> list:
    return [path for path in paths if selector(binding)(path, frozenset()) and not binding.rule.excludes(path)]
