import copy
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / ".github" / "update" / "notices.py"
SPEC = importlib.util.spec_from_file_location("update_notices", SCRIPT)
notices = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(notices)

LOCK = json.loads((ROOT / "flake.lock").read_text(encoding="utf-8"))
TEMPLATE = ROOT / "service" / "web" / "quality_web" / "templates" / "notices.html.j2"
NAMES = ("nixpkgs", "nixpkgs-stable")
CURRENT = {LOCK["nodes"][name]["locked"]["rev"] for name in NAMES}
MOVED = dict(zip(NAMES, [revision for revision in (digit * 40 for digit in "1234") if revision not in CURRENT]))


def updated(lock: dict, revisions: dict) -> dict:
    lock = copy.deepcopy(lock)
    for name, revision in revisions.items():
        lock["nodes"][name]["locked"]["rev"] = revision
    return lock


def root_revisions(lock: dict) -> set:
    nodes = lock["nodes"]
    return {nodes[name]["locked"]["rev"] for name in nodes["root"]["inputs"].values() if "rev" in nodes[name]["locked"]}


def run(tmp_path: Path, before: dict, after: dict) -> str:
    paths = [tmp_path / "before.lock", tmp_path / "after.lock", tmp_path / "notices.html.j2"]
    paths[0].write_text(json.dumps(before), encoding="utf-8")
    paths[1].write_text(json.dumps(after), encoding="utf-8")
    paths[2].write_text(TEMPLATE.read_text(encoding="utf-8"), encoding="utf-8")
    assert notices.main([str(path) for path in paths]) == 0
    return paths[2].read_text(encoding="utf-8")


def test_the_page_names_every_root_revision_of_the_updated_lock(tmp_path):
    after = updated(LOCK, MOVED)
    page = run(tmp_path, LOCK, after)
    assert all(revision in page for revision in root_revisions(after))
    assert not any(LOCK["nodes"][name]["locked"]["rev"] in page for name in MOVED)


def test_an_update_that_moves_nothing_leaves_the_page_as_it_is(tmp_path):
    assert run(tmp_path, LOCK, LOCK) == TEMPLATE.read_text(encoding="utf-8")


def test_a_node_the_update_drops_keeps_its_revision_on_the_page():
    before = {"nodes": {"a": {"locked": {"rev": "1" * 40}}, "b": {"locked": {"rev": "2" * 40}}}}
    after = {"nodes": {"a": {"locked": {"rev": "3" * 40}}}}
    page = f"a {'1' * 40} b {'2' * 40}"
    assert notices.moved(page, notices.revisions(before), notices.revisions(after)) == f"a {'3' * 40} b {'2' * 40}"


def test_a_wrong_argument_count_changes_nothing(capsys):
    assert notices.main(["one", "two"]) == 1
    assert "usage" in capsys.readouterr().err
