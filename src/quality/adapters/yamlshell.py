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
JINJA = re.compile(r"\{\{-?\s*([A-Za-z_]\w*)")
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
    found, starts = [], []
    for _, key, node in script_nodes(data, keyed=True):
        texts, start = node_scripts(key, node)
        found += [(node.start_mark.line + 1, text) for text in texts]
        starts.append(start)
    return found + referenced_scripts(data, starts)


def node_scripts(key: str, node) -> tuple:
    """
    Args:
        key: The script key or `argv` the node sits under.
        node: Its scalar or sequence node.

    Returns:
        (shell texts in the node, the text it runs): for a list, the body
        its shell runs after `-c` and the shell bodies in each item, and the
        items joined by spaces; for a scalar, the whole value under
        `shell:`, `raw:` or `cmd:`, and the shell bodies in it.
    """
    if isinstance(node, yaml.SequenceNode):
        items = [scalar(item) for item in node.value]
        texts = [item for item in items if item is not None]
        return argv_body(items) + [body for text in texts for body in shell_bodies(text)], " ".join(texts)
    own = [node.value] if key in SHELL_TEXT_KEYS else []
    return own + shell_bodies(node.value), node.value


def argv_body(argv: list) -> list:
    words = [PLACEHOLDER if word is None else word for word in argv]
    if not words or PurePosixPath(words[0]).name in PRINTERS:
        return []
    hit = first_code_word(argv, words)
    return [argv[hit[0]]] if hit is not None and runs_shell(words[hit[1]]) else []


def shell_bodies(text: str) -> list:
    """
    Args:
        text: Shell text.

    Returns:
        Each body a shell runs as text in it, nested ones included, every
        level read from the lines the Scanner split once.
    """
    source = Scanner(text)
    found = []
    work = [(source, 0, len(source.lines))]
    while work:
        scanner, first, last = work.pop()
        for body in scanner.part(first, last):
            if runs_shell(body.name):
                work.append((body.source, body.first, body.last))
                if body.name is not None:
                    found.append(body.text)
    return found


def referenced_scripts(data: bytes, starts: list) -> list:
    """
    Args:
        data: YAML file content.
        starts: Texts the file runs: script key values and `argv` lists.

    Returns:
        (line, text) per scalar of the file under a key that a run text, or
        a value it reaches through `{{ NAME }}`, hands to a shell as
        `sh -c {{ NAME }}`; each name is followed once.
    """
    try:
        roots = list(yaml.compose_all(data, Loader=yaml.SafeLoader))
    except yaml.YAMLError:
        return []
    values = {}
    for name, value in mapping_pairs(roots):
        if isinstance(value, yaml.ScalarNode):
            values.setdefault(name, []).append(value)
    found = []
    for name in script_names(starts, values):
        found += [(value.start_mark.line + 1, value.value) for value in values.get(name, [])]
    return found


def script_names(starts: list, values: dict) -> set:
    """
    Args:
        starts: Texts the file runs.
        values: Scalar nodes of the file by key.

    Returns:
        Names an `sh -c {{ NAME }}` hands to a shell in the starts or in a
        value they reach through `{{ NAME }}`, each name followed once.
    """
    followed, scripts = set(), set()
    work = list(starts)
    while work:
        text = work.pop()
        scripts.update(hit.group(1) for hit in REFERENCE.finditer(text))
        for name in {hit.group(1) for hit in JINJA.finditer(text)} - followed:
            followed.add(name)
            work += [value.value for value in values.get(name, [])]
    return scripts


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
