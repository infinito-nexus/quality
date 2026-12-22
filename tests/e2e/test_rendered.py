import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.e2e.support import ROOT

CHECK = ROOT / "service" / "rendered" / "check.py"
SCORE = ROOT / "skills" / "kvb-quality-score" / "scripts" / "score.py"
PAGES = Path(__file__).with_name("pages")
PNG = b"\x89PNG\r\n\x1a\n"
NAME = ' aria-label="Delete the chosen files" title="Delete the chosen files"'
OTHER_VALUES = "--fix 95 --break 2 --efficiency - --speed - --security 100 --critical 0 --legal 100 --legal-blockers 0 --architecture 100".split()


def edited(folder: Path, name: str, old: str, new: str) -> None:
    text = (folder / name).read_text(encoding="utf-8")
    assert old in text
    (folder / name).write_text(text.replace(old, new), encoding="utf-8")


@pytest.fixture
def sides(tmp_path) -> tuple:
    """
    Returns:
        The folder of the sample page as it is, and the one where the button
        lost its name and the toolbar its common height.
    """
    clean, faulty = tmp_path / "clean", tmp_path / "faulty"
    shutil.copytree(PAGES, clean)
    shutil.copytree(PAGES, faulty)
    edited(faulty, "files.html", NAME, "")
    edited(faulty, "files.css", "button:hover {", "button {\n  height: calc(1.5 * var(--control-h));\n}\n\nbutton:hover {")
    return clean, faulty


def checked(*argv: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(CHECK), *argv], capture_output=True, text=True, check=False)


def rendered(before: Path, after: Path, out: Path) -> tuple:
    result = checked("--before", str(before), "--after", str(after), "--out", str(out))
    assert result.returncode in (0, 1), result.stderr
    return result.returncode, json.loads((out / "report.json").read_text(encoding="utf-8"))


def test_the_uneven_toolbar_and_the_nameless_button_are_found(sides, tmp_path):
    clean, faulty = sides
    code, report = rendered(clean, faulty, tmp_path / "out")
    assert code == 1
    assert [(item["rule"], item["new"]) for item in report["findings"]] == [("axe.button-name", True), ("layout.uneven-toolbar", True)]
    assert report["ux"] == 65
    assert report["refused"] == {}


def test_the_corrected_page_is_clean_and_lies_beside_the_faulty_one(sides, tmp_path):
    clean, faulty = sides
    out = tmp_path / "out"
    code, report = rendered(faulty, clean, out)
    assert (code, report["ux"], report["findings"]) == (0, 100, [])
    pictures = [(out / "files" / f"{side}.png").read_bytes() for side in ("before", "after")]
    assert [picture[: len(PNG)] for picture in pictures] == [PNG, PNG]
    assert pictures[0] != pictures[1]
    layouts = [json.loads((out / "files" / f"{side}.layout.json").read_text(encoding="utf-8")) for side in ("before", "after")]
    assert [bar["uneven"] for layout in layouts for bar in layout["toolbars"]] == [True, False]
    violated = [json.loads((out / "files" / f"{side}.axe.json").read_text(encoding="utf-8"))["violations"] for side in ("before", "after")]
    assert [[item["id"] for item in side] for side in violated] == [["button-name"], []]


def test_an_old_fault_still_lowers_the_value_and_is_marked_as_old(sides, tmp_path):
    _clean, faulty = sides
    _code, report = rendered(faulty, faulty, tmp_path / "out")
    assert (report["ux"], [item["new"] for item in report["findings"]]) == (65, [False, False])


def test_elements_that_lie_on_each_other_are_found(sides, tmp_path):
    clean, _faulty = sides
    covered = tmp_path / "covered"
    shutil.copytree(clean, covered)
    edited(covered, "files.css", "[role=\"toolbar\"] {", "table {\n  margin-top: calc(-4 * var(--gap));\n}\n\n[role=\"toolbar\"] {")
    code, report = rendered(clean, covered, tmp_path / "out")
    assert code == 1
    assert {item["rule"] for item in report["findings"]} == {"layout.overlap"}


def test_a_page_reaches_no_other_host_and_no_file_beside_its_folder(sides, tmp_path):
    clean, _faulty = sides
    (tmp_path / "secret.css").write_text("body { color: red; }\n", encoding="utf-8")
    edited(clean, "files.html", '<link rel="stylesheet" href="/files.css">', '<link rel="stylesheet" href="/files.css"><link rel="stylesheet" href="/%2e%2e/secret.css"><img alt="" src="https://example.org/logo.png">')
    _code, report = rendered(clean, clean, tmp_path / "out")
    assert len(report["refused"]["files.html"]) == 2


def test_the_value_shows_in_the_release_score(sides, tmp_path):
    clean, faulty = sides
    _code, report = rendered(clean, faulty, tmp_path / "out")
    scored = subprocess.run([sys.executable, str(SCORE), *OTHER_VALUES, "--ux", str(report["ux"])], capture_output=True, text=True, check=False)
    assert "✨ UX: 65 %" in scored.stdout.splitlines()


@pytest.mark.parametrize("missing", ["pages", "axe", "fresh"])
def test_a_wrong_call_names_the_next_step(sides, tmp_path, monkeypatch, missing: str):
    clean, _faulty = sides
    out, after = tmp_path / "out", clean
    if missing == "pages":
        after = tmp_path / "empty"
        after.mkdir()
    if missing == "axe":
        monkeypatch.delenv("QUALITY_AXE")
    if missing == "fresh":
        out.mkdir()
    result = checked("--after", str(after), "--out", str(out))
    assert (result.returncode, result.stdout) == (2, "")
    assert not (out / "report.json").exists()
