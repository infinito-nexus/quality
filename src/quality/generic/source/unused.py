import ast
import bisect
import posixpath
import re
from itertools import count

from quality.gate import code_hit
from quality.generic.python import from_module, parsed, statements

ACCEPTED = re.compile(r"_+|__.*|.*unused.*|.*dummy.*|empty|_rich_traceback_(?:guard|omit)")
CONSTANT = re.compile(r"_*[A-Z][A-Z0-9_]*")
REFERENCE_MARK = re.compile(r"[.:]")
TYPED = "py.typed"
STARTED = re.compile(rb"\w:([A-Za-z_]\w*)")
STARTERS = re.compile(r"(?:.*/)?(?:Procfile|Dockerfile|Containerfile|Makefile)[^/]*|.*\.(?:cfg|conf|ini|json|mk|service|sh|toml|ya?ml)(?:\.j2)?")
HIDDEN = re.compile(r"_[A-Za-z0-9_]*[A-Za-z0-9]")
WORD = re.compile(r"[A-Za-z_]\w*")
REDUNDANT_ALIAS = re.compile(r"\b(\w+)[ \t]+as[ \t]+\1\b")
HIDDEN_BINDING = re.compile(r"\b_\w+[ \t]*(?:[,)\]:#\\]|=(?!=)|$)", re.M)
TYPE_COMMENT = "# type:"
EXPORTS = "__all__"
PACKAGE = "__init__.py"
SUFFIX = ".py"
LOCALS = "locals"
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
ATTRIBUTE = None


def exported_names(tree: ast.Module, nodes: list) -> set | None:
    """
    Args:
        tree: A module.
        nodes: Its module-level statements, see statements().

    Returns:
        The names its `__all__` lists, none where it has no `__all__`, or
        None where code computes the list.
    """
    owners = (node.func.value for node in ast.walk(tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute))
    if any(map(is_exports, owners)):
        return None
    names = set()
    for node in nodes:
        targets = node.targets if isinstance(node, ast.Assign) else [getattr(node, "target", None)]
        if any(map(is_exports, targets)):
            listed = literal_items(node)
            if listed is None:
                return None
            names.update(listed)
    return names


def is_exports(node) -> bool:
    return isinstance(node, ast.Name) and node.id == EXPORTS


def literal_items(node: ast.stmt) -> list | None:
    """
    Args:
        node: A statement that binds a name.

    Returns:
        The items of the list or tuple of constants it assigns, or None
        where it does anything else.
    """
    if not isinstance(node, ast.Assign) or not isinstance(node.value, (ast.List, ast.Tuple)):
        return None
    return [item.value for item in node.value.elts] if all(isinstance(item, ast.Constant) for item in node.value.elts) else None


def annotations(tree: ast.Module) -> list:
    found = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.arg, ast.AnnAssign)):
            found.append(node.annotation)
        elif isinstance(node, FUNCTIONS):
            found.append(node.returns)
    return [node for node in found if node is not None]


def read_names(tree: ast.Module, text: str) -> set:
    """
    Args:
        tree: A module.
        text: Its source.

    Returns:
        Every name it reads, those in a quoted annotation and in a type
        comment included.
    """
    names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Store)}
    for annotation in annotations(tree):
        for leaf in ast.walk(annotation):
            if isinstance(leaf, ast.Constant) and isinstance(leaf.value, str):
                names.update(WORD.findall(leaf.value))
    for line in text.split("\n"):
        names.update(WORD.findall(line.partition(TYPE_COMMENT)[2]))
    return names


def plain(value: ast.expr) -> bool:
    """
    Args:
        value: The value of an assignment.

    Returns:
        Whether it is built from constants, names and attributes alone, so
        a package hands it on without computing anything.
    """
    return all(
        isinstance(node, (ast.Constant, ast.Name, ast.Attribute, ast.Tuple, ast.List, ast.Set, ast.Dict, ast.BinOp, ast.UnaryOp, ast.operator, ast.unaryop, ast.expr_context))
        for node in ast.walk(value)
    )


def name_groups(targets: list) -> list:
    """
    Args:
        targets: The targets of a binding.

    Returns:
        The names each binds, those of a tuple or list, also inside another
        and behind a star, as one group.
    """
    groups = []
    for target in targets:
        group, pending = [], [target]
        while pending:
            node = pending.pop()
            if isinstance(node, ast.Name):
                group.append(node)
            elif isinstance(node, (ast.Tuple, ast.List)):
                pending += reversed(node.elts)
            elif isinstance(node, ast.Starred):
                pending.append(node.value)
        groups.append(group)
    return [group for group in groups if group]


def global_bindings(nodes: list) -> list:
    found = []
    for node in nodes:
        if isinstance(node, ast.Assign):
            found += [(group, node.value) for group in name_groups(node.targets)]
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            found += [(group, node.value) for group in name_groups([node.target])]
    return found


