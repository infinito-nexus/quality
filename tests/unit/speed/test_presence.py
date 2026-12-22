from quality.adapters import presenceline, textpresence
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


def test_the_fixtures_of_a_module_are_looked_up_once(tmp_path, monkeypatch):
    lookups = called_with(monkeypatch, textpresence.Tests, "fixtures_of")
    files = {"tests/test_a.py": HEAD + CLEAN + PRESENCE, "tests/test_b.py": HEAD + PRESENCE + CLEAN}
    assert reported(tmp_path, files) == [("tests/test_a.py", 11), ("tests/test_b.py", 7)]
    assert len(lookups) == len(files)


def test_exclusions_are_read_only_for_a_test_with_a_presence_line(tmp_path, monkeypatch):
    read = called_with(monkeypatch, presenceline, "generated_lines")
    assert reported(tmp_path, {"tests/test_a.py": HEAD + CLEAN + PRESENCE}) == [("tests/test_a.py", 11)]
    assert [function.name for function in read] == ["test_named"]
