import ast
import json
import posixpath
import re

from quality import QualityError
from quality.adapters.base import Command, all_files, known_path, relative
from quality.gate import code_hit
from quality.ruledata import require

NOTEBOOK_SUFFIX = ".ipynb"
MODULE_SUFFIXES = (".py", ".pyi", ".pyw")
PYTHON_SUFFIXES = (*MODULE_SUFFIXES, NOTEBOOK_SUFFIX)
SOURCE_ROOTS = ("", "src/")
PACKAGE_MARKERS = ("__init__.py", "__init__.pyi")
UNUSED_IMPORT = "F401"
PACKAGE_STEM = "/__init__"
SOURCE_FOLDER = "src"
COMMENT_OR_CONTINUATION = re.compile(r"#[^\n]*|\\\r?\n")
FROM_IMPORT = re.compile(r"(?m)^[ \t]*from[ \t]+(?=[.\w])(\.*)((?:\w[\w.]*)?)[ \t]+import\b[ \t]*(\([^()]*\)|[^\n;(]*)")
UNPARSED = (SyntaxError, ValueError, RecursionError, MemoryError)


def commands(bound: list, settings: dict, _empty_file) -> list:
    """
    Args:
        bound: Rules with their files.
        settings: The tool's entry in tools.yml.
        _empty_file: Unused.

    Returns:
        One command.
    """
    codes = sorted({code for item in bound for code in item.binding.settings.get("codes", ())})
    prefix = [
        "check",
        "--isolated",
        "--no-cache",
        "--ignore-noqa",
        "--no-respect-gitignore",
        "--no-force-exclude",
        "--no-fix",
        "--output-format",
        "json",
        "--target-version",
        require(settings, "target_version", "tools.yml ruff"),
        "--select",
        ",".join(codes),
        "--",
    ]
    return [Command(prefix, all_files(bound), bound)]


def opens(bound: list, snapshot) -> set:
    """
    Args:
        bound: Rules with their files.
        snapshot: Snapshot ruff runs in. Under --isolated its root is the
            project root, and `.` and `src` are the source roots.

    Returns:
        The files ruff looks up on disk besides its own: the package marker
        of each folder above one of them, for INP001 and same-package
        imports, and each module file or package marker an absolute import
        of theirs names by any leading part under either source root, plus
        one file inside each folder such a part names, whose export creates
        the folder, for the first-party section of I001. Every Python file
        of the snapshot when one of them is a notebook, does not parse, or
        holds an import spelled in other than ASCII.
    """
    files = all_files(bound)
    names = imported_names(files, snapshot)
    if names is None:
        return {path for path in snapshot.paths() if path.endswith(PYTHON_SUFFIXES)}
    markers = {posixpath.join(folder, marker) for path in files for folder in folders_above(path) for marker in PACKAGE_MARKERS}
    return markers | module_candidates(names, snapshot)


def module_candidates(names: set, snapshot) -> set:
    """
    Args:
        names: Dotted module names of absolute imports.
        snapshot: Snapshot ruff runs in.

    Returns:
        Under each source root, every leading part of each name as a module
        file and as a package marker in each Python suffix, plus the first
        file inside each folder such a part names.
    """
    stems = {stem for name in names for stem in module_stems(name)}
    found = {f"{stem}{suffix}" for stem in stems for suffix in PYTHON_SUFFIXES}
    found |= {f"{stem}/__init__{suffix}" for stem in stems for suffix in PYTHON_SUFFIXES}
    return found | ({snapshot.file_under(stem) for stem in stems} - {None})


def folders_above(path: str) -> list:
    parts = path.split("/")[:-1]
    return ["/".join(parts[:count]) for count in range(len(parts) + 1)]


def module_stems(name: str) -> set:
    """
    Args:
        name: Dotted module name of an absolute import.

    Returns:
        Under each source root, the path of every leading part of the name,
        without a suffix.
    """
    parts = name.split(".")
    return {f"{root}{'/'.join(parts[:count])}" for count in range(1, len(parts) + 1) for root in SOURCE_ROOTS}


def imported_names(files: list, snapshot) -> set | None:
    names = set()
    for path in files:
        found = None if path.endswith(NOTEBOOK_SUFFIX) else imports_of(snapshot.data(path))
        if found is None:
            return None
        names |= found
    return names


def imports_of(data: bytes) -> set | None:
    """
    Args:
        data: Content of one Python file.

    Returns:
        The module each absolute import names, for `from a import b` also
        `a.b`. None when the file is not UTF-8, does not parse, or an import
        statement holds a character other than ASCII.
    """
    try:
        source = data.decode("utf-8-sig")
        tree = ast.parse(source)
    except UNPARSED:
        return None
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            if not ast.get_source_segment(source, node).isascii():
                return None
            names |= import_names(node)
    return names


def import_names(node) -> set:
    if isinstance(node, ast.Import):
        return {alias.name for alias in node.names}
    if node.level:
        return set()
    return {node.module, *(f"{node.module}.{alias.name}" for alias in node.names)}


