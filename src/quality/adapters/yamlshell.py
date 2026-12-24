import itertools
import re
from dataclasses import replace
from pathlib import PurePosixPath

import yaml

from quality.embedded.logic import KEYWORDS
from quality.embedded.shell import (
    PLACEHOLDER,
    PRINTERS,
    Scanner,
    first_code_word,
    runs_shell,
)
from quality.embedded.statements import statements
from quality.embedded.workflow import mapping_items, scalar
from quality.embedded.yamlscripts import walk_scripts
from quality.gate import code_hit
from quality.suppress import waived_row
from quality.uniqueyaml import composed

SHELL_TEXT_KEYS = frozenset({"shell", "raw", "cmd"})
ARGV_KEYS = frozenset({"argv", "command", "entrypoint"})
EXPRESSION = re.compile(r"\{\{.*?\}\}", re.DOTALL)
JINJA = re.compile(r"\{\{-?\s*([A-Za-z_]\w*)")
MASK = re.compile(r"__jinja(\d+)__")
QUOTES = "'\""
VARS = "vars"
WORKFLOW = "workflow"


def inline_shell_scripts(item, snapshot) -> list:
    """
    Args:
        item: Bound rule with its YAML files.
        snapshot: Snapshot holding the files.

    Returns:
        One finding per line of a YAML file, workflows aside, holding a
        shell text that runs two or more commands in sequence or a control
        keyword, which is its value; shell_texts() names what is read,
        waived_row() moves it.
    """
    rule = item.binding.rule
    hits = []
    for path in item.files:
        if WORKFLOW in snapshot.kinds_of(path):
            continue
        found = {}
        for row, text in shell_texts(snapshot.data(path)):
            reason = script_reason(text)
            if reason is not None and found.get(row) not in KEYWORDS:
                found[row] = reason
        taken = set(found)
        for row, why in found.items():
            hit = code_hit(rule, path, waived_row(snapshot, path, row, rule.id, taken), why, snapshot)
            hits.append(replace(hit, value=why if why in KEYWORDS else None))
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
        or an `argv` list, and each value an `sh -c {{ NAME }}` there hands
        to a shell, NAME read in the innermost mapping around the run text
        that defines it; line is that of the value.
    """
    roots = composed(data)
    nodes, seen = [], set()
    for root in roots:
        walk_scripts(root, (), seen, nodes, True)
    parents, tables = parent_links(roots), {}
    found = []
    for _, key, node in nodes:
        texts, start = node_scripts(key, node)
        found += [(node.start_mark.line + 1, text) for text in texts]
        found += referenced_scripts(start, [scalar_table(tables, scope) for scope in ancestors(node, parents)])
    return found


def node_scripts(key: str, node) -> tuple:
    """
    Args:
        key: The script key or `argv` the node sits under.
        node: Its scalar or sequence node.

    Returns:
        (shell texts in the node, the text it runs): for an argument vector
        (`argv`, `command`, `entrypoint`), the body its shell runs after
        `-c` and the shell bodies in that; for another list, the shell
        bodies in each item; for a scalar, the whole value under `shell:`,
        `raw:` or `cmd:` and the shell bodies in it. The run text joins a
        list's items by spaces.
    """
    if isinstance(node, yaml.SequenceNode):
        items = [scalar(item) for item in node.value]
        texts = [item for item in items if item is not None]
        runs = argv_body(items) if key in ARGV_KEYS else []
        searched = runs if key in ARGV_KEYS else texts
        return runs + [body for text in searched for body in shell_bodies(text)], " ".join(texts)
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
        Each body a named shell runs as text in it, nested ones included,
        every level read from the lines the Scanner split once; a heredoc
        fed to no interpreter is data, not read.
    """
    source = Scanner(text)
    found = []
    work = [(source, 0, len(source.lines))]
    while work:
        scanner, first, last = work.pop()
        for body in scanner.part(first, last):
            if body.name is not None and runs_shell(body.name):
                work.append((body.source, body.first, body.last))
                found.append(body.text)
    return found


