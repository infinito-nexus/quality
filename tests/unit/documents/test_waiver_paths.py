import subprocess
from pathlib import Path
from types import SimpleNamespace

from quality.adapters.builtin import folder_items, tree_children
from quality.ignorefile import parse
from quality.repo import IGNORE_FILE
from quality.ruledata import FOLDER_ITEMS
from tests.unit.deep.support import DATA

ROOT = Path(__file__).resolve().parents[3]


def test_a_waiver_on_the_items_of_a_folder_hides_no_other_full_folder():
    rule = DATA.runner_rule(FOLDER_ITEMS)
    listing = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    children = tree_children(SimpleNamespace(files=listing.rstrip("\0").split("\0"), unchecked=[], irregular=[]))
    full = {hit.path for hit in folder_items(rule, children, list(children))}
    for entry in parse((ROOT / IGNORE_FILE).read_bytes(), DATA):
        if entry.rule == rule.id:
            assert {folder for folder in full if entry.covers(rule.id, folder)} == {path.strip("/") for path in entry.paths if not path.startswith("!")}
