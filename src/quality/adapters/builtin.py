import json
import re
from collections import Counter
from dataclasses import replace
from fnmatch import fnmatchcase

import yaml

from quality import QualityError
from quality.adapters.presenceline import presence_assertion
from quality.adapters.textpresence import text_presence
from quality.adapters.uxrules import UX_BUILTINS
from quality.adapters.valuepinning import value_pinning
from quality.adapters.yamlkeys import duplicate_keys
from quality.adapters.yamlshell import inline_shell_scripts
from quality.embedded.inline import inline_handlers, inline_styles, markup_scripts
from quality.embedded.logic import logic_lines
from quality.embedded.program import javascript_bodies, python_bodies
from quality.embedded.recipes import dockerfile_bodies, make_recipes, run_bodies
from quality.embedded.shell import argv_findings, embedded_bodies
from quality.embedded.workflow import (
    LITERAL_STYLE,
    scalar,
    shell_runs,
    workflow_scripts,
)
from quality.embedded.written.javascript import javascript_written
from quality.embedded.written.python import python_written
from quality.embedded.yamlscripts import ARGV_KEY, SCRIPT_KEYS, script_nodes
from quality.export.drift import BUILTINS as EXPORT_BUILTINS
from quality.gate import code_hit, metric_hit
from quality.generic.checks import BUILTINS as GENERIC_BUILTINS
from quality.generic.python import parsed
from quality.ids.checks import BUILTINS as IDS_BUILTINS
from quality.legal.checks import BUILTINS as LEGAL_BUILTINS
from quality.limit.board import BOARD, Shown
from quality.port.checks import BUILTINS as PORT_BUILTINS
from quality.ruledata import require
from quality.suppress import waived_row
from quality.uniqueyaml import YAML_LOADER, roots_of
from quality.version.checks import BUILTINS as VERSION_BUILTINS

ROOT_FOLDER = "."
SEPARATOR = re.compile(r"[_-]")
CONTINUATION = "\\"
WRITE_CALL = b"write"


def file_lines(item, snapshot) -> list:
    """
    Args:
        item: Bound rule with its files.
        snapshot: Snapshot holding the files.

    Returns:
        One metric finding per file over the limit.
    """
    rule = item.binding.rule
    hits = []
    for path in item.files:
        value = snapshot.line_count(path)
        if value > rule.metric["limit"]:
            hits.append(metric_hit(rule, path, None, value, ""))
    return hits


def inline_scripts(item, snapshot) -> list:
    """
    Args:
        item: Bound rule with its workflow, YAML and Dockerfile files.
        snapshot: Snapshot holding the files.

    Returns:
        One metric finding per script block over the limit of logical lines:
        a workflow `run:` block keyed by job and step id, name or position,
        a YAML scalar under a script key such as Ansible's `shell:` or
        compose's `command:` keyed by its path, a Dockerfile RUN body keyed
        by its position.
    """
    rule = item.binding.rule
    hits = []
    for path in item.files:
        for entity, row, script in script_blocks(snapshot.data(path), snapshot.kinds_of(path)):
            value = logical_lines(script)
            if value > rule.metric["limit"]:
                hits.append(metric_hit(rule, path, row, value, entity))
    return hits


def shell_logic_steps(item, snapshot) -> list:
    """
    Args:
        item: Bound rule with its workflow files.
        snapshot: Snapshot holding the files.

    Returns:
        One finding per `run:` block holding shell logic; waived_row() moves it.
    """
    rule = item.binding.rule
    hits = []
    for path in item.files:
        found = logic_lines(shell_runs(snapshot.data(path)))
        taken = {line for line, _ in found}
        hits += [
            code_hit(rule, path, waived_row(snapshot, path, line, rule.id, taken), token, snapshot)
            for line, token in found
        ]
    return hits


def script_blocks(data: bytes, kinds: frozenset) -> list:
    if "workflow" in kinds:
        return workflow_scripts(data)
    if "yaml" in kinds:
        return yaml_scripts(data)
    if "dockerfile" in kinds:
        runs = run_bodies(data.decode("utf-8", "replace"))
        return [(f"RUN {number}", row, script) for number, (row, script) in enumerate(runs, start=1)]
    return []


def yaml_scripts(data: bytes) -> list:
    return [
        ("/".join(labels), node.start_mark.line + 1, node.value)
        for labels, key, node in script_nodes(data, keyed=False)
        if key in SCRIPT_KEYS and isinstance(node, yaml.ScalarNode)
    ]


def embedded_code(item, snapshot) -> list:
    """
    Args:
        item: Bound rule with its files.
        snapshot: Snapshot holding the files.

    Returns:
        One metric finding per body handed to an interpreter as text with
        more lines than the limit, nested bodies one each, named by the
        interpreter; see waived_row() for its line.
    """
    rule = item.binding.rule
    hits = []
    for path in item.files:
        found = [entry for entry in file_bodies(snapshot, path) if entry[2] > rule.metric["limit"]]
        taken = {row for row, _, _ in found}
        rows = {row: waived_row(snapshot, path, row, rule.id, taken) for row in taken}
        hits += [metric_hit(rule, path, rows[row], value, name) for row, name, value in found]
    return hits


