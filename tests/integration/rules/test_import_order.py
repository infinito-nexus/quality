import pytest
import yaml

from tests.integration.support import findings_of_rule, rule_for, rules_copy

RULE = "coding.import-order"
WIDE = "coding.too-wide"
NAMES = [f"name_{number}" for number in range(100, 120)]


def imported(names: list, start: str, between: str, end: str) -> str:
    return f"from alpha import {start}{between.join(names)}{end}\n"


def test_the_order_of_an_import_is_judged_and_not_the_width_of_its_line(target):
    lines = ("", ", ", "")
    block = ("(\n    ", ",\n    ", ",\n)")
    target.write("sorted_line.py", imported(NAMES, *lines))
    target.write("sorted_block.py", imported(NAMES, *block))
    target.write("mixed_line.py", imported(NAMES[::-1], *lines))
    target.write("mixed_block.py", imported(NAMES[::-1], *block))
    target.commit()
    found = findings_of_rule(target.check("--all", "--rule", RULE, "--json"), RULE)
    assert found == [("mixed_block.py", 1), ("mixed_line.py", 1)]


@pytest.fixture(name="own_rules")
def own_rules_fixture(tmp_path) -> str:
    """
    Returns:
        A catalogue that also asks ruff for the width of a line.
    """
    rules = rules_copy(tmp_path / "rules")
    held = yaml.safe_load((rules / "coding.yml").read_text())
    rule = {"id": WIDE, "severity": "low", "summary": "Line is too wide", "enforcer": {"python": {"tool": "ruff", "codes": ["E501"]}}}
    (rules / "coding.yml").write_text(yaml.safe_dump([*held, rule]))
    return str(rules)


def test_only_the_order_of_an_import_is_judged_at_a_line_of_its_own(target, own_rules):
    for width in (88, 89, 200, 320, 321):
        target.write(f"wide_{width}.py", f"NAME = '{'x' * (width - 9)}'\n")
    target.write("sorted_line.py", imported(NAMES, "", ", ", ""))
    target.commit()
    found = target.check("--all", "--rules", own_rules, "--json")
    assert findings_of_rule(found, WIDE) == [("sorted_line.py", 1), *((f"wide_{width}.py", 1) for width in (200, 320, 321, 89))]
    assert findings_of_rule(found, RULE) == []


def test_a_file_that_does_not_parse_is_named_once(target):
    target.write("broken.py", "import os\nNAME = (\n")
    target.commit()
    found = target.check("--all", "--json")
    assert findings_of_rule(found, rule_for("invalid-syntax")) == [("broken.py", 3)]


@pytest.mark.parametrize(("role", "expected"), [(True, [("joined.py", 1)]), (False, [("apart.py", 1)])], ids=["roles-of-core", "no-roles"])
def test_the_packages_of_core_are_first_party_where_roles_of_core_lie(target, role, expected):
    if role:
        target.write("ansible/roles/web-app-x/meta/main.yml", "---\n")
    for name, gap in (("apart", "\n"), ("joined", "")):
        target.write(f"{name}.py", f"import pytest\n{gap}from plugins.lookup.config import config\nfrom utils.cache.files import read_text\n\nprint(pytest, config, read_text)\n")
    target.commit()
    assert findings_of_rule(target.check("--all", "--rule", RULE, "--json"), RULE) == expected
