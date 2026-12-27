import json
import re
import tracemalloc
from pathlib import Path
from types import SimpleNamespace

import pytest

from quality.adapters import ruff, shellcheck
from quality.generic import reexports
from tests.unit.timing import SLOWDOWN_LIMIT, slowdowns

RULE = SimpleNamespace(id="fixture", file_level=False)
COMMAND = SimpleNamespace(bound=[SimpleNamespace(binding=SimpleNamespace(rule=RULE))])


class Files:
    def __init__(self, contents: dict):
        self.files = contents
        self.links = set()
        self.split = {path: text.split("\n") for path, text in contents.items()}

    def data(self, path: str) -> bytes:
        return self.files[path].encode()

    def lines(self, path: str) -> list:
        return self.split[path]

    def paths(self) -> list:
        return sorted(self.files)

    def export(self, paths: list) -> None:
        assert set(paths) <= self.files.keys()

    def source_key(self, path: str, row: int) -> str:
        return re.sub(r"\s+", "", self.split[path][row - 1])


def comment(code: int, line: int, message: str) -> dict:
    return {"file": "run.sh", "line": line, "column": 1, "code": code, "message": message}


def sourcing(size: int) -> tuple:
    """
    Args:
        size: Number of functions the script defines, of files it sources and
            of lines the first of them holds.

    Returns:
        The output of shellcheck and the files, every second function used by
        the first sourced file.
    """
    contents = {f"lib_{row}.sh": "echo\n" for row in range(1, size)}
    contents["run.sh"] = "".join(f"fake_{row}() {{ :; }}\n" for row in range(size))
    contents["lib_0.sh"] = "".join(f"  fake_{row * 2} \"$@\"   \n" for row in range(size))
    notice = "Not following: ./lib_{}.sh was not specified as input (see shellcheck -x)."
    found = [comment(1091, 1, notice.format(row)) for row in range(size)]
    found += [comment(2329, row + 1, "This function is never invoked.") for row in range(size)]
    return json.dumps({"comments": found}).encode(), Files(contents)


def quoting(texts: list) -> tuple:
    """
    Args:
        texts: Single-quoted texts, one per line of a script.

    Returns:
        The output of shellcheck and the script, whose last line holds its
        only `$(`.
    """
    found = [
        comment(2016, row, "Expressions don't expand in single quotes.") | {"endLine": row, "endColumn": len(text) + 1}
        for row, text in enumerate(texts, 1)
    ]
    return json.dumps({"comments": found}).encode(), Files({"run.sh": "\n".join([*texts, "$(id)"])})


def test_unused_names_beside_a_sourced_script_are_judged_in_linear_time():
    assert len(shellcheck.parse(sourcing(10)[0], COMMAND, sourcing(10)[1])) == 5
    assert min(slowdowns(lambda built: shellcheck.parse(built[0], COMMAND, built[1]), 1500, sourcing)) < SLOWDOWN_LIMIT


@pytest.mark.parametrize(
    ("size", "texts"),
    [
        (1500, lambda size: ["'a `name`'", "'to $name'"] * size),
        (20000, lambda size: ["'$name" + "[" + " " * size + "x'"]),
        (20000, lambda size: ["'$name" + "[ ! " * size + "x'"]),
        (20000, lambda size: ["'$name" + '[ "' * size + "x'"]),
        (20000, lambda size: ["'$name" + '[ "a"' + " " * size + "x'"]),
        (20000, lambda size: ["'$name" + "[ -f $a " * size + "x'"]),
        (20000, lambda size: ["'if $name" + "; " * size + "x'"]),
    ],
    ids=["many", "blanks", "brackets", "quotes", "operands", "tests", "statements"],
)
def test_single_quoted_texts_are_judged_in_linear_time(size, texts):
    assert len(shellcheck.parse(quoting(texts(1))[0], COMMAND, quoting(texts(1))[1])) == 1
    slower = slowdowns(lambda built: shellcheck.parse(built[0], COMMAND, built[1]), size, lambda length: quoting(texts(length)))
    assert min(slower) < SLOWDOWN_LIMIT


def passing_on(size: int) -> tuple:
    """
    Args:
        size: Number of names one module imports and never uses, and of files
            that import one of them each from there.

    Returns:
        The violations of ruff and the files.
    """
    contents = {f"pkg/user_{row}.py": f"from pkg.names import (  # note\n    name_{row},\n)\n" for row in range(size)}
    lines = [f"from far import name_{row}" for row in range(size)]
    contents["pkg/names.py"] = "\n".join(lines)
    found = [
        {"code": "F401", "filename": "/root/pkg/names.py", "end_location": {"row": row, "column": len(line) + 1}}
        for row, line in enumerate(lines, 1)
    ]
    files = Files(contents)
    files.root = Path("/root")
    return found, files


def test_reexported_names_are_found_in_linear_time():
    assert ruff.reexported(*passing_on(10)) == []
    assert min(slowdowns(lambda built: ruff.reexported(*built), 200, passing_on)) < SLOWDOWN_LIMIT


