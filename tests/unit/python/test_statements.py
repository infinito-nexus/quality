import tracemalloc

import pytest

from quality.generic import python
from tests.unit.timing import GROWTH, SLOWDOWN_LIMIT, slowdowns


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


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param("try:\n    load(name)\n    store(name)\nexcept TimeoutError:\n    pass\n", [4], id="named-error"),
        pytest.param("try:\n    a()\n    b()\nexcept OSError as error:\n    pass\n    pass\n    pass\n", [4], id="many-passes"),
        pytest.param("try:\n    a()\n    b()\nexcept OSError:\n    pass\n    log()\n", [], id="does-more"),
        pytest.param("try:\n    a()\n    b()\nexcept OSError:\n    ...\n", [], id="ellipsis"),
        pytest.param("try:\n    a()\n    b()\nexcept ():\n    pass\n", [], id="names-no-error"),
        pytest.param("try:\n    a()\nexcept OSError:\n    log()\nexcept ValueError:\n    pass\n", [5], id="second-clause"),
        pytest.param("try:\n    a()\n    b()\nexcept:\n    pass\n", [], id="s110-bare"),
        pytest.param("try:\n    a()\n    b()\nexcept:\n    pass\n    pass\n", [4], id="bare-two-passes"),
        pytest.param("try:\n    a()\n    b()\nexcept Exception:\n    pass\n", [], id="s110-exception"),
        pytest.param("try:\n    a()\n    b()\nexcept Exception:\n    pass\n    pass\n", [4], id="exception-two-passes"),
        pytest.param("try:\n    a()\n    b()\nexcept (OSError, BaseException):\n    pass\n", [], id="s110-tuple"),
        pytest.param("try:\n    a()\n    b()\nexcept (OSError, ValueError):\n    pass\n", [4], id="tuple"),
        pytest.param("try:\n    a()\n    b()\nexcept builtins.Exception:\n    pass\n", [], id="s110-builtins"),
        pytest.param("try:\n    a()\n    b()\nexcept lib.Exception:\n    pass\n", [4], id="exception-of-module"),
        pytest.param("from lib import Exception\ntry:\n    a()\n    b()\nexcept Exception:\n    pass\n", [5], id="exception-imported"),
        pytest.param("from builtins import Exception as E\ntry:\n    a()\n    b()\nexcept E:\n    pass\n", [], id="s110-alias"),
        pytest.param("import builtins as b\ntry:\n    a()\n    b()\nexcept b.Exception:\n    pass\n", [], id="s110-module-alias"),
        pytest.param("class Exception(OSError):\n    x = 1\ntry:\n    a()\n    b()\nexcept Exception:\n    pass\n", [6], id="exception-defined"),
        pytest.param("try:\n    load(name)\n    store(name)\nexcept TimeoutError:\n    pass\nelse:\n    report(name)\n", [], id="else"),
        pytest.param("try:\n    a()\n    b()\nexcept OSError:\n    pass\nfinally:\n    c()\n", [4], id="finally"),
        pytest.param("try:\n    try:\n        a()\n        b()\n    except OSError:\n        pass\nexcept KeyError:\n    log()\nelse:\n    c()\n", [5], id="inside-try-with-else"),
        pytest.param("def f():\n    try:\n        a()\n        return 1\n    except OSError:\n        pass\n    return 2\n", [], id="return"),
        pytest.param("def f():\n    try:\n        if a():\n            return 1\n    except OSError:\n        pass\n    finally:\n        b()\n", [5], id="return-sometimes"),
        pytest.param("try:\n    a()\n    raise ValueError\nexcept OSError:\n    pass\n", [], id="raise"),
        pytest.param("for x in y:\n    try:\n        a(x)\n        continue\n    except OSError:\n        pass\n    b(x)\n", [], id="continue"),
        pytest.param("while True:\n    try:\n        a()\n        break\n    except OSError:\n        pass\n", [], id="break"),
        pytest.param("try:\n    a()\n    for x in y:\n        break\nexcept OSError:\n    pass\n", [5], id="break-of-inner-loop"),
        pytest.param("def f():\n    try:\n        if a():\n            return 1\n        elif b():\n            return 2\n        else:\n            raise KeyError\n    except OSError:\n        pass\n", [], id="each-branch-leaves"),
        pytest.param("def f():\n    try:\n        with a() as b:\n            return b.c()\n    except OSError:\n        pass\n", [], id="with-leaves"),
        pytest.param("def f():\n    try:\n        match a():\n            case 1:\n                return 1\n            case _:\n                return 2\n    except OSError:\n        pass\n", [], id="each-case-leaves"),
        pytest.param("def f():\n    try:\n        a()\n        match b():\n            case 1:\n                return 1\n    except OSError:\n        pass\n", [7], id="no-case-met"),
        pytest.param("def f():\n    try:\n        try:\n            return a()\n        except KeyError:\n            return b()\n    except OSError:\n        pass\n", [], id="inner-try-leaves"),
        pytest.param("def f():\n    try:\n        try:\n            return a()\n        except KeyError:\n            b()\n    except OSError:\n        pass\n", [7], id="inner-clause-stays"),
        pytest.param("try:\n    store(name)\nexcept TimeoutError:\n    pass\n", [], id="suppress"),
        pytest.param("try:\n    a()\nexcept:\n    pass\n    pass\n", [], id="suppress-bare-two-passes"),
        pytest.param("try:\n    a()\nexcept OSError:\n    pass\nfinally:\n    b()\n", [3], id="no-suppress-finally"),
        pytest.param("try:\n    a()\nexcept OSError:\n    pass\nexcept ValueError:\n    pass\n", [3, 5], id="no-suppress-two-clauses"),
        pytest.param("try:\n    if a:\n        b()\nexcept OSError:\n    pass\n", [4], id="no-suppress-block"),
        pytest.param("try:\n    match a:\n        case 1:\n            b()\nexcept OSError:\n    pass\n", [5], id="no-suppress-cases"),
        pytest.param("try:\n    a()\n    next(b)\nexcept StopIteration:\n    pass\n", [], id="end"),
        pytest.param("try:\n    a()\n    next(b)\nexcept (OSError, StopIteration):\n    pass\n", [], id="end-in-tuple"),
        pytest.param("try:\n    a()\n    next(b)\nexcept lib.StopIteration:\n    pass\n", [4], id="end-of-module"),
        pytest.param("try:\n    d[k]\nexcept KeyError:\n    pass\nfinally:\n    a()\n", [], id="read-subscript"),
        pytest.param("try:\n    d[k]\nexcept (KeyError, builtins.IndexError):\n    pass\nfinally:\n    a()\n", [], id="read-subscript-both"),
        pytest.param("try:\n    d[k]\nexcept LookupError:\n    pass\nfinally:\n    a()\n", [], id="read-subscript-parent"),
        pytest.param("try:\n    d[k]\nexcept (KeyError, TypeError):\n    pass\nfinally:\n    a()\n", [3], id="read-subscript-one-more"),
        pytest.param("try:\n    d[k]\nexcept lib.KeyError:\n    pass\nfinally:\n    a()\n", [3], id="read-subscript-error-of-module"),
        pytest.param("try:\n    d[k]\n    a()\nexcept KeyError:\n    pass\n", [4], id="question-and-more"),
        pytest.param("try:\n    d[k]\nexcept KeyError:\n    log()\nexcept:\n    pass\n    pass\n", [5], id="question-bare"),
        pytest.param("try:\n    del d[k]\nexcept KeyError:\n    pass\nfinally:\n    a()\n", [], id="delete-subscript"),
        pytest.param("try:\n    del d[k], d[j]\nexcept KeyError:\n    pass\nfinally:\n    a()\n", [3], id="delete-two"),
        pytest.param("try:\n    v = d[k]\nexcept IndexError:\n    pass\nfinally:\n    a()\n", [], id="store-subscript"),
        pytest.param("try:\n    v: int = d[k]\nexcept KeyError:\n    pass\nfinally:\n    a()\n", [], id="store-annotated"),
        pytest.param("try:\n    v += d[k]\nexcept KeyError:\n    pass\nfinally:\n    a()\n", [], id="store-augmented"),
        pytest.param("try:\n    d[k] = v\nexcept KeyError:\n    pass\nfinally:\n    a()\n", [3], id="subscript-on-the-left"),
        pytest.param("try:\n    d[k]: int\nexcept KeyError:\n    pass\nfinally:\n    a()\n", [3], id="annotation-only"),
        pytest.param("try:\n    v = d[k] + 1\nexcept KeyError:\n    pass\nfinally:\n    a()\n", [3], id="subscript-inside-sum"),
        pytest.param("try:\n    o.x\nexcept AttributeError:\n    pass\nfinally:\n    a()\n", [], id="read-attribute"),
        pytest.param("try:\n    o.x\nexcept KeyError:\n    pass\nfinally:\n    a()\n", [3], id="read-attribute-other-error"),
        pytest.param("try:\n    del o.x\nexcept AttributeError:\n    pass\nfinally:\n    a()\n", [], id="delete-attribute"),
        pytest.param("try:\n    v = o.x\nexcept AttributeError:\n    pass\nfinally:\n    a()\n", [], id="store-attribute"),
        pytest.param("try:\n    o.x()\nexcept AttributeError:\n    pass\nfinally:\n    a()\n", [3], id="call-attribute"),
        pytest.param("try:\n    v = getattr(o, n)\nexcept AttributeError:\n    pass\nfinally:\n    a()\n", [], id="getattr"),
        pytest.param("try:\n    setattr(o, n, v)\nexcept AttributeError:\n    pass\nfinally:\n    a()\n", [], id="setattr"),
        pytest.param("try:\n    delattr(o, n)\nexcept AttributeError:\n    pass\nfinally:\n    a()\n", [], id="delattr"),
        pytest.param("try:\n    hasattr(o, n)\nexcept AttributeError:\n    pass\nfinally:\n    a()\n", [3], id="hasattr"),
        pytest.param("try:\n    unicode\nexcept NameError:\n    pass\nfinally:\n    a()\n", [], id="name"),
        pytest.param("try:\n    v = unicode\nexcept NameError:\n    pass\nfinally:\n    a()\n", [3], id="name-on-the-right"),
        pytest.param('try:\n    s.encode("ascii")\nexcept UnicodeEncodeError:\n    pass\nfinally:\n    a()\n', [], id="encode"),
        pytest.param('try:\n    v = s.decode("ascii")\nexcept UnicodeDecodeError:\n    pass\nfinally:\n    a()\n', [], id="decode"),
        pytest.param("try:\n    s.encode()\nexcept UnicodeDecodeError:\n    pass\nfinally:\n    a()\n", [3], id="encode-that-decodes"),
        pytest.param("try:\n    a()\n    b()\nexcept f().g.Exception:\n    pass\n", [4], id="exception-of-call"),
        pytest.param(f"try:\n    a()\n    b()\nexcept m{'.n' * 1000}:\n    pass\n", [4], id="long-chain"),
        pytest.param("try:\n    v = s.decode(n)\nexcept (UnicodeDecodeError, LookupError):\n    pass\nfinally:\n    a()\n", [3], id="decode-one-more"),
        pytest.param('try:\n    encode(s, "ascii")\nexcept UnicodeEncodeError:\n    pass\nfinally:\n    a()\n', [3], id="encode-no-method"),
        pytest.param("try:\n    a()\n    b()\nexcept* OSError:\n    pass\n", [4], id="group"),
        pytest.param("try:\n    a()\n    b()\nexcept* Exception:\n    pass\n", [], id="s110-group"),
        pytest.param("try:\n    a(\nexcept OSError:\n    pass\n", [], id="syntax-error"),
        pytest.param("\ufefftry:\n    a()\n    b()\nexcept OSError:\n    pass\n", [4], id="byte-order-mark"),
        pytest.param("\ufefftry:\n    a()\nexcept OSError:\n    pass\n", [], id="byte-order-mark-suppress"),
        pytest.param("try:\n    try:\n        a()\n        b()\n    except OSError:\n        pass\n    c()\nexcept OSError:\n    pass\ntry:\n    a()\n    b()\nexcept OSError:\n    pass\n", [5, 8, 13], id="sorted"),
    ],
)
def test_typed_passes(text, expected):
    assert python.typed_passes(text) == expected


def nested_tries(depth: int) -> str:
    opened = "".join(f"{' ' * level}try:\n" for level in range(depth))
    closed = "".join(f"{' ' * level}except KeyError:\n{' ' * level} pass\n" for level in reversed(range(depth)))
    return f"{opened}{' ' * depth}x = [{'0, ' * depth * 400}]\n{closed}"


def test_a_long_line_below_many_tries_is_read_once():
    assert min(slowdowns(python.typed_passes, 5, nested_tries)) < SLOWDOWN_LIMIT


def memory_peak(names: int) -> int:
    text = f"from {'m' * names * 4} import {', '.join(f'n{number}' for number in range(names))}\ntry:\n    a()\nexcept n1:\n    pass\n"
    tracemalloc.start()
    try:
        python.typed_passes(text)
        return tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


def test_many_names_of_a_long_module_take_linear_memory():
    assert memory_peak(200 * GROWTH) < SLOWDOWN_LIMIT * GROWTH * memory_peak(200)
