import pytest

from tests.unit.documents.readme.support import (
    LAYOUTS,
    README,
    TESTS,
    WORKFLOW,
    changed,
    line_of,
    page_hits,
)

CARD = "A card tells the mill what to do, see [the cards](docs/cards.md)."
LICENCE_BADGE = '  <a href="LICENSE"><img src="https://img.shields.io/github/license/ada/engine" alt="Licence"></a>\n'
TEST_BADGE = '  <a href="https://github.com/ada/engine/actions"><img src="https://github.com/ada/engine/actions/workflows/tests.yml/badge.svg" alt="Tests"></a>\n'
RELEASE_BADGE = '  <a href="CHANGELOG.md"><img src="https://img.shields.io/github/v/release/ada/engine" alt="Release"></a>\n'
PACKAGE_BADGE = '  <a href="https://pypi.org/project/engine/"><img src="https://img.shields.io/pypi/v/engine" alt="Package"></a>\n'


@pytest.mark.parametrize(
    ("lines", "characters", "expected"),
    [
        (150, 8000, []),
        (151, 8000, ["151 lines"]),
        (150, 8001, ["8001 characters"]),
        (151, 8001, ["151 lines", "8001 characters"]),
    ],
)
def test_both_limits_of_the_length_hold(tmp_path, lines, characters, expected):
    text = "\n" * (lines - 1) + "ü" * (characters - lines) + "\n"
    assert page_hits(tmp_path, "length", text) == [(None, value) for value in expected]
    assert page_hits(tmp_path, "length", text.replace("\n", "\r\n")) == [(None, value) for value in expected]


@pytest.mark.parametrize(
    ("form", "size"),
    [
        ("{}", 400),
        ("{}", 401),
        ("- {}", 400),
        ("- {}", 401),
        ("1. **{}**", 400),
        ("> {}", 401),
        ("[{}](https://ada.example.org/a/long/address/that/nobody/reads)", 400),
        ("[{}](https://ada.example.org/a/long/address/that/nobody/reads)", 401),
    ],
)
def test_a_paragraph_or_item_shows_at_most_400_characters(tmp_path, form, size):
    readme = changed((CARD, form.format("ü" * size)))
    expected = [(line_of(readme, form[:1].replace("{", "ü")), size)] if size > 400 else []
    if form.startswith("- "):
        expected = [(line_of(readme, "- ü"), size)] if size > 400 else []
    assert page_hits(tmp_path, "paragraph", readme) == expected


@pytest.mark.parametrize("filler", ["```text\n{}\n```", "| Cards |\n| --- |\n| {} |", "<!-- {} -->", "![{}](docs/look/engine.png)"])
def test_code_tables_and_pictures_are_no_long_text(tmp_path, filler):
    assert page_hits(tmp_path, "paragraph", changed((CARD, filler.format("word " * 100)))) == []


def test_a_paragraph_over_many_lines_is_one(tmp_path):
    readme = changed((CARD, "Ten chars\n" * 41))
    assert page_hits(tmp_path, "paragraph", readme) == [(line_of(readme, "Ten chars"), 409)]


def test_a_readme_needs_a_table_or_a_list(tmp_path):
    listed = LAYOUTS["short"]
    bare = listed.replace("1. It", "It").replace("2. It", "It")
    assert page_hits(tmp_path, "list", listed) == []
    assert page_hits(tmp_path, "list", bare) == [(None, None)]
    assert page_hits(tmp_path, "list", bare.replace("It reads a table.\n", "| It | reads |\n| --- | --- |\n| a | table |\n\n")) == []
    assert page_hits(tmp_path, "list", bare.replace("It reads a table.\n", "```text\n- It reads\n```\n")) == [(None, None)]


def test_at_most_four_badges_stand_on_top(tmp_path):
    another = '  <img src="https://img.shields.io/badge/made_of-brass-gold" alt="Brass">\n'
    readme = changed((PACKAGE_BADGE, PACKAGE_BADGE + another))
    assert page_hits(tmp_path, "badge-count", README) == []
    assert page_hits(tmp_path, "badge-count", readme) == [(line_of(readme, another.rstrip()), 5)]
    assert page_hits(tmp_path, "badge-count", changed(("The engine takes a table", f"{another}The engine takes a table"))) == []


def test_the_own_picture_is_no_badge_for_donations(tmp_path):
    readme = changed(("---\n\n## 👋", "[![A box for a donation](docs/look/engine.png)](https://github.com/ada/donation-box)\n\n## 👋"))
    assert page_hits(tmp_path, "badge-donation", readme) == []