def referenced_scripts(start: str, scopes: list) -> list:
    """
    Args:
        start: A text the file runs: a script key value or an `argv` list.
        scopes: Scalar values by key of each mapping around it, innermost
            first.

    Returns:
        (line, text) per value a shell runs as `sh -c {{ NAME }}` in start
        or in a value start reaches through `{{ NAME }}`.
    """
    found = []
    for name in script_names(start, scopes):
        found += [(value.start_mark.line + 1, value.value) for value in resolved(name, scopes)]
    return found


def script_names(start: str, scopes: list) -> set:
    """
    Args:
        start: A text the file runs.
        scopes: As for referenced_scripts().

    Returns:
        Names that open the `-c` body a shell runs in start or in a value it
        reaches through `{{ NAME }}`, each name followed once.
    """
    followed, scripts = set(), set()
    work = [start]
    while work:
        text = work.pop()
        scripts.update(invoked_names(text))
        for name in {hit.group(1) for hit in JINJA.finditer(text)} - followed:
            followed.add(name)
            work += [value.value for value in resolved(name, scopes)]
    return scripts


def invoked_names(text: str) -> set:
    """
    Args:
        text: Shell text with Jinja expressions.

    Returns:
        The variable each `{{ NAME ... }}` names that opens a body a shell
        runs; every expression is read as one word first, so a
        filter's `|` splits nothing and a printed `sh -c` runs nothing.
    """
    expressions = [JINJA.match(hit.group()) for hit in EXPRESSION.finditer(text)]
    counter = itertools.count()
    masked = EXPRESSION.sub(lambda hit: mask_word(text, hit.start(), next(counter)), text)
    names = set()
    for body in shell_bodies(masked):
        hit = MASK.match(body.lstrip().lstrip(QUOTES))
        if hit is not None and expressions[int(hit.group(1))] is not None:
            names.add(expressions[int(hit.group(1))].group(1))
    return names


def mask_word(text: str, start: int, index: int) -> str:
    word = f"__jinja{index}__"
    return word if text[start - 1 : start] in QUOTES else f'"{word}"'


def resolved(name: str, scopes: list) -> list:
    return next((scope[name] for scope in scopes if name in scope), [])


def ancestors(node, parents: dict) -> list:
    chain = []
    while id(node) in parents:
        node = parents[id(node)]
        chain.append(node)
    return chain


def parent_links(roots: list) -> dict:
    """
    Args:
        roots: Composed YAML documents.

    Returns:
        id of each node to the node it was first reached from; an alias
        keeps its first parent, so the links form a tree.
    """
    parents, stack, seen = {}, list(roots), set()
    while stack:
        node = stack.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        children = node.value if isinstance(node, yaml.SequenceNode) else [value for _, value in mapping_items(node)]
        for child in children:
            if id(child) not in seen:
                parents.setdefault(id(child), node)
            stack.append(child)
    return parents


def scalar_table(tables: dict, node) -> dict:
    """
    Args:
        tables: Tables already built, by node id.
        node: A mapping or sequence node.

    Returns:
        Scalar value nodes in scope at node by their key, built once per
        node.
    """
    if id(node) not in tables:
        values = {}
        for name, value in scope_pairs(node):
            if isinstance(value, yaml.ScalarNode):
                values.setdefault(name, []).append(value)
        tables[id(node)] = values
    return tables[id(node)]


def scope_pairs(scope) -> list:
    """
    Args:
        scope: A composed YAML node around a run text.

    Returns:
        (key, value node) of every mapping under scope, each node read
        once; the `vars:` of a mapping below scope are that task's or
        block's own and are left out, scope's own `vars:` and a `set_fact`
        anywhere stay in.
    """
    pairs = []
    stack = [scope]
    seen = set()
    while stack:
        node = stack.pop()
        if node is None or id(node) in seen:
            continue
        seen.add(id(node))
        if isinstance(node, yaml.SequenceNode):
            stack += node.value
        for name, value in mapping_items(node):
            if name == VARS and node is not scope:
                continue
            pairs.append((name, value))
            stack.append(value)
    return pairs