class Module:
    """
    Args:
        tree: A module.
        text: Its source.

    Attributes:
        nodes: Its module-level statements, see statements().
        exported: See exported_names().
        read: See read_names().
    """

    def __init__(self, tree: ast.Module, text: str):
        self.nodes = statements(tree.body)
        self.exported = exported_names(tree, self.nodes)
        self.read = read_names(tree, text)

    def leaves(self, name: str) -> bool:
        """
        Args:
            name: Name the module binds.

        Returns:
            Whether it neither reads nor exports it, and the name says
            nothing of that sort itself, as `_` and `unused_value` do.
        """
        return not (name in self.read or name in self.exported or ACCEPTED.fullmatch(name))

    def unread(self, group: list) -> list:
        """
        Args:
            group: Names one target binds.

        Returns:
            (name, line) of each where the module leaves them all.
        """
        return [(name.id, name.lineno) for name in group] if all(self.leaves(name.id) for name in group) else []


def read_module(text: str) -> Module | None:
    """
    Args:
        text: Python source.

    Returns:
        The module, or None where it does not parse or code computes its
        `__all__`.
    """
    tree = parsed(text)
    module = None if tree is None else Module(tree, text)
    return None if module is None or module.exported is None else module


def unread_globals(text: str, path: str) -> list:
    """
    Args:
        text: Python source.
        path: Path of the file.

    Returns:
        (name, line) of each module-level variable the module neither reads
        nor lists in `__all__`. Only a module with a literal `__all__` tells
        what it hands on. Of a package without one only a computed constant
        such as `ROOT` counts, as programs look objects such as `app` up by
        name; a tuple counts when nothing reads any part of it.
    """
    package = posixpath.basename(path) == PACKAGE
    module = read_module(text) if package or EXPORTS in text else None
    if module is None or not (module.exported or package):
        return []
    return [pair for group in judged_groups(module) for pair in module.unread(group)]


def judged_groups(module: Module) -> list:
    return [group for group, value in global_bindings(module.nodes) if module.exported or computed_constant(group, value)]


def computed_constant(group: list, value: ast.expr) -> bool:
    return not plain(value) and all(CONSTANT.fullmatch(name.id) for name in group)


def unread_aliases(text: str, path: str) -> list:
    """
    Args:
        text: Python source.
        path: Path of the file.

    Returns:
        (name, line) of each module-level `import x as x` or `from m import
        x as x` whose name the module neither reads nor lists in `__all__`.
        ruff takes the repeated name for a re-export and stays silent; a
        package is where those belong, so its imports are none.
    """
    module = read_module(text) if posixpath.basename(path) != PACKAGE and REDUNDANT_ALIAS.search(text) else None
    if module is None:
        return []
    imports = [node for node in module.nodes if isinstance(node, (ast.Import, ast.ImportFrom))]
    return [(alias.name, alias.lineno) for node in imports for alias in node.names if alias.asname == alias.name and module.leaves(alias.name)]


class Scopes:
    """
    Args:
        tree: A module.

    Attributes:
        bindings: (function, names) per group a function binds itself, not
            in a function, class or lambda inside it.
        reads: Name to the ascending places something reads or shares it.
        spans: Function to its first place and the place after its last one.
    """

    def __init__(self, tree: ast.Module):
        self.bindings, self.reads, self.spans = [], {}, {}
        places = count()
        pending = [(tree, None, False)]
        while pending:
            node, owner, closes = pending.pop()
            place = next(places)
            if closes:
                self.spans[node] = (self.spans[node], place)
                continue
            self.note(node, owner, place)
            if isinstance(node, FUNCTIONS):
                self.spans[node] = place
                pending.append((node, owner, True))
            pending += [(child, self.owner(node, owner), False) for child in ast.iter_child_nodes(node)]

    def owner(self, node: ast.AST, owner):
        if isinstance(node, FUNCTIONS):
            return node
        return None if isinstance(node, (ast.ClassDef, ast.Lambda)) else owner

    def note(self, node: ast.AST, owner, place: int) -> None:
        if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Store):
            self.reads.setdefault(node.id, []).append(place)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            for name in node.names:
                self.reads.setdefault(name, []).append(place)
        elif owner is not None:
            self.bindings += [(owner, group) for group in name_groups(bound_targets(node))]

    def reads_in(self, function, name: str) -> bool:
        first, end = self.spans[function]
        places = self.reads.get(name, [])
        at = bisect.bisect_left(places, first)
        return at < len(places) and places[at] < end


