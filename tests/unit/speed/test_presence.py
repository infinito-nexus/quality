from quality.adapters import presenceline
from quality.adapters.presenceline import presence_assertion
from tests.unit.deep.support import bound_of, snapshot_of
from tests.unit.speed.support import called_with

RULE = "test.presence-assertion"
HEAD = "import subprocess\nfrom pathlib import Path\n\n\n"
PRESENCE = "def test_named():\n    subprocess.run(['build'], check=True)\n    assert 'become' in Path('role.yml').read_text()\n\n\n"
CLEAN = "def test_sum():\n    assert 1 + 1 == 2\n\n\n"


def reported(root, files: dict) -> list:
    hits = presence_assertion(bound_of(RULE, "builtin", dict.fromkeys(files, "python")), snapshot_of(root, files))
    return [(hit.path, hit.line) for hit in hits]


def test_exclusions_are_read_only_for_a_test_with_a_presence_line(tmp_path, monkeypatch):
    read = called_with(monkeypatch, presenceline, "generated_lines")
    assert reported(tmp_path, {"tests/test_a.py": HEAD + CLEAN + PRESENCE}) == [("tests/test_a.py", 11)]
    assert [function.name for function in read] == ["test_named"]
