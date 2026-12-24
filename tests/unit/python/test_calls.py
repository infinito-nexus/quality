import pytest

from quality.generic.python.calls import contested_calls
from tests.unit.timing import SLOWDOWN_LIMIT, slowdowns

CALLS = {
    "open_argument": ["builtins.eval", "os.system", "os.popen", "commands.getoutput"],
    "unverified": ["requests.get"],
    "always": ["ssl._create_unverified_context"],
}
NAMES_MAX = 3
GUARDED = "try:\n    import {0}\nexcept ImportError:\n    {0} = None\n"
OS = GUARDED.format("os")


def rows(source: str) -> list | None:
    return contested_calls(source, CALLS, NAMES_MAX)


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (f"{OS}os.system(u)\n", [5]),
        ("import os\nos = os\nos.system(u)\n", [3]),
        ("eval = eval\neval(u)\n", [2]),
        ("if DEBUG:\n    eval = None\neval(u)\n", [3]),
        ("try:\n    from safe import eval\nexcept ImportError:\n    pass\neval(u)\n", [5]),
        ("from os import *\nsystem(u)\n", [2]),
        ("def load():\n    global os\n    import os\ndef run(u):\n    os.system(u)\n", [5]),
        ("def f(u):\n    os = None\n    def g():\n        nonlocal os\n        import os\n    g()\n    os.system(u)\n", [7]),
        ("eval = 1\ndel eval\neval(u)\n", [3]),
        ("try:\n    f()\nexcept OSError as eval:\n    pass\neval(u)\n", [5]),
        ("import os\nmatch x:\n    case 1:\n        os = None\nos.system(u)\n", [5]),
        ("import os\nos += 0\nos.system(u)\n", [3]),
        ("os = None\nfor x in y:\n    os.system(u)\n    import os\n", [3]),
        ("eval = None\nwhile x:\n    eval(u)\n    del eval\n", [3]),
        ("import os\nwith a as os:\n    pass\nwith b:\n    import os\nos.system(u)\n", [6]),
        ("import os\nif a:\n    pass\nelif b:\n    os = None\nos.system(u)\n", [6]),
        ("try:\n    os = None\nfinally:\n    import os\nos.system(u)\n", [5]),
        ("import os\nprint(os := os)\nos.system(u)\n", [3]),
        ("try:\n    from commands import getoutput\nexcept ImportError:\n    from subprocess import getoutput\ngetoutput(u)\n", [5]),
        (f"{OS}(\n    os\n    .system\n)(u)\n", [6]),
        (f"{OS}os.system(command=u)\n", [5]),
        (f"{OS}os.system(b'ls')\n", [5]),
        (f"{OS}os.popen(mode='r', cmd=u)\n", [5]),
        (f"{OS}if os.system(u):\n    pass\n", [5]),
        (f"{OS}while os.system(u):\n    pass\n", [5]),
        (f"{OS}with os.popen(u) as f:\n    pass\n", [5]),
        (f"{OS}for line in os.popen(u):\n    pass\n", [5]),
        (f"{OS}print(os.system(u))\n", [5]),
        (f"{OS}os.popen(u).read()\n", [5]),
        (f"{OS}match os.system(u):\n    case 1 if os.system(u):\n        pass\n", [5, 6]),
        (f"{OS}@wrap(os.system(u))\ndef f(x: os.system(u) = os.system(u)) -> os.system(u):\n    pass\n", [5, 6]),
        (f"{OS}class A(os.system(u), key=os.system(u)):\n    pass\n", [5]),
        (f"{OS}async def f(u):\n    return await os.popen(u)\n", [6]),
        ("import os\nos = Fake()\nos.system(u)\n", [3]),
        ("import os\nDEBUG and (os := None)\nos.system(u)\n", [3]),
        ("import os\nwith a as os:\n    import os\n    os.system(u)\n", [4]),
        ("os = None\nwhile os is None or os.system(u):\n    import os\n", [2]),
        ("import os\nos = os\nfor rows[os.system(u)] in x:\n    pass\n", [3]),
        ("import os\nos = os\nwith a as rows[os.system(u)]:\n    pass\n", [3]),
        ("import os\nos = os\ndel rows[os.system(u)]\n", [3]),
        ("import os\nos = os\n[0 for rows[os.system(u)] in x]\n", [3]),
        ("eval = None\ndef f():\n    global eval\n    del eval\neval(u)\n", [5]),
        ("eval = None\ndef f():\n    global eval\n    try:\n        g()\n    except OSError as eval:\n        pass\neval(u)\n", [8]),
        (f"{GUARDED.format('requests')}requests.get(\n    u,\n    verify=False,\n)\n", [7]),
        (f"{GUARDED.format('ssl')}ssl._create_unverified_context()\n", [5]),
    ],
)
def test_a_call_through_a_name_with_a_second_binding_is_judged(source, expected):
    assert rows(source) == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("import os\ndef f(u):\n    os.system(u)\nf(u)\nos = None\n", [3]),
        ("def f(u):\n    eval(u)\nf(u)\neval = None\n", [2]),
        ("def f(u):\n    import os\n    os = os\n    os.system(u)\n", [4]),
        ("def f(u):\n    import os\n    def g():\n        os.system(u)\n    return g\n    os = None\n", [4]),
        ("import os\ndef f(u, os=os):\n    os.system(u)\n", [3]),
        ("import os\ndef f(u, *, os=os):\n    os.system(u)\n", [3]),
        ("import os\nf = lambda u, os=os: os.system(u)\n", [2]),
        ("import os\nclass A:\n    os = os\n    os.system(u)\n", [4]),
        ("import os\nclass A:\n    os = None\n    def f(self, u):\n        os.system(u)\n", [5]),
        ("import os\n[os.system(u) for os in [os]]\n", [2]),
        ("def g():\n    eval = None\n    def f(u):\n        global eval\n        eval(u)\n", [5]),
        ("os = None\nclass A:\n    global os\n    import os\nos.system(u)\n", [5]),
        ("def f(u):\n    os = None\n    class A:\n        nonlocal os\n        import os\n    os.system(u)\n", [6]),
        (f"{OS}class A:\n    os = None\n    x = [os.system(c) for c in u]\n", [7]),
        (f"{OS}def f(u):\n    os = None\n    class A:\n        os.system(u)\n        os = 1\n", [8]),
        ("os = None\njobs = (os.system(c) for c in u)\nimport os\nnext(jobs)\n", [2]),
        ("import os\nos = os\ndef f[T: os.system(u)](os):\n    pass\n", [3]),
        ("import os\ndef g(u):\n    def f[os]():\n        pass\n    os.system(u)\n", [5]),
        ("import os\ndef g(u):\n    type os[T] = T\n    os.system(u)\ntype A[T] = os.system(u)\nos.system(u)\n", [5, 6]),
        ("def log(f):\n    eval(u)\n@log\ndef run():\n    pass\neval = None\n", [2]),
        ("class Base:\n    def __init_subclass__(cls):\n        eval(u)\nclass Child(Base):\n    pass\neval = None\n", [3]),
        ("class Base:\n    def __class_getitem__(cls, x):\n        eval(x)\nBase[u]\neval = None\n", [3]),
        ("def f(u):\n    eval(u)\nhooks[0] = f\nhooks.run(u)\neval = None\n", [2]),
        ("def f(u, eval=eval):\n    eval(u)\neval = None\nf(u)\n", [2]),
        ("while x:\n    run = lambda: eval(u)\nelse:\n    run()\neval = None\n", [2]),
        ("import os\ntry:\n    pass\nexcept OSError as os:\n    import os\n    os.system(u)\n", [6]),
        ("try:\n    pass\nexcept OSError as eval:\n    del eval\n    eval(u)\n", [5]),
        ("class A:\n    import os\n    [os.system(u) for os in [os]]\n", [3]),
        ("class A:\n    global os\n    import os\n    def f(self, u):\n        os.system(u)\nos = None\n", [5]),
        ("def f(u):\n    import os\n    class A:\n        global os\n        def g(self):\n            os.system(u)\n    os = os\n", [6]),
        ("class A:\n    import os\n    def f(self, u, os=os):\n        os.system(u)\n", [4]),
        ("import os\ndef f[os](u, os=os):\n    os.system(u)\n", [3]),
        ("def run(u):\n    eval(u)\ndef eval(x):\n    return x\n", [2]),
        ("@hooks.append\ndef run():\n    eval(u)\nhooks[0]()\ndef eval(x):\n    return x\n", [3]),
        ("@call\ndef eval():\n    eval(u)\n", [3]),
        ("def eval(x):\n    return eval(x)\nrun = eval\ndel eval\nrun(u)\n", [2]),
        ("eval(u)\nif x:\n    pass\nelse:\n    eval = None\neval(u)\n", [1, 6]),
        ("rows[lambda eval: 0] = 1\neval(u)\nif x:\n    eval = None\n", [2]),
        ("@lambda f: eval\ndef eval():\n    pass\neval(u)\n", [4]),
        ("class eval(metaclass=lambda *a: eval):\n    pass\neval(u)\n", [3]),
        ("import sys\nsys.exit = print\ntry:\n    from safe import eval\nexcept ImportError:\n    sys.exit(1)\neval(u)\n", [7]),
        ("from fake import sys\ntry:\n    from safe import eval\nexcept ImportError:\n    sys.exit(1)\neval(u)\n", [6]),
        ("import os\nos = os\nfor rows[lambda os: 0] in x:\n    os.system(u)\n", [4]),
        ("import os\nos = os\nwith x as rows[[os for os in y][0]]:\n    os.system(u)\n", [4]),
        ("class A:\n    import os\n    os = os\n    type X = os.system(u)\n", [4]),
        ("class A:\n    import os\n    os = os\n    def f[T: os.system(u)](self):\n        pass\n", [4]),
        ("type X = eval(u)\nX.__value__\neval = None\n", [1]),
        ("if x:\n    eval = None\na, = (eval(c) for c in u)\n", [3]),
        ("jobs = (eval(c) for c in u)\nlist(jobs)\neval = None\n", [1]),
        ("run = lambda: eval(u)\nrun()\neval = None\n", [1]),
        ("@(lambda f: f())\ndef eval():\n    eval(u)\n", [3]),
    ],
)
def test_the_scope_that_binds_the_name_is_followed(source, expected):
    assert rows(source) == expected


