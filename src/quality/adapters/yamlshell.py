import re
from pathlib import PurePosixPath

import yaml

from quality.embedded.shell import (
    PLACEHOLDER,
    PRINTERS,
    Scanner,
    first_code_word,
    runs_shell,
)
from quality.embedded.statements import statements
from quality.embedded.workflow import mapping_items, scalar
from quality.embedded.yamlscripts import script_nodes
from quality.gate import code_hit
from quality.suppress import waived_row

SHELL_TEXT_KEYS = frozenset({"shell", "raw", "cmd"})
REFERENCE = re.compile(r"""\b(?:sh|bash|dash|zsh)\s+(?:-[A-Za-z]+\s+)*-[A-Za-z]*c[A-Za-z]*\s+["']?\{\{-?\s*([A-Za-z_]\w*)""")
WORKFLOW = "workflow"


def inline_shell_scripts(item, snapshot) -> list:
    """
    Args:
        item: Bound rule with its YAML files.
        snapshot: Snapshot holding the files.

    Returns:
        One finding per line of a YAML file, workflows aside, holding a
        shell text that runs two or more commands in sequence or a control
        keyword; shell_texts() names what is read, waived_row() moves it.
    """
    rule = item.binding.rule
    hits = []
    for path in item.files:
        if WORKFLOW in snapshot.kinds_of(path):
            continue
        found = {}
        for row, text in shell_texts(snapshot.data(path)):
            reason = script_reason(text)
            if reason is not None:
                found.setdefault(row, reason)
        taken = set(found)
        hits += [code_hit(rule, path, waived_row(snapshot, path, row, rule.id, taken), why, snapshot) for row, why in found.items()]
    return hits


def script_reason(text: str) -> str | None:
    count, keyword = statements(text)
    if keyword is not None:
        return keyword
    return f"{count} statements" if count > 1 else None


def shell_texts(data: bytes) -> list:
    """
    Args:
        data: YAML file content.

    Returns:
        (line, text) per shell text: the value of a `shell:`, `raw:` or
        `cmd:` key, each body a shell runs with `-c` in a script key's value
        or an `argv` list, and each value of the file under a key that an
        `sh -c {{ NAME }}` of the file names; line is that of the value.
    """
    found = []
    for _, key, node in script_nodes(data):
        row = node.start_mark.line + 1
        if isinstance(node, yaml.SequenceNode):
            found += [(row, body) for body in argv_body([scalar(item) for item in node.value])]
            continue
        if key in SHELL_TEXT_KEYS:
            found.append((row, node.value))
        found += [(row, body) for body in shell_bodies(node.value)]
    return found + referenced_scripts(data)


def argv_body(argv: list) -> list:
    words = [PLACEHOLDER if word is None else word for word in argv]
    if not words or PurePosixPath(words[0]).name in PRINTERS:
        return []
    hit = first_code_word(argv, words)
    return [argv[hit[0]]] if hit is not None and runs_shell(words[hit[1]]) else []


def shell_bodies(text: str) -> list:
    source = Scanner(text)
    return [body.text for body in source.part(0, len(source.lines)) if body.name is not None and runs_shell(body.name)]


def referenced_scripts(data: bytes) -> list:
    """
    Args:
        data: YAML file content.

    Returns:
        (line, text) per scalar of the file under a key whose name a scalar
        of the same file hands to a shell as `sh -c {{ NAME }}`.
    """
    try:
        roots = list(yaml.compose_all(data, Loader=yaml.SafeLoader))
    except yaml.YAMLError:
        return []
    scalars = [(name, value) for name, value in mapping_pairs(roots) if isinstance(value, yaml.ScalarNode)]
    named = {hit.group(1) for _, value in scalars for hit in REFERENCE.finditer(value.value)}
    return [(value.start_mark.line + 1, value.value) for name, value in scalars if name in named]


def mapping_pairs(roots: list) -> list:
    """
    Args:
        roots: Composed YAML documents.

    Returns:
        (key, value node) of every mapping in them, each node read once.
    """
    pairs = []
    stack = list(roots)
    seen = set()
    while stack:
        node = stack.pop()
        if node is None or id(node) in seen:
            continue
        seen.add(id(node))
        if isinstance(node, yaml.SequenceNode):
            stack += node.value
        for name, value in mapping_items(node):
            pairs.append((name, value))
            stack.append(value)
    return pairs