def file_bodies(snapshot, path: str) -> list:
    kinds = snapshot.kinds_of(path)
    data = snapshot.data(path)
    text = data.decode("utf-8", "replace")
    if kinds & {"workflow", "yaml"}:
        return yaml_bodies(data)
    if "dockerfile" in kinds:
        return dockerfile_bodies(text)
    if "shell" in kinds:
        return embedded_bodies(text, 1, 1)
    if "make" in kinds:
        return embedded_bodies(make_recipes(text), 1, 1)
    if "python" in kinds:
        return python_file_bodies(data)
    if kinds & {"javascript", "typescript", "tsx"}:
        return javascript_bodies(text) + javascript_written(text)
    return []


def python_file_bodies(data: bytes) -> list:
    tree = parsed(data)
    if tree is None:
        return []
    return python_bodies(tree) + (python_written(tree) if WRITE_CALL in data else [])


def yaml_bodies(data: bytes) -> list:
    found = []
    for _, key, node in script_nodes(data, keyed=False):
        if isinstance(node, yaml.SequenceNode):
            found += argv_findings([scalar(item) for item in node.value], node.start_mark.line + 1)
        elif key != ARGV_KEY:
            literal = node.style == LITERAL_STYLE
            found += embedded_bodies(node.value, node.start_mark.line + (2 if literal else 1), int(literal))
    return found


def logical_lines(script: str) -> int:
    """
    Args:
        script: Shell text of one `run:` block.

    Returns:
        Lines that are neither blank nor a comment, with backslash continuations
        counted once.
    """
    count = 0
    continued = False
    for line in script.splitlines():
        text = line.strip()
        if continued:
            continued = text.endswith(CONTINUATION)
        elif text and not text.startswith("#"):
            count += 1
            continued = text.endswith(CONTINUATION)
    return count


def tree_children(snapshot) -> dict:
    """
    Args:
        snapshot: Snapshot of a whole tree or index.

    Returns:
        Folder path, `.` for the root, to a map of each direct item name to
        whether it is a file. Unread, symlinked and gitlinked entries count.
    """
    children = {}
    for path in [*snapshot.files, *snapshot.unchecked, *snapshot.irregular]:
        parts = path.split("/")
        for depth, name in enumerate(parts):
            folder = "/".join(parts[:depth]) or ROOT_FOLDER
            children.setdefault(folder, {})[name] = depth == len(parts) - 1
    return children


def changed_folders(paths: list) -> list:
    """
    Args:
        paths: Changed paths, old and new names alike.

    Returns:
        Every folder whose direct items a change can alter: each ancestor of
        each path, the root included.
    """
    folders = {ROOT_FOLDER}
    for path in paths:
        parts = path.split("/")[:-1]
        folders.update("/".join(parts[:depth]) for depth in range(1, len(parts) + 1))
    return sorted(folders)


def folder_items(rule, children: dict, folders: list) -> list:
    """
    Args:
        rule: The rule, its metric the `limit`, the name patterns `exempt` in
            every folder and the folders `archives`, which another rule fills
            with one file per release.
        children: Folder to its entries, each with whether it is a file.
        folders: The folders to judge.

    Returns:
        One hit per folder with more items than the limit.
    """
    limit = rule.metric["limit"]
    exempt, archives = (require(rule.metric, key, f"metric of {rule.id}") for key in ("exempt", "archives"))
    sizes = {folder: counted_items(children.get(folder, {}), exempt) for folder in folders if folder not in archives}
    return [metric_hit(rule, folder, None, size, "") for folder, size in sizes.items() if size > limit]


def counted_items(items: dict, exempt: list) -> int:
    """
    Args:
        items: The direct items of a folder, name to whether it is a file.
        exempt: Name patterns of the files a tool requires by name.

    Returns:
        How many of them count: neither a dotfile nor named by a pattern.
    """
    return sum(1 for name in items if not name.startswith(".") and not any(fnmatchcase(name, pattern) for pattern in exempt))


def prefix_groups(rule, children: dict, folders: list) -> list:
    """
    Args:
        rule: The rule, its metric the `limit`, the prefixes `exempt` in every
            folder and those `placed` by folder, which another rule asks for
            there.
        children: Folder to its entries, each with whether it is a file.
        folders: The folders to judge.

    Returns:
        One hit per folder and prefix that more files share than the limit.
    """
    general, placed = (require(rule.metric, key, f"metric of {rule.id}") for key in ("exempt", "placed"))
    hits = []
    for folder in folders:
        exempt = [*general, *(placed[folder] if folder in placed else [])]
        groups = Counter(
            prefix
            for name, is_file in children.get(folder, {}).items()
            if is_file and (prefix := name_prefix(name, exempt)) is not None
        )
        hits += [
            metric_hit(rule, folder, None, size, prefix)
            for prefix, size in sorted(groups.items())
            if size > rule.metric["limit"]
        ]
    return hits