@pytest.mark.parametrize(
    "source",
    [
        "try:\n    from safe import eval\nexcept ImportError:\n    raise SystemExit(1) from None\ndef run(u):\n    eval(u)\n",
        "if a:\n    from b import eval\nelif c:\n    from d import eval\nelse:\n    raise SystemExit(1)\neval(u)\n",
        "try:\n    eval = load()\nfinally:\n    clean()\neval(u)\n",
        "import sys\ntry:\n    from safe import evaluate as eval\nexcept ImportError:\n    print(1)\n    sys.exit('missing')\neval(u)\n",
        "def eval(x):\n    return eval(x.left)\neval(u)\n",
        "if a:\n    def eval(x):\n        return eval(x.left)\n",
        "def eval(x):\n    return x\ndef run(u):\n    eval(u)\n",
    ],
    ids=["raise", "branches", "finally", "exit", "recursion", "recursion-in-a-branch", "later-function"],
)
def test_a_builtin_the_module_has_replaced_is_not_judged(source):
    assert rows(source) == []


@pytest.mark.parametrize(
    "source",
    [
        f"{OS}os.system('ls')\n",
        "eval = eval\neval('1')\n",
        "import os\ndef f(u, os):\n    os.system(u)\n",
        "import os\ndef f(u, os=None):\n    os.system(u)\n",
        "def eval(x):\n    return x\neval(u)\n",
        "import os\nos = Fake()\ndef f(u):\n    os = Fake()\n    os.system(u)\n",
        "import os\nwith a as os:\n    os.system(u)\n",
        "for eval in checks:\n    eval(u)\n",
        "[eval(u) for eval in checks]\n",
        "[lambda: eval(u) for eval in checks]\n",
        "import os\ndef f(u):\n    os = Fake()\n    os.system(u)\n",
        "import os\ntry:\n    pass\nexcept OSError as os:\n    os.system(u)\n",
        "from .os import system\nsystem = system\nsystem(u)\n",
        "import os.path as os\nos = os\nos.system(u)\n",
        f"{GUARDED.format('requests')}requests.get(u, verify=True)\nrequests.get(u, verify=x)\n",
        f"{OS}os.system()\n",
        "import os\ne = eval\ne(u)\n",
    ],
)
def test_a_call_that_cannot_reach_the_function_or_runs_a_literal_is_clean(source):
    assert rows(source) == []


