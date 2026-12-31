import ast
import json
import posixpath

from quality import QualityError
from quality.adapters.base import Command, all_files, known_path, relative
from quality.gate import code_hit
from quality.generic.python import parsed
from quality.generic.python.calls import contested_calls
from quality.generic.reexports import MODULE_SUFFIXES, Modules
from quality.ruledata import require

NOTEBOOK_SUFFIX = ".ipynb"
PYTHON_SUFFIXES = (*MODULE_SUFFIXES, NOTEBOOK_SUFFIX)
SOURCE_ROOTS = ("", "src/")
PACKAGE_MARKERS = ("__init__.py", "__init__.pyi")
UNUSED_IMPORT = "F401"
UNPARSED = "invalid-syntax"
FIRST_PARTY = "first_party"
OTHER_FORMATS = ("Pipfile", "poetry.lock")


def declared(settings: dict, snapshot) -> dict:
    """
    Args:
        settings: The tool's entry in tools.yml.
        snapshot: Snapshot of one side.

    Returns:
        The settings with FIRST_PARTY, the packages an import of which counts
        as one of the repository itself: those of Infinito.Nexus core, where
        the repository holds roles for it, and none elsewhere.
    """
    roles, packages = (require(settings, key, "tools.yml ruff") for key in ("core_roles", "core_packages"))
    return {**settings, FIRST_PARTY: [] if snapshot.file_under(roles) is None else packages}


def commands(bound: list, settings: dict, _empty_file) -> list:
    """
    Args:
        bound: Rules with their files.
        settings: What declared() makes of the tool's entry in tools.yml.
        _empty_file: Unused.

    Returns:
        One command for the codes ruff judges at its own line length, and one
        for each other code whose verdict depends on another one.
    """
    codes = sorted({code for item in bound for code in item.binding.settings.get("codes", ())})
    widths = require(settings, "line_lengths", "tools.yml ruff")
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
        "--config",
        f"lint.isort.known-first-party={json.dumps(settings[FIRST_PARTY])}",
    ]
    plain = [code for code in codes if code not in widths]
    first = [Command([*prefix, "--select", ",".join(plain), "--"], all_files(bound), bound)] if plain else []
    wide = [([*prefix, "--line-length", str(widths[code]), "--select", code, "--"], asking(bound, code)) for code in codes if code in widths]
    return first + [Command(start, all_files(found), found, beside=bool(plain)) for start, found in wide]


def asking(bound: list, code: str) -> list:
    return [item for item in bound if code in item.binding.settings.get("codes", ())]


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
    except UnicodeDecodeError:
        return None
    tree = parsed(source)
    if tree is None:
        return None
    names, rows = set(), source.encode("utf-8").splitlines(keepends=True)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            if not ascii_statement(rows, node):
                return None
            names |= import_names(node)
    return names


def ascii_statement(rows: list, node) -> bool:
    """
    Args:
        rows: The lines of a Python file as UTF-8, without a byte order mark.
        node: A statement of it.

    Returns:
        Whether its text holds ASCII characters only. ast.get_source_segment()
        splits the whole file for each statement.
    """
    first, last = node.lineno - 1, node.end_lineno - 1
    if first == last:
        return rows[first][node.col_offset : node.end_col_offset].isascii()
    return all(part.isascii() for part in (rows[first][node.col_offset :], *rows[first + 1 : last], rows[last][: node.end_col_offset]))


def import_names(node) -> set:
    if isinstance(node, ast.Import):
        return {alias.name for alias in node.names}
    if node.level:
        return set()
    return {node.module, *(f"{node.module}.{alias.name}" for alias in node.names)}


def code_index(bound: list) -> dict:
    """
    Args:
        bound: Rules with their files.

    Returns:
        Per code of ruff the bindings it is a finding of: a file ruff cannot
        read breaks the syntax rule and is unread for the hard ones.
    """
    index = {}
    for item in bound:
        settings = item.binding.settings
        for code in (*settings.get("codes", ()), *settings.get("always_reported", ())):
            index.setdefault(code, []).append(item.binding)
    return index