def bound_targets(node: ast.AST) -> list:
    if isinstance(node, ast.Assign):
        return node.targets
    if isinstance(node, ast.NamedExpr) or (isinstance(node, ast.AnnAssign) and node.value is not None):
        return [node.target]
    return [node.optional_vars] if isinstance(node, ast.withitem) and node.optional_vars is not None else []


def unread_hidden_locals(text: str) -> list:
    """
    Args:
        text: Python source.

    Returns:
        The line of each local such as `_name` that its function never
        reads; a tuple counts when nothing reads any part of it. ruff takes
        the underscore for a mark and stays silent.
    """
    tree = parsed(text) if HIDDEN_BINDING.search(text) else None
    if tree is None:
        return []
    scopes = Scopes(tree)
    return sorted(
        name.lineno
        for function, group in scopes.bindings
        if not any(scopes.reads_in(function, name.id) for name in group) and not scopes.reads_in(function, LOCALS)
        for name in group
        if HIDDEN.fullmatch(name.id) and not ACCEPTED.fullmatch(name.id)
    )


def module_name(path: str) -> str:
    """
    Args:
        path: Path of a Python file.

    Returns:
        The last part of the dotted name it is imported by.
    """
    folder, base = posixpath.split(path)
    return posixpath.basename(folder) if base == PACKAGE else base.removesuffix(SUFFIX)


def names_taken(tree: ast.Module, path: str, wanted: set) -> set:
    """
    Args:
        tree: A module.
        path: Its path.
        wanted: Names other modules define.

    Returns:
        (module, name) per wanted name it imports from that module, and
        (ATTRIBUTE, name) per one it reads as an attribute or names in a
        string, as `patch("pkg.mod.NAME")` and `run("pkg:NAME")` do.
    """
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            module = from_module(node, path).rpartition(".")[2]
            found.update((module, alias.name) for alias in node.names if alias.name in wanted)
        elif isinstance(node, ast.Attribute) and node.attr in wanted:
            found.add((ATTRIBUTE, node.attr))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and (name := REFERENCE_MARK.split(node.value)[-1]) in wanted:
            found.add((ATTRIBUTE, name))
    return found


def taken_elsewhere(snapshot, unread: dict) -> set:
    """
    Args:
        snapshot: Snapshot of the whole tree or index.
        unread: Path to the (name, line) pairs its own module does not read.

    Returns:
        names_taken() of every other Python file of the tree, of which only
        one that spells a name is parsed, and started_names().
    """
    wanted = {name for pairs in unread.values() for name, _ in pairs}
    if not wanted:
        return set()
    paths = [path for path in snapshot.files if path.endswith(SUFFIX)]
    snapshot.export(paths)
    found = started_names(snapshot, wanted)
    for path in paths:
        text = snapshot.data(path).decode("utf-8", "replace")
        tree = None if wanted.isdisjoint(WORD.findall(text)) else parsed(text)
        if tree is not None:
            found |= names_taken(tree, path, wanted)
    return found


def started_names(snapshot, wanted: set) -> set:
    """
    Args:
        snapshot: Snapshot of the whole tree or index.
        wanted: Names modules define.

    Returns:
        (ATTRIBUTE, name) per one a container, service, script or project
        file starts as `module:name`.
    """
    paths = [path for path in snapshot.files if STARTERS.fullmatch(path)]
    snapshot.export(paths)
    names = {name.decode() for path in paths for name in STARTED.findall(snapshot.data(path))}
    return {(ATTRIBUTE, name) for name in names & wanted}


def no_folders(_snapshot) -> tuple:
    return ()


def typed_packages(snapshot) -> tuple:
    """
    Args:
        snapshot: Snapshot of the whole tree or index.

    Returns:
        Each folder with a `py.typed`, a slash behind it. To the users of
        such a package `import x as x` says that it hands the name on.
    """
    folders = (posixpath.dirname(path) for path in snapshot.files if posixpath.basename(path) == TYPED)
    return tuple(f"{folder}/" if folder else "" for folder in folders)


def unread_everywhere(pairs_of, left_out):
    """
    Args:
        pairs_of: Function from the text and path of a module to the (name,
            line) pairs it does not read itself.
        left_out: Function from the snapshot to the folders whose modules
            are not judged.

    Returns:
        The builtin that reports each pair no other module takes either.
    """

    def check(item, snapshot) -> list:
        unread, folders = {}, left_out(snapshot)
        for path in item.files:
            pairs = [] if path.startswith(folders) else pairs_of(snapshot.data(path).decode("utf-8", "replace"), path)
            if pairs:
                unread[path] = pairs
        taken = taken_elsewhere(snapshot, unread)
        return [
            code_hit(item.binding.rule, path, line, "", snapshot)
            for path, pairs in unread.items()
            for name, line in pairs
            if (module_name(path), name) not in taken and (ATTRIBUTE, name) not in taken
        ]

    return check