@pytest.mark.parametrize(
    "badge",
    [
        "[![Sponsor](https://img.shields.io/badge/thank-you-red)](https://github.com/sponsors/ada)",
        "![Donate](https://img.shields.io/badge/a-coffee-red)",
        "[![Coffee](https://img.shields.io/badge/Buy%20me%20a%20Coffee-Support-orange)](https://coffee.example.org/ada)",
        "[![ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/ada)",
        "[![Give](https://www.paypalobjects.com/en_US/i/btn/btn_donate_LG.gif)](https://www.paypal.com/donate/?id=ada)",
        "[![Wheels](https://cdn.buymeacoffee.com/buttons/default-orange.png)](https://www.buymeacoffee.com/ada)",
        "[![Wheels](https://liberapay.com/assets/widgets/donate.svg)](https://liberapay.com/ada)",
        "[![Wheels](https://c5.patreon.com/external/logo/become_a_patron_button.png)](https://www.patreon.com/ada)",
    ],
)
def test_a_badge_for_donations_stands_in_a_section(tmp_path, badge):
    readme = changed(("---\n\n## 👋", f"{badge}\n\n## 👋"))
    below = changed(("## 📚 More", f"## 💛 Thanks\n\n{badge}\n\n## 📚 More"))
    assert page_hits(tmp_path, "badge-donation", readme) == [(line_of(readme, badge[:3]), None)]
    assert page_hits(tmp_path, "badge-donation", below) == []


@pytest.mark.parametrize(
    ("badge", "files", "name"),
    [
        (LICENCE_BADGE, {"LICENSE": None}, "📄 licence"),
        (TEST_BADGE, {TESTS: None}, "🧪 state of the tests"),
        (RELEASE_BADGE, {"CHANGELOG.md": None}, "🏷️ newest release"),
        (PACKAGE_BADGE, {".github/workflows/publish.yml": None}, "📦 package"),
    ],
    ids=["licence", "tests", "release", "package"],
)
def test_a_badge_is_missed_where_the_repository_has_the_thing(tmp_path, badge, files, name):
    readme = changed((badge, ""))
    assert page_hits(tmp_path / "held", "badge-missing", readme) == [(None, name)]
    assert page_hits(tmp_path / "without", "badge-missing", readme, files) == []


@pytest.mark.parametrize(
    ("workflow", "tests"),
    [
        (WORKFLOW, True),
        (WORKFLOW.replace("    branches: [main]\n", ""), True),
        (WORKFLOW.replace("[main]", "[feature/x]"), False),
        (WORKFLOW.replace("branches: [main]", "tags: ['v*']"), False),
        (WORKFLOW.replace("  push:\n    branches: [main]\n", "  workflow_dispatch:\n"), False),
        (WORKFLOW.replace("name: Tests", "name: Latest"), False),
        (WORKFLOW.replace("branches: [main]", "branches: ['**']"), True),
        (WORKFLOW.replace("branches: [main]", "branches: ['*-stable']"), False),
        (WORKFLOW.replace("branches: [main]", "branches: ['*', '!main', '!master', '!trunk']"), False),
        (WORKFLOW.replace("branches: [main]", "branches: ['**', '!main']"), False),
        (WORKFLOW.replace("branches: [main]", "branches-ignore: [main, master]"), False),
        (WORKFLOW.replace("branches: [main]", "branches-ignore: [old]"), True),
        (WORKFLOW.replace("name: Tests", "name: Pytest"), True),
    ],
    ids=["main", "every-branch", "other-branch", "tags", "by-hand", "other-name", "any", "pattern", "taken-out", "one-taken-out", "ignored", "other-ignored", "pytest"],
)
def test_the_state_of_the_tests_needs_a_workflow_that_tests_the_default_branch(tmp_path, workflow, tests):
    readme = changed((TEST_BADGE, ""))
    files = {TESTS: None, ".github/workflows/state.yml": workflow}
    assert page_hits(tmp_path, "badge-missing", readme, files) == ([(None, "🧪 state of the tests")] if tests else [])


def test_an_address_in_a_comment_publishes_no_package(tmp_path):
    readme = changed((PACKAGE_BADGE, ""))
    noted = {".github/workflows/publish.yml": None, ".github/workflows/lint.yml": "# https://pypi.org/project/ruff/ or twine upload\nname: Lint\non: push\njobs: {}\n"}
    assert page_hits(tmp_path, "badge-missing", readme, noted) == []


def test_a_badge_of_another_workflow_shows_no_tests(tmp_path):
    readme = changed(("workflows/tests.yml/badge.svg", "workflows/publish.yml/badge.svg"))
    assert page_hits(tmp_path, "badge-missing", readme) == [(None, "🧪 state of the tests")]
