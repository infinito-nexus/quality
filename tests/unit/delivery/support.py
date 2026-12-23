from quality.adapters.builtin import run_builtin
from tests.unit.deep.support import bound_of, snapshot_of


def rows(root, rule: str, files: dict, checked: list) -> list:
    """
    Args:
        root: Folder the snapshot is written to.
        rule: Id of a rule with a builtin.
        files: The files of the repository, path to text.
        checked: The files the rule judges, as YAML.

    Returns:
        (path, line) per finding, sorted.
    """
    item = bound_of(rule, "builtin", dict.fromkeys(checked, "yaml"))
    return sorted((hit.path, hit.line) for hit in run_builtin(item, snapshot_of(root, files), {}))
