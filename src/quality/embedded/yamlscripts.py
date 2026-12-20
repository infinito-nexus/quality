import re

import yaml

from quality.embedded.workflow import first_visit, mapping_items, mapping_value, scalar

SCRIPT_KEYS = frozenset({"run", "shell", "command", "script", "raw", "win_shell", "cmd", "entrypoint"})
ARGV_KEY = "argv"
RECORDED = "recorded"
MODULE_PREFIX = re.compile(r"(?:ansible\.(?:builtin|legacy|windows)|community\.\w+)\.")


def script_nodes(data: bytes, keyed: bool) -> list:
    """
    Args:
        data: YAML file content.
        keyed: Record a node once per script key it sits under, so an
            alias under `command:` and `shell:` is read in both roles;
            else once.

    Returns:
        (labels, key, node) per scalar or sequence under a script key or
        `argv`, an Ansible module prefix such as `ansible.builtin.` dropped
        from the key; labels name the mapping keys above it and each list
        item by its `name` or position. Each mapping is walked once.
    """
    try:
        roots = list(yaml.compose_all(data, Loader=yaml.SafeLoader))
    except yaml.YAMLError:
        return []
    found = []
    seen = set()
    for index, root in enumerate(roots):
        walk_scripts(root, (str(index),) if index else (), seen, found, keyed)
    return found


def walk_scripts(node, labels: tuple, seen: set, found: list, keyed: bool) -> None:
    if not first_visit(seen, node):
        return
    if isinstance(node, yaml.SequenceNode):
        for index, item in enumerate(node.value):
            if item not in seen:
                walk_scripts(item, (*labels, scalar(mapping_value(item, "name")) or str(index)), seen, found, keyed)
    for name, value in mapping_items(node):
        key = script_key(name)
        script = key is not None and isinstance(value, (yaml.ScalarNode, yaml.SequenceNode))
        if script and first_visit(seen, recorded(key, value, keyed)):
            found.append(((*labels, name), key, value))
        walk_scripts(value, (*labels, name), seen, found, keyed)


def recorded(key: str, value, keyed: bool) -> tuple:
    return (RECORDED, key, value) if keyed else (RECORDED, value)


def script_key(name: str) -> str | None:
    """
    Args:
        name: A mapping key.

    Returns:
        The script key or `argv` it names, an Ansible module prefix dropped,
        or None.
    """
    prefix = MODULE_PREFIX.match(name)
    key = name[prefix.end() :] if prefix else name
    return key if key in SCRIPT_KEYS or key == ARGV_KEY else None
