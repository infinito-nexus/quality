import ast
from dataclasses import dataclass

from quality.adapters.pybindings import (
    NOTHING,
    Bindings,
    answer,
    bindings,
    handed,
    mapping,
)
from quality.adapters.pylabels import SELF, call_name

DEPTH = 5
STEPS = 100
PACKAGES = frozenset({"jinja2", "ansible", "json", "yaml", "ast"})
MAKERS = frozenset({"Template", "from_string", "get_template"})
PARSERS = frozenset({"loads", "json.loads", "safe_load", "yaml.safe_load", "literal_eval", "ast.literal_eval"})
TRIMS = frozenset({"strip", "rstrip"})
SELF_FREE = ("staticmethod", "classmethod")
ITEMS = (ast.List, ast.Tuple)


@dataclass(frozen=True)
class Frame:
    """
    Args:
        module: Module whose names an expression uses.
        home: Module and class self stands for, the class None outside one.
        names: What the function around it binds, NOTHING for the module.
        handed: Parameter to the argument of this one call and the frame of
            the caller.
        depth: Calls between the test and the function, DEPTH for the module.
    """

    module: object
    home: tuple
    names: Bindings
    handed: dict
    depth: int


class Proofs:
    """
    Args:
        program: Resolves names and methods, and keeps what a function gives
            for a node.

    Attributes:
        left: Steps left for the assertion at hand. One that takes more is
            reported.
        module: Module of the test, whose constants no other file changes.
    """

    def __init__(self, program):
        self.program = program
        self.left = 0
        self.module = None

    def hold(self, node, frame: Frame) -> bool:
        """
        Args:
            node: What an assertion of the test compares with a literal and
                what holds repository data, so the text of a template in it
                comes from there.
            frame: Frame of the test.

        Returns:
            Whether it shows that it is the whole result of a template
            rendered with a value the test wrote.
        """
        self.left = STEPS
        self.module = frame.module
        return self.rendered(node, frame)

    def origin(self, node, frame: Frame) -> tuple:
        """
        Returns:
            The expression a name or a call of a helper stands for and its
            frame, as far as that shows, and None once no step is left.
        """
        while self.left > 0:
            self.left -= 1
            found = self.behind(node, frame)
            if found is None:
                return node, frame
            node, frame = found
        return None, frame

    def behind(self, node, frame: Frame) -> tuple | None:
        if isinstance(node, ast.Call):
            return self.helped(node, frame)
        if not isinstance(node, ast.Name):
            return None
        value, owner, names = self.bound(node, frame)
        return (value, owner) if names.kept(node, value) else None

    def bound(self, node, frame: Frame) -> tuple:
        """
        Returns:
            The expression bound to a name, None where it does not show, the
            frame of the expression and all that is bound beside the name.
        """
        if node.id in frame.handed:
            return *frame.handed[node.id], frame.names
        if node.id in frame.names.times or frame.module is not self.module:
            return frame.names.values.get(node.id), frame, frame.names
        names = self.program.fact(bindings, frame.module.tree)
        return names.values.get(node.id), Frame(frame.module, (frame.module, None), NOTHING, {}, DEPTH), names

    def helped(self, call, frame: Frame) -> tuple | None:
        """
        Returns:
            What the one return statement of the helper in a test module gives
            that the call names, and the frame of this call; None for any
            other call.
        """
        found = self.named(call.func, frame)
        if found is None or found[0] not in ("function", "method") or frame.depth >= DEPTH:
            return None
        kind, module, function = found
        if not module.test or any(call_name(item) not in SELF_FREE for item in function.decorator_list):
            return None
        home = frame.home if kind == "method" else (module, None)
        given = {name: (value, frame) for name, value in handed(call, function, kind == "method").items()}
        value = self.program.fact(answer, function)
        return None if value is None else (value, Frame(module, home, self.program.fact(bindings, function), given, frame.depth + 1))

    def named(self, func, frame: Frame) -> tuple | None:
        """
        Returns:
            What a call names, as Index.lookup() gives it, a method with the
            kind "method" and a name of the function itself with the kind
            "local"; None for anything outside the snapshot.
        """
        if isinstance(func, ast.Name):
            return ("local",) if func.id in frame.names.times else self.program.index.lookup(frame.module, func.id, 0)
        known = isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name)
        return self.member(func.value.id, func.attr, frame) if known else None

    def member(self, owner: str, attr: str, frame: Frame) -> tuple | None:
        if owner in SELF and frame.home[1] is not None:
            found = self.program.method(*frame.home, attr, 0)
            return None if found is None else ("method", found[0].module, found[1])
        found = None if owner in frame.names.times else self.program.index.lookup(frame.module, owner, 0)
        return self.program.index.lookup(found[1], attr, 0) if found is not None and found[0] == "module" else None

    def packaged(self, node, frame: Frame) -> bool:
        """
        Returns:
            Whether the expression shows that it comes from an import of one
            of PACKAGES, whatever its value became since.
        """
        node, frame = self.origin(node, frame)
        if isinstance(node, (ast.Call, ast.Attribute)):
            return self.packaged(node.func if isinstance(node, ast.Call) else node.value, frame)
        if not isinstance(node, ast.Name):
            return False
        value, owner, names = self.bound(node, frame)
        if value is not None:
            return names.times[node.id] == 1 and self.packaged(value, owner)
        return node.id not in frame.names.times and self.imported(node.id, frame.module)

    def imported(self, name: str, module) -> bool:
        """
        Returns:
            Whether an import of one of PACKAGES at the top of the module
            binds the name and nothing else in the file does.
        """
        if name not in module.imports or self.program.fact(bindings, module.tree).times[name] != 1:
            return False
        return module.imports[name][0].partition(".")[0] in PACKAGES and self.program.index.lookup(module, name, 0) is None

    def unwrapped(self, call, frame: Frame):
        """
        Returns:
            What str(), a parser or strip() gives in another form as a whole,
            or None for any other call.
        """
        if call.keywords:
            return None
        if not call.args:
            return call.func.value if isinstance(call.func, ast.Attribute) and call.func.attr in TRIMS else None
        name = ast.unparse(call.func)
        whole = name == "str" or (name in PARSERS and self.packaged(call.func, frame))
        return call.args[0] if whole and len(call.args) == 1 else None

    def written(self, node, frame: Frame) -> bool:
        """
        Returns:
            Whether the expression shows a value the test wrote: a literal, a
            mapping or list written out with one, or a template rendered with
            one.
        """
        node, frame = self.origin(node, frame)
        shown = node.operand if isinstance(node, ast.UnaryOp) else node
        if isinstance(shown, ast.Constant):
            return shown.value is not None
        if isinstance(node, ITEMS):
            return any(self.written(value, frame) for value in node.elts)
        return self.entered(node, frame) if isinstance(node, ast.Dict) else self.rendered(node, frame)

    def entered(self, node, frame: Frame) -> bool:
        """
        Returns:
            Whether a mapping written out holds a value the test wrote that
            nothing after it replaces.
        """
        later = set()
        for name, value, home in self.entries(node, frame):
            if name is None:
                return False
            if name not in later and self.written(value, home):
                return True
            later.add(name)
        return False

    def entries(self, node, frame: Frame):
        """
        Returns:
            Key, value and frame of each entry of a mapping, the last first,
            with the entries of a mapping it unpacks in their place. The key
            is None where it does not show.
        """
        if not isinstance(node, ast.Dict):
            yield None, node, frame
            return
        for key, value in zip(reversed(node.keys), reversed(node.values)):
            if key is None:
                yield from self.entries(*self.origin(value, frame))
            else:
                name = self.origin(key, frame)[0]
                yield name.value if isinstance(name, ast.Constant) else None, value, frame

    def rendered(self, node, frame: Frame) -> bool:
        node, frame = self.origin(node, frame)
        if isinstance(node, ITEMS):
            return bool(node.elts) and all(self.rendered(value, frame) for value in node.elts)
        if not isinstance(node, ast.Call) or self.named(node.func, frame) is not None:
            return False
        whole = self.unwrapped(node, frame)
        return self.renders(node, frame) if whole is None else self.rendered(whole, frame)

    def renders(self, call, frame: Frame) -> bool:
        """
        Returns:
            Whether the call is `Templar(variables=values).template(text)` or
            `Template(text).render(values)` with a value the test wrote.
        """
        maker, home = self.origin(call.func.value, frame) if isinstance(call.func, ast.Attribute) else (None, frame)
        if not isinstance(maker, ast.Call) or not self.packaged(maker, home):
            return False
        name = call_name(maker.func)
        if name in MAKERS and call.func.attr == "render":
            return self.entered(mapping(call.args, call.keywords), frame)
        shown = name == "Templar" and call.func.attr == "template"
        return shown and any(item.arg == "variables" and self.written(item.value, home) for item in maker.keywords)
