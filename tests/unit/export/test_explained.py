import shutil
from pathlib import Path

import pytest
import yaml

from quality import QualityError
from quality.export.explained import FILE, FOLDER, SKILLS, explanations, write
from quality.ruledata import load

ROOT = Path(__file__).resolve().parents[3]
RULE = {"id": "test.new", "severity": "low", "summary": "A new rule", "enforcer": "folder-items"}
TOLD = {"wants": "Each thing has one name.", "ends": "Choose a | b."}


@pytest.fixture
def rules(tmp_path):
    return Path(shutil.copytree(ROOT / "rules", tmp_path / "rules"))


def add_rule(rules: Path, told: dict | None) -> None:
    """
    Args:
        rules: Rule data that gets RULE.
        told: What explains it, None for nothing.
    """
    (rules / "new.yml").write_text(yaml.safe_dump([RULE]), encoding="utf-8")
    if told is not None:
        (rules / FOLDER / "new.yml").write_text(yaml.safe_dump({RULE["id"]: told}), encoding="utf-8")


def rows(text: str) -> dict:
    """
    Args:
        text: The file the skills ship.

    Returns:
        Each rule of its table to the other cells.
    """
    cells = [line.replace("\\|", "\0").strip("| ").split(" | ") for line in text.splitlines() if line.startswith("| `")]
    return {rule.strip("`"): [cell.replace("\0", "|") for cell in rest] for rule, *rest in cells}


@pytest.mark.parametrize("skill", SKILLS)
def test_the_shipped_file_explains_every_rule_of_the_catalogue(skill):
    shipped = (ROOT / "skills" / skill / FILE).read_text(encoding="utf-8")
    assert rows(shipped).keys() == {rule.id for rule in load(ROOT / "rules").rules}
    assert all(len(cells) == 4 and all(cells) for cells in rows(shipped).values())
    assert shipped == explanations(ROOT / "rules"), "run make explanations"


def test_a_new_rule_gets_its_line(rules):
    add_rule(rules, TOLD)
    assert rows(explanations(rules))[RULE["id"]] == [RULE["severity"], "no", *TOLD.values()]


def test_each_rule_that_may_name_a_weakness_is_private(rules):
    security = yaml.safe_load((rules / "security.yml").read_text(encoding="utf-8"))
    add_rule(rules, {**TOLD, "private": True})
    private = {rule for rule, cells in rows(explanations(rules)).items() if cells[1] == "yes"}
    assert {RULE["id"], *(rule["id"] for rule in security)} <= private


@pytest.mark.parametrize("told", [None, {"wants": "A text."}, {"ends": "A text."}, {"wants": "A text.", "ends": " "}, {"wants": None, "ends": "A text."}, {"wants": "Two\nlines.", "ends": "A text."}])
def test_a_new_rule_without_an_explanation_stops_the_build(rules, told):
    add_rule(rules, told)
    with pytest.raises(QualityError, match=RULE["id"]):
        explanations(rules)


def test_an_explanation_whose_rule_is_gone_stops_the_build(rules):
    add_rule(rules, TOLD)
    (rules / "new.yml").unlink()
    with pytest.raises(QualityError, match=RULE["id"]):
        explanations(rules)


def test_a_rule_two_files_explain_stops_the_build(rules):
    add_rule(rules, TOLD)
    shutil.copy2(rules / FOLDER / "new.yml", rules / FOLDER / "other.yml")
    with pytest.raises(QualityError, match=RULE["id"]):
        explanations(rules)


def test_both_skills_get_the_same_file(tmp_path, rules):
    for skill in SKILLS:
        (tmp_path / "skills" / skill).mkdir(parents=True)
    write(tmp_path)
    assert {(tmp_path / "skills" / skill / FILE).read_text(encoding="utf-8") for skill in SKILLS} == {explanations(rules)}
