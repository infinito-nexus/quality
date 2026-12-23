import copy
import importlib.util
import json
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / ".github" / "update" / "notices.py"
SPEC = importlib.util.spec_from_file_location("update_notices", SCRIPT)
notices = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(notices)

LOCK = json.loads((ROOT / "flake.lock").read_text(encoding="utf-8"))
TEMPLATE = ROOT / "service" / "web" / "quality_web" / "templates" / "notices.html.j2"
NAMES = ("nixpkgs", "nixpkgs-stable")
CURRENT = {LOCK["nodes"][name]["locked"]["rev"] for name in NAMES}
PAGE = TEMPLATE.read_text(encoding="utf-8")
CELLS = notices.cells(PAGE)
BASH = "<tr><td><code>bash</code></td><td>"
needs_nix = pytest.mark.skipif(shutil.which("nix") is None, reason="needs nix")
MOVED = dict(zip(NAMES, [revision for revision in (digit * 40 for digit in "1234") if revision not in CURRENT]))


def updated(lock: dict, revisions: dict) -> dict:
    lock = copy.deepcopy(lock)
    for name, revision in revisions.items():
        lock["nodes"][name]["locked"]["rev"] = revision
    return lock


@pytest.fixture
def update(tmp_path, monkeypatch):
    """
    Returns:
        A function from the locks before and after an update and the licences
        the nixpkgs revision after it declares otherwise than the page, by
        attribute, to notices.main()'s exit code and the page it left.
    """

    def run(before: dict, after: dict, relicensed: dict) -> tuple:
        licences = {notices.revisions(before)["nixpkgs"]: CELLS} | {notices.revisions(after)["nixpkgs"]: CELLS | relicensed}

        def declared(flake: Path, names: list) -> dict:
            locked = notices.revisions(json.loads((flake / "flake.lock").read_text(encoding="utf-8")))["nixpkgs"]
            return {name: licences[locked][name] for name in names}

        monkeypatch.setattr(notices, "declared", declared)
        paths = [tmp_path / "before.lock", tmp_path / "flake.lock", tmp_path / "notices.html.j2"]
        for path, text in zip(paths, (json.dumps(before), json.dumps(after), PAGE), strict=True):
            path.write_text(text, encoding="utf-8")
        return notices.main([str(path) for path in paths]), paths[2].read_text(encoding="utf-8")

    return run


def test_a_licence_the_moved_revision_changed_stops_the_update_and_is_named(update, capsys):
    code, page = update(LOCK, updated(LOCK, MOVED), {"bash": "MIT", "squid": "BUSL-1.1"})
    assert (code, page) == (1, PAGE)
    lines = capsys.readouterr().err.splitlines()
    assert [line.partition(":")[2].partition(":")[0] for line in lines] == [
        f" the licence of bash changed from {CELLS['bash']} to MIT",
        f" the licence of squid changed from {CELLS['squid']} to BUSL-1.1",
    ]


def test_an_update_that_changes_no_licence_keeps_every_cell(update):
    code, page = update(LOCK, updated(LOCK, MOVED), {})
    assert (code, notices.cells(page)) == (0, CELLS)
    assert page != PAGE


@pytest.fixture
def refused(tmp_path, capsys):
    """
    Returns:
        A function from a notices page to what notices.main() says when it
        stops the update over it at the locked revisions, empty when it
        does not.
    """

    def run(page: str) -> str:
        copied = tmp_path / "notices.html.j2"
        copied.write_text(page, encoding="utf-8")
        code = notices.main([str(ROOT / "flake.lock"), str(ROOT / "flake.lock"), str(copied)])
        said = capsys.readouterr().err
        assert code == bool(said)
        return said

    return run


