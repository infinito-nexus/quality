import pytest

from quality.generic import python


@pytest.mark.parametrize(
    ("text", "path", "expected"),
    [
        ("import os\nfrom os import path\n", "m.py", [1]),
        ("import os\nfrom os.path import join\n", "m.py", []),
        ("import os.path\nfrom os.path import join\n", "m.py", [1]),
        ("from os import path\nfrom os import sep\n", "m.py", []),
        ("import pkg.sibling\nfrom . import x\nfrom .sibling import y\n", "pkg/m.py", [1]),
        ("import pkg\nfrom . import x\n", "pkg/m.py", [1]),
        ("import a, b\nfrom b import c\n", "m.py", [1]),
        ("def broken(:\n", "m.py", []),
    ],
    ids=["both", "submodule-only-from", "dotted", "from-only", "relative-sibling", "relative-package", "multi-alias", "syntax-error"],
)
def test_import_both_forms(text, path, expected):
    assert python.import_both_forms(text, path) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('from a import Mesh\n\n__all__ = [\n    "Mesh",\n]\n', [4]),
        ('from a import b\n__all__ = ["b"]\n', []),
        ('from a import MODES\n__all__ = ["MODES"]\n', []),
        ('from a import Mesh\n\n\nclass Mesh:\n    pass\n\n\n__all__ = ["Mesh"]\n', []),
        ('import a.Cc\n__all__ = ("a", "Other")\nOther = 1\n', []),
        ('try:\n    from a import Mesh\nexcept ImportError:\n    pass\n__all__ = ["Mesh"]\n', [5]),
        ('from a import Mesh as Alias\n__all__ = ["Alias", "Mesh"]\n', [2]),
        ("from a import Mesh\n__all__ = []\n", []),
    ],
    ids=["class", "function", "constant", "redefined", "dotted-import", "nested-import", "alias", "empty"],
)
def test_all_imported_name(text, expected):
    assert python.all_imported_name(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("def f(x):\n    if x:\n        return 1, 2\n    return 1, 2, 3\n", [1]),
        ("def f(x):\n    if x:\n        return 1, 2\n    return 3, 4\n", []),
        ("def f(x):\n    def g():\n        return 1, 2, 3\n    return 1, 2\n", []),
        ("def f(x):\n    if x:\n        return 1, 2\n    return None\n", []),
        ("def f(c):\n    return (a, b, *c) if c else (b,)\n", [1]),
        ("def f(c) -> tuple[str, ...]:\n    return (a, b) if c else (b,)\n", []),
        ("async def f(x):\n    if x:\n        return ()\n    return (1, 2)\n", [1]),
    ],
    ids=["mixed", "same", "nested-function", "scalar", "conditional", "annotated", "async-empty"],
)
def test_mixed_tuple_return(text, expected):
    assert python.mixed_tuple_return(text) == expected
