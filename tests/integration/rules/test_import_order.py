from tests.integration.support import findings_of_rule

RULE = "coding.import-order"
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
