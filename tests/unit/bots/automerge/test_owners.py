import pytest

from quality.bots.automerge.offline import NO_OWNER, OTHER_OWNER
from quality.bots.automerge.owners import owned, owner_rules, sole_owner
from tests.unit.bots.automerge.support import OWNER, findings

OPERATOR = "kevinveenbirkenbach"
TEST = ".github/workflows/test.yml"
RELEASE = ".github/workflows/release.yml"
FILES = {TEST: "on: push\n", RELEASE: "on: push\n"}


def owns(text: str, path: str) -> bool:
    return owned(owner_rules(text.encode()), path, OPERATOR)


@pytest.mark.parametrize(
    ("text", "holds"),
    [
        ("/.github/workflows/ @kevinveenbirkenbach\n", True),
        ("/.github/workflows/* @KevinVeenBirkenbach @other\n", True),
        (".github/ @kevinveenbirkenbach  # operator\n", True),
        ("*.yml @kevinveenbirkenbach\n", True),
        ("* @kevinveenbirkenbach\n", True),
        ("* @someone-else\n", False),
        ("* @someone-else\n/.github/workflows/ @kevinveenbirkenbach\n", True),
        ("/.github/workflows/ @kevinveenbirkenbach\n* @someone-else\n", False),
        ("/.github/workflows/ @kevinveenbirkenbach\n/** @someone-else\n", False),
        ("/.github/workflows/ @kevinveenbirkenbach\n*.yml @someone-else\n", False),
        ("/.github/workflows/ @kevinveenbirkenbach\nrelease.yml @someone-else\n", True),
        ("/.github/workflows/ @kevinveenbirkenbach\n/.github/* @someone-else\n", True),
        ("/.github/workflows/ @kevinveenbirkenbach\n/.github/workflows/\n", False),
        ("/.github/workflows/ @kevinveenbirkenbach\n!/.github/workflows/ @someone-else\n", True),
        ("/.github/workflows/ @kevinveenbirkenbach\n/.github/workflows/[a-z]* @someone-else\n", True),
        ("# /.github/workflows/ @kevinveenbirkenbach\n", False),
        ("workflows @kevinveenbirkenbach\n", True),
        ("* @someone-else\n/.github/workflows/ @kevinveenbirkenbach not-an-owner\n", False),
        ("/.github/workflows/** @kevinveenbirkenbach\n.github/**/*.yml @someone-else\n", False),
        ("/.github/workflows/** @kevinveenbirkenbach\n*.YML @someone-else\n", True),
        ("", False),
    ],
)
def test_last_rule_that_covers_the_file_decides(text: str, holds: bool):
    assert owns(text, TEST) is holds


def test_escaped_blank_belongs_to_the_pattern():
    assert not owns("* @kevinveenbirkenbach\n/.github/workflows/my\\ flow.yml @someone-else\n", ".github/workflows/my flow.yml")


@pytest.mark.parametrize(
    ("text", "sole"),
    [
        ("* @kevinveenbirkenbach\n", True),
        ("* @someone-else\n* @KevinVeenBirkenbach\n", True),
        ("* @kevinveenbirkenbach @someone-else\n", False),
        ("* @kevinveenbirkenbach\n*\n", False),
        ("docs/ @kevinveenbirkenbach\n", False),
    ],
)
def test_operator_owns_everything_alone_or_not(text: str, sole: bool):
    assert sole_owner(owner_rules(text.encode()), OPERATOR) is sole


def test_workflows_without_an_owner_line_are_one_finding():
    assert findings(FILES) == [(OWNER, ".github/CODEOWNERS", None, NO_OWNER)]
    assert findings({**FILES, "docs/CODEOWNERS": "* @someone-else\n"}) == [(OWNER, "docs/CODEOWNERS", None, NO_OWNER)]
    assert findings({**FILES, "CODEOWNERS": "* @kevinveenbirkenbach\n"}) == []


def test_later_line_for_one_file_is_reported_for_that_file():
    owners = "/.github/workflows/ @kevinveenbirkenbach\n/.github/workflows/release.yml @someone-else\n"
    assert findings({**FILES, "CODEOWNERS": owners}) == [(OWNER, RELEASE, None, OTHER_OWNER)]


def test_first_owner_file_github_finds_decides():
    files = {**FILES, ".github/CODEOWNERS": "* @someone-else\n", "CODEOWNERS": "* @kevinveenbirkenbach\n"}
    assert findings(files) == [(OWNER, ".github/CODEOWNERS", None, NO_OWNER)]


def test_repository_without_workflows_needs_no_owner_line():
    assert findings({"app.py": "x = 1\n"}) == []
