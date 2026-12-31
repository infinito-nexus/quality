import pytest

from tests.integration.rules.documents.support import NEW, OLD, found, pin, settle
from tests.unit.documents.readme.support import PAGE, README, changed, line_of

RULES = "convention.readme-"
POOR = changed(("## 🎛️ Cards", "## Cards"), ("```mermaid", "```text"), ("## 👥", "## 🎈"))
OPEN = [
    ("diagram", PAGE, None, None),
    ("heading-emoji", PAGE, line_of(POOR, "## Cards"), None),
    ("section-missing", PAGE, None, "👥 author"),
]


def everything(target) -> list:
    target.stage()
    return found(target.check("--all", "--json"), RULES)


def test_a_repository_before_the_update_hears_nothing_from_a_newer_quality(target, mode):
    settle(target, {PAGE: README}, OLD)
    target.start_feature(mode)
    target.write(PAGE, POOR)
    target.advance(mode)
    assert found(target.judge(mode, "--json"), RULES) == []
    assert everything(target) == []


def test_the_change_that_updates_gets_every_open_point_though_it_leaves_the_readme_alone(target, mode):
    settle(target, {PAGE: POOR}, OLD)
    target.start_feature(mode)
    pin(target, NEW)
    target.advance(mode)
    assert found(target.judge(mode, "--json"), RULES) == OPEN
    assert everything(target) == OPEN


def test_an_update_with_a_rebuilt_readme_passes(target, mode):
    settle(target, {PAGE: POOR}, OLD)
    target.start_feature(mode)
    pin(target, NEW)
    target.write(PAGE, README)
    target.advance(mode)
    assert found(target.judge(mode, "--json"), RULES) == []
    assert everything(target) == []


def test_after_the_update_a_change_answers_for_what_it_breaks(target, mode):
    settle(target, {PAGE: changed(("```mermaid", "```text"))}, NEW)
    target.start_feature(mode)
    target.write("docs/cards.md", "# Cards\n")
    target.advance(mode)
    assert found(target.judge(mode, "--json"), RULES) == []
    target.write(PAGE, POOR)
    target.advance(mode)
    assert found(target.judge(mode, "--json"), RULES) == OPEN[1:]
    assert everything(target) == OPEN


def test_after_the_update_a_picture_that_goes_away_is_missed_in_an_unchanged_readme(target, mode):
    settle(target, {}, NEW)
    target.start_feature(mode)
    (target.path / "docs/look/engine.png").unlink()
    target.advance(mode)
    assert found(target.judge(mode, "--json"), RULES) == [("picture", PAGE, None, None)]


@pytest.mark.parametrize("folder", ["roles/web/", "docs/"])
def test_a_repository_without_such_a_workflow_is_judged_at_its_root_only(target, folder):
    settle(target, {PAGE: POOR, f"{folder}{PAGE}": "web\n"})
    assert everything(target) == OPEN


def test_the_reason_for_no_quick_start_is_judged_in_its_file(target):
    without = README[: README.index("## 🚀")] + README[README.index("## ⚙️") :]
    settle(target, {PAGE: without, ".quality/readme.yml": "quick_start: a library other programs load\n"}, NEW)
    assert everything(target) == []
    target.write(".quality/readme.yml", "quick_start:\n")
    assert everything(target) == [("quick-start-reason", ".quality/readme.yml", 1, None)]
