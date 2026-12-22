import ast
from pathlib import Path

import pytest

from quality import pysource
from quality.adapters.pymodules import Index
from quality.adapters.ruff import imports_of
from quality.adapters.uxrules import vague_messages
from quality.embedded.program import python_bodies
from quality.generic.python import parsed
from tests.unit.deep.support import snapshot_of
from tests.unit.speed.support import called_with

FIXTURES = Path(__file__).parent / "fixtures"
PLAIN = (FIXTURES / "plain.txt").read_bytes()
LATIN = (FIXTURES / "latin.txt").read_bytes()


@pytest.fixture
def parses(monkeypatch):
    monkeypatch.setattr(pysource, "TREES", pysource.Trees())
    return called_with(monkeypatch, ast, "parse")


def test_every_rule_reads_one_tree_per_content(tmp_path, parses):
    text = PLAIN.decode("utf-8")
    snapshot = snapshot_of(tmp_path, {"cli.py": text, "copy.py": text, "other.py": text + "\n"})
    index = Index(snapshot)
    assert [index.module(path) is not None for path in ("cli.py", "copy.py", "other.py")] == [True, True, True]
    assert len(python_bodies(snapshot.text("cli.py"))) == 1
    assert vague_messages(text) == [7, 8]
    assert imports_of(PLAIN) == {"subprocess", "sys"}
    assert parsed(text) is not None
    assert parses == [text, text + "\n"]


@pytest.mark.parametrize("data", [PLAIN, LATIN, b"\xef\xbb\xbf" + PLAIN], ids=["utf-8", "latin-1", "bom"])
def test_the_shared_tree_is_the_one_of_the_same_bytes(data):
    assert ast.dump(pysource.tree_of(data), include_attributes=True) == ast.dump(ast.parse(data), include_attributes=True)


def test_text_and_bytes_that_read_differently_keep_their_own_tree(parses):
    text = LATIN.decode("latin-1")
    assert pysource.tree_of(LATIN).body[0].value.value == "größer"
    assert pysource.tree_of(text.encode("utf-8")).body[0].value.value != pysource.tree_of(text).body[0].value.value
    assert len(parses) == 3


def test_the_kept_trees_stay_within_their_length_and_never_push_each_other_out(parses, monkeypatch):
    first, second, small = "a = 1  # first\n", "b = 2  # second\n", "c\n"
    monkeypatch.setattr(pysource, "KEPT_LENGTH", len(first) + len(small))
    for _rule in range(2):
        for source in (first, second, small):
            assert len(pysource.tree_of(source).body) == 1
    assert parses == [first, second, small, second]


def test_a_broken_file_raises_for_each_caller():
    for _ in range(2):
        with pytest.raises(SyntaxError):
            pysource.tree_of(b"def f(:\n")
    assert python_bodies(b"def f(:\n") == []