def reexported(violations: list, snapshot) -> list:
    """
    Args:
        violations: Every violation of one ruff run.
        snapshot: Snapshot ruff ran in.

    Returns:
        The violations without each unused import whose name another file
        imports from there or a package marker offers.
    """
    if all(item["code"] != UNUSED_IMPORT for item in violations):
        return violations
    modules = Modules(snapshot)
    taken = modules.passed_on()
    kept = []
    for item in violations:
        path = known_path(relative(item["filename"], snapshot.root), snapshot)
        end = item["end_location"]
        judged = item["code"] == UNUSED_IMPORT and path.endswith(MODULE_SUFFIXES)
        if not (judged and modules.offers(path, (end["row"], end["column"] - 1), taken)):
            kept.append(item)
    return kept


def parse(stdout: bytes, command: Command, snapshot) -> list:
    hits = reported(stdout, command, snapshot)
    if command.beside:
        return hits
    skipped = [gap for path in command.files if posixpath.basename(path) in OTHER_FORMATS for gap in gaps(command, path, snapshot)]
    return hits + skipped + unresolved(command, snapshot, {(hit.rule.id, hit.path, hit.line) for hit in hits})


def reported(stdout: bytes, command: Command, snapshot) -> list:
    index = code_index(command.bound)
    hits = []
    for item in reexported(json.loads(stdout), snapshot):
        if command.beside and item["code"] == UNPARSED:
            continue
        if item["code"] not in index:
            raise QualityError("ruff reported a code outside the selected rules")
        path = known_path(relative(item["filename"], snapshot.root), snapshot)
        for binding in index[item["code"]]:
            unless = binding.settings.get("unless_message")
            if unless is None or unless not in item["message"]:
                hits.append(code_hit(binding.rule, path, item["location"]["row"], item["message"], snapshot))
    return hits


def unresolved(command: Command, snapshot, known: set) -> list:
    """
    Args:
        command: The command ruff ran.
        snapshot: Snapshot it ran on.
        known: Rule, path and line of each finding ruff reported.

    Returns:
        A finding on each further line where a rule with `calls` names a
        function the file calls through a name it binds more than once: ruff
        resolves such a name to nothing. A file that cannot be judged this
        way counts as unread.
    """
    judging = {path: [] for path in command.files}
    for item in command.bound:
        for path in judging.keys() & set(item.files) if "calls" in item.binding.settings else ():
            judging[path].append(item.binding)
    hits = [hit for path, bindings in judging.items() for hit in looked_up(command, path, bindings, snapshot)]
    found = {(hit.rule.id, hit.path, hit.line): hit for hit in hits}
    return [hit for key, hit in found.items() if key not in known]


def looked_up(command: Command, path: str, bindings: list, snapshot) -> list:
    try:
        source = snapshot.data(path).decode("utf-8-sig")
    except UnicodeDecodeError:
        return gaps(command, path, snapshot)
    hits = []
    for binding in bindings:
        settings = binding.settings
        rows = contested_calls(source, settings["calls"], require(settings, "names_max", f"enforcer of {binding.rule.id}"))
        hits += gaps(command, path, snapshot) if rows is None else [code_hit(binding.rule, path, row, "", snapshot) for row in rows]
    return hits


def gaps(command: Command, path: str, snapshot) -> list:
    """
    Args:
        command: The command that was to read the file.
        path: A Python file some hard rule has not judged, such as a script
            named `Pipfile`, which ruff takes for TOML and skips.
        snapshot: Snapshot holding the file.

    Returns:
        The finding of the rule that stands for a file ruff cannot read.

    Raises:
        QualityError: The run leaves every such rule out.
    """
    bindings = code_index(command.bound).get(UNPARSED, [])
    if not bindings:
        raise QualityError(f"no selected rule names a file that cannot be judged: {path}")
    return [code_hit(binding.rule, path, None, UNPARSED, snapshot) for binding in bindings if binding.rule.file_gap()]