def code_index(bound: list) -> dict:
    index = {}
    for item in bound:
        settings = item.binding.settings
        for code in (*settings.get("codes", ()), *settings.get("always_reported", ())):
            index[code] = item.binding
    return index


def module_path(path: str) -> str:
    """
    Args:
        path: A Python file.

    Returns:
        Its path without the suffix, for a package marker its folder, with a
        leading slash.
    """
    return f"/{posixpath.splitext(path)[0]}".removesuffix(PACKAGE_STEM)


def import_targets(folder: str, dots: str, name: str) -> list:
    """
    Args:
        folder: Folder of the importing file with a leading slash, "" for the
            root.
        dots: The leading dots of the module.
        name: The module after its dots.

    Returns:
        Every module_path() the import can mean: for a relative import the
        one it counts to, for an absolute one its name below each folder on
        the way to the importing file and below the `src` in it.
    """
    parts = folder.split("/")
    tail = [part for part in name.split(".") if part]
    if dots:
        return ["/".join([*parts[: max(len(parts) - len(dots) + 1, 0)], *tail])]
    above = [parts[:count] for count in range(1, len(parts) + 1)]
    return ["/".join([*place, *root, *tail]) for place in above for root in ([], [SOURCE_FOLDER])]


def named_imports(data: bytes) -> list:
    """
    Args:
        data: Content of a Python file.

    Returns:
        The leading dots, the module and the list of names of each
        `from module import names`.
    """
    source = COMMENT_OR_CONTINUATION.sub("", data.decode("utf-8", "replace"))
    return [
        (dots, module, [name.split()[0] for name in names.strip("()").split(",") if name.strip()])
        for dots, module, names in FROM_IMPORT.findall(source)
    ]


def passed_on(snapshot) -> set:
    """
    Args:
        snapshot: Snapshot ruff ran in.

    Returns:
        The module_path() and the name of everything a Python file of the
        snapshot imports by name from another one.
    """
    paths = [path for path in snapshot.paths() if path.endswith(MODULE_SUFFIXES)]
    modules = {module_path(path) for path in paths}
    snapshot.export(paths)
    found = set()
    for path in paths:
        folder = posixpath.dirname(f"/{path}").rstrip("/")
        for dots, module, names in named_imports(snapshot.data(path)):
            targets = modules.intersection(import_targets(folder, dots, module)) - {module_path(path)}
            found.update((target, name) for target in targets for name in names)
    return found


def bound_name(item: dict, path: str, snapshot) -> str:
    """
    Args:
        item: One F401 violation of ruff.
        path: Its file.
        snapshot: Snapshot ruff ran in.

    Returns:
        The name the import binds, which the violation points at.
    """
    line = snapshot.lines(path)[item["location"]["row"] - 1]
    return line[item["location"]["column"] - 1 : item["end_location"]["column"] - 1].split(".")[0]


def package_part(item: dict, path: str) -> bool:
    """
    Args:
        item: One F401 violation of ruff.
        path: Its file.

    Returns:
        Whether a package marker imports by a relative path or from its own
        package, which offers the name to the outside.
    """
    folder, marker = posixpath.split(path)
    if marker not in PACKAGE_MARKERS:
        return False
    parts = folder.split("/")
    own = [f"`{'.'.join(parts[start:])}." for start in range(len(parts))]
    return item["message"].startswith(("`.", *own))


def offered(item: dict, taken: set, snapshot) -> bool:
    """
    Args:
        item: One F401 violation of ruff.
        taken: The passed_on() of the snapshot.
        snapshot: Snapshot ruff ran in.

    Returns:
        Whether another file imports the name from there or a package marker
        offers it.
    """
    path = known_path(relative(item["filename"], snapshot.root), snapshot)
    return package_part(item, path) or (module_path(path), bound_name(item, path, snapshot)) in taken


def reexported(violations: list, snapshot) -> list:
    """
    Args:
        violations: Every violation of one ruff run.
        snapshot: Snapshot ruff ran in.

    Returns:
        The violations without each unused import that is offered().
    """
    unused = [item for item in violations if item["code"] == UNUSED_IMPORT and not item["filename"].endswith(NOTEBOOK_SUFFIX)]
    if not unused:
        return violations
    taken = passed_on(snapshot)
    dropped = {id(item) for item in unused if offered(item, taken, snapshot)}
    return [item for item in violations if id(item) not in dropped]


def parse(stdout: bytes, command: Command, snapshot) -> list:
    index = code_index(command.bound)
    hits = []
    for item in reexported(json.loads(stdout), snapshot):
        binding = index.get(item["code"])
        if binding is None:
            raise QualityError("ruff reported a code outside the selected rules")
        unless = binding.settings.get("unless_message")
        if unless is not None and unless in item["message"]:
            continue
        path = known_path(relative(item["filename"], snapshot.root), snapshot)
        hits.append(
            code_hit(binding.rule, path, item["location"]["row"], item["message"], snapshot)
        )
    return hits
