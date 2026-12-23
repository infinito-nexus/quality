import os
import re
import string

from quality.gate import code_hit
from quality.kinds import interpreter_name
from quality.ruledata import require

SHEBANG = "#!"
ENV = "env"
PYTHON = "python"
PYTHON_LINE = re.compile(r"#!/usr/bin/env (?:python3|-S ?python3(?: .*)?)")
MODULE_LINE = "#!/usr/bin/python"
MODULE_FRAMEWORK = "ansible"
EXECUTABLE = "100755"
COVERS = re.compile(rb"[ \t]*(?:#|//|--|;|/?\*|\{#|<!--)[ \t]*covers:[ \t]*\S")
NAME_BEFORE = re.compile(rb"[\w-]")
NAME_BEHIND = re.compile(rb"[\w/-]|\.\w")
PATH_CHARACTERS = (string.ascii_letters + string.digits + "._-/").encode()
FOLDERS_WIDTH = 256
WORKFLOW = "workflow"
PATH_FILTER = re.compile(rb"[ \t]*(?:-[ \t]+['\"]?[^\s'\"]+['\"]?|paths(?:-ignore)?:[ \t]*\[.*)[ \t]*(?:#.*)?\r?|.*\bhashFiles\(.*")
COMMIT = re.compile(rb"[0-9a-f]{40}/")
COMMIT_WIDTH = 41
OWNERS = "CODEOWNERS"


def interpreter(line: str) -> str:
    """
    Args:
        line: First line of a file.

    Returns:
        Base name of the interpreter it names without its version, behind
        `env` the first word that is neither option nor assignment; empty
        for a line without `#!`.
    """
    words = line[len(SHEBANG) :].split() if line.startswith(SHEBANG) else []
    names = [interpreter_name(word) for word in words]
    if names[:1] == [ENV]:
        names = [name for word, name in zip(words[1:], names[1:]) if name and "=" not in word and not name.startswith("-")]
    return names[0] if names else ""


def python_shebang(item, snapshot) -> list:
    """
    Args:
        item: Bound rule whose enforcer sets `module_folders`, the folders
            Ansible loads modules from.
        snapshot: Snapshot holding the files.

    Returns:
        A finding on line 1 of each file that names a Python interpreter in
        another way than `#!/usr/bin/env python3`, which finds the one the
        PATH names; an Ansible module needs `#!/usr/bin/python`, the only
        spelling Ansible replaces by the interpreter of the host.
    """
    folders = tuple(f"/{folder}/" for folder in require(item.binding.settings, "module_folders", f"enforcer of {item.binding.rule.id}"))
    hits = []
    for path in item.files:
        text = snapshot.data(path).decode("utf-8", "replace")
        line = text.partition("\n")[0].rstrip()
        if interpreter(line) != PYTHON:
            continue
        module = any(folder in f"/{path}" for folder in folders) and MODULE_FRAMEWORK in text
        if line != MODULE_LINE if module else PYTHON_LINE.fullmatch(line) is None:
            hits.append(code_hit(item.binding.rule, path, 1, "", snapshot))
    return hits


def not_executable(item, snapshot) -> list:
    """
    Args:
        item: Bound rule whose enforcer sets `folders`, the root folders
            that hold programs.
        snapshot: Snapshot holding the files.

    Returns:
        One finding per script below them that names its interpreter in line
        1 and lacks the execute bit in git; a file without `#!` is a library
        that other scripts source.
    """
    folders = tuple(f"{folder}/" for folder in require(item.binding.settings, "folders", f"enforcer of {item.binding.rule.id}"))
    return [
        code_hit(item.binding.rule, path, None, "", snapshot)
        for path in item.files
        if path.startswith(folders) and snapshot.files[path].mode != EXECUTABLE and snapshot.data(path).startswith(SHEBANG.encode())
    ]


def own_path_lines(data: bytes, path: str, others) -> list:
    """
    Args:
        data: Content of a file.
        path: Its path.
        others: Paths of the tree.

    Returns:
        The lines that spell the path, also behind a folder or URL that
        leads to it, but not as part of the path of another file. A
        passledger `covers:` line names what a test reads, and may.
    """
    own, rows, place = os.fsencode(path), [], 0
    line, first = 1, 0
    while (found := data.find(own, place)) >= 0:
        place = found + len(own)
        if other_file(data, found, place, path, others):
            continue
        line += data.count(b"\n", first, found)
        first = data.rfind(b"\n", first, found) + 1 or first
        if not COVERS.match(data, first):
            rows.append(line)
        end = data.find(b"\n", place)
        place = len(data) if end < 0 else end
    return rows


def other_file(data: bytes, start: int, end: int, path: str, others) -> bool:
    """
    Args:
        data: Content of a file.
        start: Place of a path in it.
        end: Place after it.
        path: The path.
        others: Paths of the tree.

    Returns:
        Whether it is part of a longer name there, such as `xa/b.py` or
        `a/b.pyc` for `a/b.py`, of the path of another file, or of a link to
        the file at one commit, which stays true.
    """
    if NAME_BEFORE.match(data, start - 1, start) or NAME_BEHIND.match(data, end) or COMMIT.match(data, start - COMMIT_WIDTH, start):
        return True
    before = data[max(start - FOLDERS_WIDTH, 0) : start]
    folders = before[len(before.rstrip(PATH_CHARACTERS)) :].decode().split("/")[:-1]
    return any("/".join([*folders[place:], path]) in others for place in range(len(folders)))


def self_reference(item, snapshot) -> list:
    """
    Args:
        item: Bound rule and the files it judges.
        snapshot: Snapshot holding the files.

    Returns:
        One finding per line with the file's own path, see own_path_lines().
        The name of a file in the root is no path, a link holds the path of
        another file, and a workflow's `paths:` list, its `hashFiles()` and
        CODEOWNERS have to name themselves.
    """
    hits = []
    for path in item.files:
        if "/" in path and path not in snapshot.links and not path.endswith(f"/{OWNERS}"):
            rows = own_path_lines(snapshot.text(path) or b"", path, snapshot.files)
            hits += [code_hit(item.binding.rule, path, row, "", snapshot) for row in outside_filters(rows, path, snapshot)]
    return hits


def outside_filters(rows: list, path: str, snapshot) -> list:
    """
    Args:
        rows: Lines of a file.
        path: Its path.
        snapshot: Snapshot holding it.

    Returns:
        Those that are no path filter and no `hashFiles()` of a workflow.
    """
    if not rows or WORKFLOW not in snapshot.kinds_of(path):
        return rows
    lines = snapshot.text(path).split(b"\n")
    return [row for row in rows if not PATH_FILTER.fullmatch(lines[row - 1])]
