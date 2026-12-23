import ast
import posixpath
import re
from collections import Counter

from quality.embedded.program import literal
from quality.embedded.shell import SHELL_FLAG, is_option
from quality.embedded.workflow import scalar
from quality.generic.python import last_name, parsed
from quality.generic.source.commands import TOP, called_values, commands_of
from quality.generic.source.tasks import task_commands, tasks
from quality.generic.source.unused import FUNCTIONS
from quality.kinds import mask_jinja

OPTION = "pipefail"
ASH_IMAGE = re.compile(r"alpine|busybox")
SET = "set"
SHELLS = frozenset({"sh", "dash"})
QUOTES = "\"'"
MARK = "\x00"
TEXT_METHODS = frozenset({"format", "lstrip", "rstrip", "strip"})
TEXT_CALLS = frozenset({"cleandoc", "dedent", "join"})
SCOPES = (*FUNCTIONS, ast.ClassDef, ast.Lambda)


def shell_body(words: list) -> tuple | None:
    """
    Args:
        words: The words of a command, None for one no text spells.

    Returns:
        (place of the shell, place of the text it runs) of the first `sh -c`
        in it, also behind a program such as `docker exec`; the place of
        `pipefail` itself where an option of the shell sets it.
    """
    for place, word in enumerate(words):
        if posixpath.basename(word or "") in SHELLS:
            run = text_place(words, place + 1)
            if run is not None:
                return place, run
    return None


def text_place(words: list, place: int) -> int | None:
    """
    Args:
        words: As for shell_body().
        place: Place after a shell.

    Returns:
        Place of the text its `-c` runs, or of `pipefail` where an option
        before that names it; None where it runs no text.
    """
    while place < len(words) and (words[place] == OPTION or is_option(words[place] or "")):
        if words[place] == OPTION:
            return place
        place += 1
        if SHELL_FLAG.fullmatch(words[place - 1]):
            return place if place < len(words) else None
    return None


def starts(text: str) -> tuple:
    """
    Args:
        text: Shell text, a MARK pair around the number of each part whose
            text is not known.

    Returns:
        Whether a `set` of its own turns pipefail on, and the numbers of the
        parts a command starts with. A `set` alone in a subshell only asks
        whether the shell knows the option, so what follows is guarded.
    """
    setting, parts = [], []
    commands = commands_of(text) if OPTION in text or MARK in text else []
    sizes = Counter(command.scope for command in commands)
    for command in commands:
        values = called_values(command.words)
        pieces = "".join(values[:1]).split(MARK)
        parts += pieces[1::2]
        if "".join(pieces[::2]) == SET and OPTION in values[1:]:
            setting.append(command.scope != TOP and sizes[command.scope] == 1)
    return bool(setting) and not any(setting), parts


def unquoted(text: str) -> str:
    return text[1:-1] if text[:1] in QUOTES and text[-1:] == text[:1] else text


def task_rows(data: bytes) -> list:
    """
    Args:
        data: Content of a YAML file.

    Returns:
        The line of each key that hands a text setting pipefail to `sh`: as
        the argument of `sh -c`, or through `executable: /bin/sh`. The `sh`
        of an alpine or busybox image knows the option.
    """
    rows = []
    for task in tasks(data) if OPTION.encode() in data else []:
        if ASH_IMAGE.search(task.image or ""):
            continue
        shell = posixpath.basename(scalar(task.executable) or "")
        if any(map(hands_pipefail, task_commands(task))) or (shell in SHELLS and starts(mask_jinja(task.script or ""))[0]):
            rows.append(task.line)
    return rows


def hands_pipefail(words: list) -> bool:
    """
    Args:
        words: The Word list of one command.

    Returns:
        Whether its `sh -c` runs a text that sets pipefail.
    """
    values = [word.value for word in words]
    found = shell_body(values)
    return found is not None and (values[found[1]] == OPTION or starts(mask_jinja(unquoted(values[found[1]])))[0])