@needs_nix
@pytest.mark.parametrize("bash", [CELLS["bash"], "BUSL-1.1"], ids=["kept", "relicensed"])
def test_the_lock_after_the_update_decides_the_licence(tmp_path, capsys, bash):
    shutil.copyfile(ROOT / "tests" / "unit" / "fixtures" / "licences.nix", tmp_path / "flake.nix")
    for revision, licences in (("before", CELLS), ("after", CELLS | {"bash": bash})):
        (tmp_path / revision).mkdir()
        for name, licence in licences.items():
            (tmp_path / revision / name).write_text(licence, encoding="utf-8")
        node = {"flake": False, "locked": {"path": f"./{revision}", "type": "path"}, "original": {"path": "./before", "type": "path"}, "parent": []}
        lock = {"nodes": {"nixpkgs": node, "root": {"inputs": {"nixpkgs": "nixpkgs"}}}, "root": "root", "version": LOCK["version"]}
        (tmp_path / "flake.lock").write_text(json.dumps(lock), encoding="utf-8")
    page = tmp_path / "notices.html.j2"
    page.write_text(PAGE, encoding="utf-8")
    changed = bash != CELLS["bash"]
    assert notices.main([str(ROOT / "flake.lock"), str(tmp_path / "flake.lock"), str(page)]) == changed
    assert (f"the licence of bash changed from {CELLS['bash']} to {bash}:" in capsys.readouterr().err) == changed


@needs_nix
def test_every_licence_of_the_page_is_the_one_its_locked_revision_declares(refused):
    assert not refused(PAGE)


@needs_nix
@pytest.mark.parametrize("name", ["ripgrep", "semgrep", "python3Packages.scancode-toolkit", "import-linter"])
def test_a_cell_its_locked_revision_does_not_declare_is_named(refused, name):
    cell = f"<td><code>{name}</code></td><td>"
    stale = PAGE.replace(f"{cell}{CELLS[name]}<", f"{cell}BUSL-1.1<")
    assert f"the licence of {name} changed from BUSL-1.1 to {CELLS[name]}:" in refused(stale)


@needs_nix
def test_a_package_the_locked_revision_no_longer_has_stops_the_update(refused):
    assert "bash-renamed-away" in refused(PAGE.replace("<code>bash</code>", "<code>bash-renamed-away</code>"))


@pytest.mark.parametrize("joint", ["</tr>", "</tr></tbody><tbody>"], ids=["one-line", "second-body"])
def test_a_row_is_read_wherever_the_table_holds_it(joint):
    start, _, rest = PAGE.partition(f"{BASH}")
    assert notices.cells(f"{start.rstrip().removesuffix('</tr>')}{joint}{BASH}{rest}") == CELLS


@pytest.mark.parametrize(
    "page",
    [PAGE.replace('<table id="nix">', "<table>"), PAGE.replace(f"<td>{CELLS['bash']}</td>", "<td></td>"), PAGE.replace(BASH, f"{BASH}BUSL-1.1</td></tr>{BASH}")],
    ids=["no-table", "empty-cell", "repeated"],
)
def test_a_page_whose_table_cannot_be_read_stops_the_update(refused, page):
    assert "row without an attribute and a licence" in refused(page)


def test_the_page_moves_every_revision_with_its_lock_and_nothing_else(update):
    there = updated(LOCK, MOVED)
    code, page = update(LOCK, there, {})
    assert (code, notices.moved(page, notices.revisions(there), notices.revisions(LOCK))) == (0, PAGE)
    assert notices.moved(page, notices.revisions(LOCK), notices.revisions(there)) == page != PAGE
    assert update(LOCK, LOCK, {}) == (0, PAGE)


def test_every_moved_node_moves_on_the_page_and_a_dropped_one_keeps_its_revision():
    before = {name: digit * 40 for name, digit in (("a", "1"), ("b", "2"), ("c-d", "3"))}
    after = {"a": "4" * 40, "c-d": "5" * 40}
    locks = [{"nodes": {name: {"locked": {"rev": revision}} for name, revision in side.items()}} for side in (before, after)]
    page = "a {a} b {b} c {c-d}"
    assert notices.moved(page.format(**before), *map(notices.revisions, locks)) == page.format(**before | after)


def test_a_wrong_argument_count_changes_nothing(capsys):
    assert notices.main(["one", "two"]) == 1
    assert "usage" in capsys.readouterr().err
