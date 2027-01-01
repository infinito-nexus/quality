import pytest

from tests.skills.review.support import module

guides = module("guides")
judgement = module("judgement")
OWN = {"rule": "owner.next-step", "severity": "high", "path": "docs/install.md", "line": 1, "message": "Nothing says what to do when the download fails"}


@pytest.mark.parametrize("path", ["README.md", "skills/own-a/SKILL.md", "docs/install.md", "docs/rules/readme-form.md", "docs/history-of-ideas/start.md"])
def test_a_text_somebody_acts_on_is_a_guide(path):
    assert guides.is_guide(path)


@pytest.mark.parametrize(
    "path",
    ["docs/requirements/rules/043-skill-form.md", "CHANGELOG.md", "docs/changelog/001.000.000.md", "LICENSE.md", "LICENSES/MIT.md", "NOTICE.md", "tests/unit/fixtures/a.md", "skills/own-a/upstream/README.md", "docs/install.rst", "app.py"],
)
def test_a_text_nobody_acts_on_is_none(path):
    assert not guides.is_guide(path)


@pytest.mark.parametrize("severity", ["low", "medium"])
def test_only_a_wrong_next_step_blocks_and_it_always_does(severity):
    assert judgement.fault_of({**OWN, "severity": severity}, frozenset({OWN["path"]})) == "severity of owner.next-step must be high"
    assert judgement.fault_of(OWN, frozenset({OWN["path"]})) is None
    hint = {**OWN, "rule": "owner.words-explained"}
    assert judgement.fault_of(hint, frozenset({OWN["path"]})) == "severity of owner.words-explained must be low"