class Texts:
    """
    Args:
        tree: A module.

    Attributes:
        lists: (scope, node) per list or tuple.
        around: Per scope the scope around it, the module's being None.
        values: (scope, name) to the expressions assigned to it.
    """

    def __init__(self, tree: ast.Module):
        self.lists, self.around, self.values = [], {}, {}
        pending = [(tree, None)]
        while pending:
            node, scope = pending.pop()
            if isinstance(node, (ast.List, ast.Tuple)):
                self.lists.append((scope, node))
            elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)) and node.value is not None:
                for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    if isinstance(target, ast.Name):
                        self.values.setdefault((scope, target.id), []).append(node.value)
            if isinstance(node, SCOPES):
                self.around[node] = scope
                scope = node
            pending += [(child, scope) for child in ast.iter_child_nodes(node)]
        self.setting = self.settle()

    def owner(self, scope, name: str) -> tuple:
        while scope is not None and (scope, name) not in self.values:
            scope = self.around[scope]
        return scope, name

    def judge(self, node: ast.expr, scope) -> tuple:
        """
        Args:
            node: An expression.
            scope: The scope it stands in.

        Returns:
            Whether its text sets pipefail, and the (scope, name) of each
            variable a command in it starts with.
        """
        text, names = spelled(node)
        sets, parts = starts(text)
        return sets, [self.owner(scope, names[int(part)]) for part in parts if part.isdecimal() and int(part) < len(names)]

    def settle(self) -> set:
        """
        Returns:
            The (scope, name) of each variable whose text sets pipefail,
            also by starting with another such variable.
        """
        users, pending = {}, []
        for key, nodes in self.values.items():
            for node in nodes:
                sets, needs = self.judge(node, key[0])
                pending += [key] if sets else []
                for need in needs:
                    users.setdefault(need, []).append(key)
        found = set()
        while pending:
            key = pending.pop()
            if key not in found:
                found.add(key)
                pending += users.get(key, [])
        return found


def spelled(node: ast.expr) -> tuple:
    """
    Args:
        node: An expression.

    Returns:
        The text it builds, a MARK pair around the number of each variable
        and a blank for any other part, and the names of the variables.
    """
    parts, names, pending = [], [], [node]
    while pending:
        node = pending.pop()
        if isinstance(node, ast.Name):
            parts.append(f"{MARK}{len(names)}{MARK}")
            names.append(node.id)
        elif isinstance(node, str) or literal(node) is not None:
            parts.append(node if isinstance(node, str) else node.value)
        else:
            pending += reversed(inner_parts(node))
    return "".join(parts), names


def inner_parts(node: ast.expr) -> list:
    """
    Args:
        node: An expression that is no text and no name.

    Returns:
        The expressions and texts whose texts follow each other in its own.
    """
    if isinstance(node, ast.JoinedStr):
        return node.values
    if isinstance(node, ast.FormattedValue):
        return [node.value]
    if isinstance(node, ast.BinOp):
        return [node.left, node.right] if isinstance(node.op, ast.Add) else [node.left]
    if isinstance(node, (ast.List, ast.Tuple)):
        return [part for item in node.elts for part in (item, "\n")]
    return call_parts(node) if isinstance(node, ast.Call) else [" "]


def call_parts(node: ast.Call) -> list:
    """
    Args:
        node: A call.

    Returns:
        What inner_parts() gives for it: the text a method such as `strip`
        belongs to, the argument of `join` or `dedent`, else a blank.
    """
    if isinstance(node.func, ast.Attribute) and node.func.attr in TEXT_METHODS:
        return [node.func.value]
    return node.args[:1] if last_name(node.func) in TEXT_CALLS else [" "]


def python_rows(text: str) -> list:
    """
    Args:
        text: Python source.

    Returns:
        The line of `sh` in each argument list such as `["sh", "-c", TEXT]`
        whose text sets pipefail.
    """
    tree = parsed(text) if OPTION in text else None
    if tree is None:
        return []
    texts, rows = Texts(tree), []
    for scope, node in texts.lists:
        words = [literal(item) for item in node.elts]
        found = shell_body(words)
        if found is None:
            continue
        sets, names = texts.judge(node.elts[found[1]], scope)
        if words[found[1]] == OPTION or sets or not texts.setting.isdisjoint(names):
            rows.append(node.elts[found[0]].lineno)
    return sorted(rows)