def name_prefix(name: str, exempt: list) -> str | None:
    """
    Args:
        name: File name.
        exempt: Prefixes that never form a group, such as test.

    Returns:
        The text before the first `_` or `-`, or None when that text is empty,
        as for dunder names, numeric or exempt, or the name has no separator.
    """
    pieces = SEPARATOR.split(name, maxsplit=1)
    prefix = pieces[0]
    if len(pieces) < 2 or not prefix or prefix.isdigit() or prefix in exempt:
        return None
    return prefix


def json_error(data: bytes) -> tuple:
    """
    Args:
        data: File content.

    Returns:
        (broken, line) from the standard library's JSON parser; the line is
        None where the bytes are no valid Unicode.
    """
    try:
        json.loads(data)
    except UnicodeDecodeError:
        return True, None
    except json.JSONDecodeError as error:
        return True, error.lineno
    except RecursionError:
        raise QualityError("a JSON file nests too deep to parse") from None
    return False, None


def yaml_error(data: bytes) -> tuple:
    """
    Args:
        data: File content.

    Returns:
        (broken, line) from composing every document, which covers syntax and
        aliases but constructs nothing. A file roots_of() refuses for its
        depth or a value is broken too, since no other check reads it.
    """
    try:
        roots_of(data, YAML_LOADER)
    except yaml.MarkedYAMLError as error:
        return True, None if error.problem_mark is None else error.problem_mark.line + 1
    except yaml.YAMLError:
        return True, None
    return False, None


def utf8_error(data: bytes) -> tuple:
    """
    Args:
        data: File content.

    Returns:
        (broken, None) where the bytes are no UTF-8.
    """
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return True, None
    return False, None


def uncounted_line_breaks(item, snapshot) -> list:
    """
    Args:
        item: Bound rule with its files. Its settings list under `breaks`
            the pattern of each line break, with the `kinds` whose language
            ends a line there, or every bound kind where it names none.
        snapshot: Snapshot holding the files.

    Returns:
        One finding per file whose text holds such a break, on the
        LF-counted line of the first one.
    """
    breaks = require(item.binding.settings, "breaks", f"enforcer of {item.binding.rule.id}")
    hits = []
    for path in item.files:
        data = snapshot.text(path)
        text = "" if data is None else data.decode("utf-8", "replace")
        found = break_pattern(breaks, snapshot.kinds_of(path)).search(text)
        if found is not None:
            row = text.count("\n", 0, found.start()) + 1
            hits.append(code_hit(item.binding.rule, path, row, "", snapshot))
    return hits


def break_pattern(breaks: list, kinds: frozenset) -> re.Pattern:
    return re.compile("|".join(entry["pattern"] for entry in breaks if "kinds" not in entry or kinds & set(entry["kinds"])))


def syntax(parser):
    def check(item, snapshot) -> list:
        hits = []
        for path in item.files:
            broken, line = parser(snapshot.data(path))
            if broken:
                hits.append(code_hit(item.binding.rule, path, line, parser.__name__, snapshot))
        return hits

    return check


BUILTINS = {
    **VERSION_BUILTINS,
    **PORT_BUILTINS,
    **IDS_BUILTINS,
    **UX_BUILTINS,
    **GENERIC_BUILTINS,
    "file-lines": file_lines,
    "inline-script": inline_scripts,
    "shell-logic": shell_logic_steps,
    "inline-shell-script": inline_shell_scripts,
    "embedded-code": embedded_code,
    "markup-script": markup_scripts,
    "inline-style": inline_styles,
    "inline-handler": inline_handlers,
    "uncounted-line-break": uncounted_line_breaks,
    "json-syntax": syntax(json_error),
    "yaml-syntax": syntax(yaml_error),
    "utf-8": syntax(utf8_error),
    "text-presence": text_presence,
    "presence-assertion": presence_assertion,
    "value-pinning": value_pinning,
    "duplicate-key": duplicate_keys,
}
RESOURCE_BUILTINS = {**LEGAL_BUILTINS, **EXPORT_BUILTINS}


def run_builtin(item, snapshot, resources: dict) -> list:
    """
    Args:
        item: Bound rule with its files.
        snapshot: Snapshot holding the files.
        resources: The run's values, which only the legal and export
            builtins read.

    Returns:
        The findings of the builtin the enforcer names.

    Raises:
        QualityError: No builtin has that name.
    """
    name = item.binding.settings["builtin"]
    rule_id = item.binding.rule.id
    if name not in RESOURCE_BUILTINS and name not in BUILTINS:
        raise QualityError(f"rule {rule_id}: unknown builtin {name!r}")
    item = replace(item, files=Shown(item.files, rule_id))
    with BOARD.rule(rule_id):
        return RESOURCE_BUILTINS[name](item, snapshot, resources) if name in RESOURCE_BUILTINS else BUILTINS[name](item, snapshot)