@pytest.mark.parametrize(
    "build",
    [
        lambda size: "from " + "." * size,
        lambda size: "from a import (" * size,
        lambda size: "from a import b, \\\n" * size,
        lambda size: " " * size + "from",
        lambda size: "from" + " " * size + "a" * size,
    ],
    ids=["dots", "parentheses", "continuations", "blanks", "words"],
)
def test_an_import_that_never_ends_is_read_in_linear_time(build):
    assert min(slowdowns(reexports.named_imports, 20000, lambda size: build(size).encode())) < SLOWDOWN_LIMIT


@pytest.mark.parametrize(
    "build",
    [
        lambda size: "(a=" * size,
        lambda size: "(a=\"" * size,
        lambda size: "a=b " * size,
        lambda size: "{ a=" * size,
        lambda size: "if " * size,
        lambda size: "((a" * size,
        lambda size: "local a=$a " * size,
        lambda size: "}\n" * size,
        lambda size: "f" * size + ";" + " " * size + "#",
        lambda size: "cat <<a\n" * size,
        lambda size: "case a in a" + "|a" * size,
        lambda size: "in a |" * size,
        lambda size: "a=(b " * size,
    ],
    ids=["assignments", "quotes", "environment", "groups", "keywords", "arithmetic", "locals", "ends", "words", "heredocs", "labels", "cases", "arrays"],
)
def test_the_names_a_script_uses_are_read_in_linear_time(build):
    assert min(slowdowns(shellcheck.used_names, 20000, build)) < SLOWDOWN_LIMIT


@pytest.mark.parametrize("piece", ["a=", "a[", "a ", "read ", "getopts \"", "printf -v ", "((a", "\\\n", "\"", "{ "])
def test_the_names_a_script_knows_are_read_in_linear_time(piece):
    assert min(slowdowns(shellcheck.known_names, 20000, lambda size: piece * size)) < SLOWDOWN_LIMIT


def chained(size: int) -> tuple:
    """
    Args:
        size: Number of scripts, each sourcing the next one.

    Returns:
        The output of shellcheck and the files; the last script sets the
        first of the names the first script reads.
    """
    contents = {f"lib_{row}.sh": f"then . ./lib_{row + 1}.sh\n" for row in range(size)}
    contents |= {"run.sh": "source ./lib_0.sh\n", f"lib_{size}.sh": ". ./run.sh\nname_0=1\n"}
    found = [comment(2154, 1, f"name_{row} is referenced but not assigned.") for row in range(size)]
    return json.dumps({"comments": found}).encode(), Files(contents)


def test_names_set_along_a_ring_of_sourced_scripts_are_judged_in_linear_time():
    assert len(shellcheck.parse(chained(10)[0], COMMAND, chained(10)[1])) == 9
    assert min(slowdowns(lambda built: shellcheck.parse(built[0], COMMAND, built[1]), 1500, chained)) < SLOWDOWN_LIMIT


@pytest.mark.parametrize(
    ("script", "called"),
    [
        ("{ fetch; }", True),
        ("ready && {\n  fetch\n}", True),
        ("curl -w %{fetch}", False),
        ("awk '{fetch $1}'", False),
        ("awk '{ fetch $1 }'", False),
        ("docker ps --format '{{fetch}}'", False),
        ("trap '{ fetch; exit 1; }' INT", True),
        ('bash -c "{ fetch; }"', True),
        ("find . -exec sh -c '{ fetch; }' ';'", True),
        ("trap 'fetch; exit 1' INT", True),
        ("trap 'rm work' EXIT", False),
        ("jq -c '{ fetch: .id }' x.json", False),
    ],
    ids=["group", "group-over-lines", "curl-variable", "awk-action", "awk-action-with-blanks", "go-template", "trap", "shell-string", "exec-string", "trap-without-a-group", "trap-of-another", "option-of-another-tool"],
)
def test_only_a_brace_before_a_blank_opens_a_group(script, called):
    assert ((shellcheck.UNUSED_FUNCTION, "fetch") in shellcheck.used_names(script)) is called


def test_an_import_deep_in_the_tree_is_resolved_in_linear_time():
    def deep(size: int) -> reexports.Modules:
        folder = "/".join(["a"] * 40)
        return reexports.Modules(Files({f"{folder}/m{row}.py": f"from a.b{row} import c\n" for row in range(size)}))

    assert min(slowdowns(reexports.Modules.passed_on, 200, deep)) < SLOWDOWN_LIMIT


def test_a_file_on_each_level_of_a_deep_tree_needs_no_memory_for_all_of_them():
    levels = ["/".join(["a"] * depth) for depth in range(1, 401)]
    files = Files({f"{folder}/m.py": "from b import c\n" for folder in levels})
    tracemalloc.start()
    try:
        reexports.Modules(files).passed_on()
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 20 * sum(map(len, files.files))