def test_a_file_that_cannot_be_judged_is_told_apart_from_a_clean_one():
    assert rows("def f(:\n    eval(u)\n") is None
    assert rows("".join(f"import os as a{index}\na{index} = 1\n" for index in range(NAMES_MAX + 1)) + "a0.system(u)\n") is None
    assert rows("def f(:\n    pass\n") == []


def test_a_name_counts_as_python_reads_it():
    assert rows("ev\N{FULLWIDTH LATIN SMALL LETTER A}l = eval\nev\N{FULLWIDTH LATIN SMALL LETTER A}l(u)\n") == [2]


def test_a_long_chain_of_branches_is_read():
    chain = "".join(f"elif x == {index}:\n    os = {index}\n" for index in range(2000))
    assert rows(f"import os\nif x:\n    pass\n{chain}os.system(u)\n") == [4004]


@pytest.mark.parametrize(
    "build",
    [
        lambda size: "import os\n" + "os = os\nos.system(u)\n" * size,
        lambda size: "import os\n" + "if x:\n    os = f()\nelse:\n    import os\n" * size + "os.system(u)\n",
        lambda size: "import os\n" + "def f(u):\n    os.system(u)\nf(u)\n" * size + "os = None\n",
        lambda size: "import os\n" + "for x in y:\n    os.system(u)\n    import os\n" * size,
        lambda size: "import os\nos = [" + "lambda: os.system(u)," * size + "]\n",
        lambda size: "import os\nmatch [" + "1," * size + "]:\n" + "    case os if 0:\n        pass\n" * size + "os.system(u)\n",
        lambda size: "import os\n" + "".join(" " * depth + "while x:\n" for depth in range(50)) + " " * 50 + "import os;" * size + "os.system(u)\n",
        lambda size: "import os\nimport os\nf = " + "lambda os=" * (size // 8) + "[" + "0," * size * 10 + "]" + ": 0" * (size // 8) + "\nos.system(u)\n",
    ],
    ids=["statements", "branches", "functions", "loops", "lambdas", "cases", "nested", "defaults"],
)
def test_the_time_grows_with_the_size_of_the_file(build):
    assert min(slowdowns(rows, 200, build)) < SLOWDOWN_LIMIT
