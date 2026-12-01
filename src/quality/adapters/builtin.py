import json
import re
from collections import Counter

import yaml

from quality import QualityError
from quality.adapters.textpresence import text_presence
from quality.embedded.program import javascript_bodies, python_bodies
from quality.embedded.recipes import dockerfile_bodies, make_recipes, run_bodies
from quality.embedded.shell import argv_findings, embedded_bodies
from quality.gate import code_hit, metric_hit
from quality.legal.checks import BUILTINS as LEGAL_BUILTINS
from quality.ruledata import YAML_LOADER, require
from quality.suppress import nocheck_rule, rule_matches
from quality.version.checks import BUILTINS as VERSION_BUILTINS

ROOT_FOLDER = "."
SEPARATOR = re.compile(r"[_-]")
CONTINUATION = "\\"
SCRIPT_KEYS = frozenset({"run", "shell", "command", "script", "raw", "win_shell", "cmd", "entrypoint"})
ARGV_KEY = "argv"
MODULE_PREFIX = re.compile(r"(?:ansible\.(?:builtin|legacy|windows)|community\.\w+)\.")
LITERAL_STYLE = "|"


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
        for labels, key, node in script_nodes(data)
        if key in SCRIPT_KEYS and isinstance(node, yaml.ScalarNode)
    ]


def script_nodes(data: bytes) -> list:
    """
    Args:
        data: YAML file content.

    Returns:
        (labels, key, node) per scalar or sequence under a script key or
        `argv`, an Ansible module prefix such as `ansible.builtin.` dropped
        from the key; labels name the mapping keys above it and each list
        item by its `name` or position. Each node is visited once.
    """
    try:
        roots = list(yaml.compose_all(data, Loader=yaml.SafeLoader))
    except yaml.YAMLError:
        return []
    found = []
    seen = set()
    for index, root in enumerate(roots):
        walk_scripts(root, (str(index),) if index else (), seen, found)
    return found


def walk_scripts(node, labels: tuple, seen: set, found: list) -> None:
    if not first_visit(seen, node):
        return
    if isinstance(node, yaml.SequenceNode):
        for index, item in enumerate(node.value):
            walk_scripts(item, (*labels, scalar(mapping_value(item, "name")) or str(index)), seen, found)
    for name, value in mapping_items(node):
        key = script_key(name)
        script = key is not None and isinstance(value, (yaml.ScalarNode, yaml.SequenceNode))
        if script and all(value is not entry[2] for entry in found):
            found.append(((*labels, name), key, value))
        walk_scripts(value, (*labels, name), seen, found)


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
        hits += [
            metric_hit(rule, path, waived_row(snapshot, path, row, rule.id, taken), value, name)
            for row, name, value in found
        ]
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
        return python_bodies(data)
    return javascript_bodies(text) if kinds & {"javascript", "typescript", "tsx"} else []


def yaml_bodies(data: bytes) -> list:
    found = []
    for _, key, node in script_nodes(data):
        if isinstance(node, yaml.SequenceNode):
            found += argv_findings([scalar(item) for item in node.value], node.start_mark.line + 1)
        elif key != ARGV_KEY:
            literal = node.style == LITERAL_STYLE
            found += embedded_bodies(node.value, node.start_mark.line + (2 if literal else 1), int(literal))
    return found


def waived_row(snapshot, path: str, row: int, rule_id: str, taken: set) -> int:
    """
    Args:
        snapshot: Snapshot holding the file.
        path: The file.
        row: Line of the interpreter call.
        rule_id: The rule reporting it.
        taken: Lines of every finding of the rule in the file.

    Returns:
        The line above the call where a nocheck naming the rule stands alone
        there, no finding of the rule sits on it and none waives the call's
        own line, since no comment can follow the opening quote of a body;
        else the call's line.
    """
    above = row - 1
    if above < 1 or above in taken or names_rule(snapshot.comment(path, row), rule_id):
        return row
    comment = snapshot.comment(path, above)
    alone = comment is not None and snapshot.lines(path)[above - 1].strip() == comment.strip()
    return above if alone and names_rule(comment, rule_id) else row


def names_rule(comment: str | None, rule_id: str) -> bool:
    name = None if comment is None else nocheck_rule(comment)
    return name is not None and rule_matches(rule_id, name)


def workflow_scripts(data: bytes) -> list:
    """
    Args:
        data: Workflow file content.

    Returns:
        (entity, line, script) per `run:` step. Each node is visited once.
    """
    try:
        root = yaml.compose(data, Loader=yaml.SafeLoader)
    except yaml.YAMLError:
        return []
    found = []
    seen = set()
    for job, node in mapping_items(mapping_value(root, "jobs")):
        steps = mapping_value(node, "steps") if first_visit(seen, node) else None
        if steps is not None and first_visit(seen, steps):
            found += job_scripts(job, steps, seen)
    return found


def job_scripts(job: str, steps, seen: set) -> list:
    found = []
    for index, step in enumerate(sequence_items(steps)):
        run = mapping_value(step, "run") if first_visit(seen, step) else None
        if isinstance(run, yaml.ScalarNode):
            label = scalar(mapping_value(step, "id")) or scalar(mapping_value(step, "name"))
            found.append((f"{job}/{label or index}", run.start_mark.line + 1, run.value))
    return found


def first_visit(seen: set, node) -> bool:
    if id(node) in seen:
        return False
    seen.add(id(node))
    return True


def mapping_value(node, key: str):
    for name, value in mapping_items(node):
        if name == key:
            return value
    return None


def mapping_items(node) -> list:
    if not isinstance(node, yaml.MappingNode):
        return []
    return [(name.value, value) for name, value in node.value if isinstance(name, yaml.ScalarNode)]


def sequence_items(node) -> list:
    return node.value if isinstance(node, yaml.SequenceNode) else []


def scalar(node) -> str | None:
    return node.value if isinstance(node, yaml.ScalarNode) else None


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
    limit = rule.metric["limit"]
    return [
        metric_hit(rule, folder, None, len(children[folder]), "")
        for folder in folders
        if len(children.get(folder, ())) > limit
    ]


def prefix_groups(rule, children: dict, folders: list) -> list:
    exempt = require(rule.metric, "exempt", f"metric of {rule.id}")
    hits = []
    for folder in folders:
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
        aliases but constructs nothing.
    """
    try:
        for _ in yaml.compose_all(data, Loader=YAML_LOADER):
            pass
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
    "file-lines": file_lines,
    "inline-script": inline_scripts,
    "embedded-code": embedded_code,
    "uncounted-line-break": uncounted_line_breaks,
    "json-syntax": syntax(json_error),
    "yaml-syntax": syntax(yaml_error),
    "utf-8": syntax(utf8_error),
    "text-presence": text_presence,
}


def run_builtin(item, snapshot, resources: dict) -> list:
    """
    Args:
        item: Bound rule with its files.
        snapshot: Snapshot holding the files.
        resources: The run's values, which only the legal builtins read.

    Returns:
        The findings of the builtin the enforcer names.

    Raises:
        QualityError: No builtin has that name.
    """
    name = item.binding.settings["builtin"]
    if name in LEGAL_BUILTINS:
        return LEGAL_BUILTINS[name](item, snapshot, resources)
    if name not in BUILTINS:
        raise QualityError(f"rule {item.binding.rule.id}: unknown builtin {name!r}")
    return BUILTINS[name](item, snapshot)
