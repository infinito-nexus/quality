import ast
import gc

import pytest

from quality import QualityError
from quality.adapters import valuepinning
from quality.adapters.presenceflow import generated_lines
from quality.adapters.presenceline import form_lines, presence_assertion
from quality.adapters.pymodules import Index, uncollected
from quality.adapters.textpresence import text_presence
from quality.adapters.valuepinning import value_pinning
from tests.unit.deep.support import bound_of, snapshot_of
from tests.unit.speed.support import called_with
from tests.unit.support import Files

RULES = {"test.text-presence": text_presence, "test.presence-assertion": presence_assertion, "test.value-pinning": value_pinning}
SIZE = 12
READ = "from pathlib import Path\n\n\n"
MODULE = f"{READ}def test_a():\n    text = Path('a.txt').read_text()\n    assert 'a' in text\n    kept = 'a'\n    assert text == kept\n"


def passes(call) -> int:
    """
    Args:
        call: Function to run.

    Returns:
        How often the cycle collector set out while it ran.
    """
    started = []

    def note(phase: str, _info: dict) -> None:
        if phase == "start":
            started.append(phase)

    gc.callbacks.append(note)
    try:
        call()
    finally:
        gc.callbacks.remove(note)
    return len(started)


def over(root, rule: str, size: int):
    """
    Args:
        root: Folder of the snapshot.
        rule: One of RULES.
        size: Number of test files.

    Returns:
        A function that runs the rule over that many files.
    """
    files = {f"tests/test_{number}.py": MODULE for number in range(size)}
    item = bound_of(rule, "builtin", dict.fromkeys(files, "python"))
    snapshot = snapshot_of(root / str(size), files)
    return lambda: RULES[rule](item, snapshot)


@pytest.mark.parametrize("rule", RULES)
def test_no_pass_of_the_collector_walks_the_kept_trees(tmp_path, rule):
    run = over(tmp_path, rule, 100)
    assert passes(run) == 0
    assert gc.isenabled()


def test_the_collector_is_on_again_after_an_error_and_stays_off_where_it_was():
    with pytest.raises(QualityError), uncollected():
        raise QualityError("too deep")
    assert gc.isenabled()
    with uncollected():
        with uncollected():
            pass
        assert not gc.isenabled()


@pytest.mark.parametrize("rule", RULES)
def test_twice_the_test_files_cost_at_most_twice_the_visited_nodes(tmp_path, monkeypatch, rule):
    small, large = over(tmp_path, rule, SIZE), over(tmp_path, rule, 2 * SIZE)
    visited = called_with(monkeypatch, ast, "iter_child_nodes")
    small()
    once = len(visited)
    large()
    assert 0 < len(visited) - once <= 2 * once


def function_of(text: str):
    return ast.parse(text).body[-1]


def test_only_an_equality_with_repository_data_asks_what_the_test_binds(monkeypatch):
    literals = called_with(monkeypatch, valuepinning, "local_literals")
    bound = called_with(monkeypatch, valuepinning, "bindings")
    plain = "def test_{}():\n    a = 1\n    assert a in (1, 2)\n\n\n"
    files = {"tests/test_a.py": READ + "".join(map(plain.format, range(SIZE))) + MODULE.removeprefix(READ)}
    assert valuepinning.Pins(Index(Files(files))).flagged("tests/test_a.py") == [4 + 5 * SIZE]
    assert ([node.name for node in literals], [node.name for node in bound]) == (["test_a"], ["test_a"])


def test_a_test_that_writes_no_file_is_not_turned_back_into_text(monkeypatch):
    function = function_of("def test_a():\n" + "    a = [1, 2]\n" * SIZE + "    assert 'a' in text\n")
    texts = called_with(monkeypatch, ast, "unparse")
    assert (generated_lines(function), len(texts)) == (set(), 0)


def test_a_test_without_a_regex_is_walked_twice_for_its_forms(monkeypatch):
    function = function_of("def test_a():\n" + "    a = [1, 2]\n" * SIZE)
    nodes = len(list(ast.walk(function)))
    visited = called_with(monkeypatch, ast, "iter_child_nodes")
    assert form_lines(function) == set()
    assert len(visited) == 2 * nodes
