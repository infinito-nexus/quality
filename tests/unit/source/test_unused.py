import pytest

from quality.generic.source.unused import (
    unread_aliases,
    unread_globals,
    unread_hidden_locals,
)


@pytest.mark.parametrize(
    ("text", "path", "expected"),
    [
        ('__all__ = ["run"]\nTIMEOUT = LIMIT\ndef run():\n    pass\n', "m.py", [("TIMEOUT", 2)]),
        ('__all__ = ["run"]\nif a:\n    LIMIT: int = 1\n', "m.py", [("LIMIT", 3)]),
        ("ROOT = Path(__file__).parents[2]\n", "p/__init__.py", [("ROOT", 1)]),
        ('ROOT = Path(__file__).parents[2]\n__all__ = ["ROOT"]\n', "p/__init__.py", []),
        ("HANDLERS = [a, b.c, -1, {'d': 2}]\n", "p/__init__.py", []),
        ("GLOB = f'roles/{P}*'\n", "m.py", []),
        ('__all__ = ["run"] + EXTRA\nLIMIT = 1\n', "m.py", []),
        ('__all__ = ["run"]\n__all__.append("LIMIT")\nLIMIT = 1\n', "m.py", []),
        ("ROOT = Path('.')\ndef f():\n    return ROOT\n", "p/__init__.py", []),
        ('__all__ = ["f"]\nA, B = g()\ndef f():\n    return A\n', "m.py", []),
        ('__all__ = ["f"]\nA, B = g()\n', "m.py", [("A", 2), ("B", 2)]),
        ('__all__ = ["f"]\nOther = make()\ndef f(x: "Other"):\n    pass\n', "m.py", []),
        ('__all__ = ["f"]\nOther = make()\nx = []  # type: list[Other]\nprint(x)\n', "m.py", []),
        ('__all__ = ["f"]\n_ = setup()\n__version__ = "1"\nunused_token = 2\n', "m.py", []),
        ('__all__ = ["f"]\ndef f():\n    value = 1\nclass C:\n    value = 1\n', "m.py", []),
        ('__all__ = ["f"\nLIMIT = 1\n', "m.py", []),
        ("app = create_app()\n", "p/__init__.py", []),
        ('__all__ = ["f"]\nfirst, *rest = g()\nprint(rest)\n', "m.py", []),
        ('__all__ = ["f"]\nfirst, (left, right) = g()\n', "m.py", [("first", 2), ("left", 2), ("right", 2)]),
    ],
    ids=["missing", "block", "package", "package-listed", "plain-value", "no-all", "computed-all", "extended-all", "read", "tuple-read", "tuple", "quoted-annotation", "type-comment", "marked", "other-scope", "syntax-error", "package-object", "starred", "nested"],
)
def test_unread_globals(text, path, expected):
    assert unread_globals(text, path) == expected


@pytest.mark.parametrize(
    ("text", "path", "expected"),
    [
        ("from s import mask as mask\n", "m.py", [("mask", 1)]),
        ("import s as s\n", "m.py", [("s", 1)]),
        ("with guard():\n    from s import (\n        a,\n        b as b,\n    )\n", "m.py", [("b", 4)]),
        ("from s import mask as mask\nmask('x')\n", "m.py", []),
        ('from s import mask as mask\n\n__all__ = ["mask"]\n', "m.py", []),
        ("from s import mask as mask\n", "p/__init__.py", []),
        ("from s import mask\nfrom s import other as another\n", "m.py", []),
        ("def f():\n    from s import mask as mask\n", "m.py", []),
        ("from s import mask as mask\ndef broken(:\n", "m.py", []),
    ],
    ids=["from", "import", "block", "read", "listed", "package", "left-to-ruff", "function", "syntax-error"],
)
def test_unread_aliases(text, path, expected):
    assert unread_aliases(text, path) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("def f():\n    _name, self.email = g()\n", [2]),
        ("async def f():\n    with g() as _handle:\n        pass\n", [2]),
        ("def f():\n    if (_size := g()):\n        pass\n", [2]),
        ("def f():\n    _size: int = g()\n    _late: int\n", [2]),
        ("def f():\n    def h():\n        _inner = 1\n    return h\n", [3]),
        ("def f():\n    _, b = g()\n    return b\n", []),
        ("def f():\n    _name, email = g()\n    return email\n", []),
        ("def f():\n    name = g()\n", []),
        ("def f():\n    _cache = {}\n    def g():\n        return _cache\n    return g\n", []),
        ("def f():\n    global _state\n    _state = 1\n", []),
        ("def f():\n    __x = g()\n    _unused = g()\n", []),
        ("def f():\n    _a = 1\n    return locals()\n", []),
        ("def f():\n    _a = 1\ndef g():\n    return _a\n", [2]),
        ("_a = 1\nclass C:\n    _b = 2\n    def f(self):\n        class D:\n            _c = 3\n        return D\n", []),
        ("def f():\n    _a = 1\n    broken(:\n", []),
        ("def f():\n    _head, (left, right) = g()\n    return left\n", []),
        ("def f():\n    _head, *rest = g()\n    return rest\n", []),
        ("def f():\n    _rich_traceback_guard = True\n", []),
    ],
    ids=["tuple", "with", "walrus", "annotated", "inner", "bare", "tuple-read", "left-to-ruff", "closure", "global", "marked", "locals", "sibling-reads", "other-scope", "syntax-error", "nested-read", "starred-read", "read-from-the-frame"],
)
def test_unread_hidden_locals(text, expected):
    assert unread_hidden_locals(text) == expected
