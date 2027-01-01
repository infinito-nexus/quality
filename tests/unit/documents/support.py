from types import SimpleNamespace

from quality.adapters.base import Bound
from quality.adapters.builtin import run_builtin
from tests.unit.deep.support import binding, snapshot_of

REMOTE = "git@github.com:ada/engine.git"


def rule_settings(rule: str) -> dict:
    return binding(rule, "builtin").settings


def side_of(root, files: dict, before: tuple = ()):
    """
    Args:
        root: Folder the files are written to.
        files: The files of the repository `engine`, path to text.
        before: A side_of() per parent of the change.

    Returns:
        The Snapshot of one side of a change.
    """
    root.mkdir(parents=True, exist_ok=True)
    side = snapshot_of(root, files)
    side.tracked = set(files)
    side.repo = SimpleNamespace(remote_urls=lambda: [REMOTE])
    side.before = lambda: list(before)
    return side


def hits_of(rule: str, side) -> list:
    """
    Args:
        rule: Id of a rule that judges the README or the changelog.
        side: A side_of().

    Returns:
        The Hits of the rule.
    """
    item = Bound(binding(rule, "builtin"), side.paths(), {path: frozenset() for path in side.paths()})
    return run_builtin(item, side, {})


def judged(rule: str, side) -> list:
    """
    Args:
        rule: As in hits_of().
        side: A side_of().

    Returns:
        (path, line, value) per finding, the line None for the whole file.
    """
    return [(hit.path, hit.line, hit.value) for hit in hits_of(rule, side)]
