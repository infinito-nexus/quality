import pytest

from tests.integration.support import ROOT, findings_of_rule, report

FIXTURES = ROOT / "tests" / "unit" / "fixtures" / "ux"
NAMELESS = (' aria-label="Delete the file" title="Delete the file"', "")
VAGUE = ("no such file; check the path you gave", "counting went wrong")
RULES = ("ux.raw-value", "ux.icon-only-control", "ux.symbol-word", "ux.button-states", "ux.control-height", "ux.cli-message")
FILES = {
    "web/app.css": "button {\n  height: 31px;\n  color: #fff;\n}\n",
    "web/page.html": "<button><svg></svg></button>\n<button>Close</button>\n",
    "cli.py": "import sys\n\n\ndef main():\n    print('commit reads the working tree', file=sys.stderr)\n",
}
EXPECTED = {
    "ux.raw-value": [("web/app.css", 3), ("web/app.css", 2)],
    "ux.icon-only-control": [("web/page.html", 1)],
    "ux.symbol-word": [("web/page.html", 2)],
    "ux.button-states": [("web/app.css", 1)],
    "ux.control-height": [("web/app.css", 2)],
    "ux.cli-message": [("cli.py", 5)],
}


def test_staged_check_reports_exactly_one_hit_per_rule_line(target):
    target.write("README.md", "# scratch\n")
    target.commit()
    for path, text in FILES.items():
        target.write(path, text)
    target.stage()
    flags = [item for rule in RULES for item in ("--rule", rule)]
    result = target.check("--staged", "--json", *flags)
    found = {rule: sorted(findings_of_rule(result, rule)) for rule in RULES}
    assert found == {rule: sorted(lines) for rule, lines in EXPECTED.items()}


def judged(target, mode: str, path: str, sides: tuple) -> tuple:
    """
    Args:
        target: The scratch repository.
        mode: staged or base.
        path: Where the file lies in it.
        sides: Names under FIXTURES of the file before and after the change,
            None for a side without the file, then per edit of the second
            one its old and new text.

    Returns:
        The UX value of --json, the UX line of the text and the rules found.
    """
    before, after, *edits = sides
    target.write("README.md", "# scratch\n")
    if before is not None:
        target.write(path, (FIXTURES / before).read_text(encoding="utf-8"))
    target.start_feature(mode)
    if after is None:
        (target.path / path).unlink()
    else:
        text = (FIXTURES / after).read_text(encoding="utf-8")
        for old, new in edits:
            text = text.replace(old, new)
        target.write(path, text)
    target.advance(mode)
    document = report(target.judge(mode, "--json"))
    shown = [line for line in target.judge(mode).stdout.splitlines() if line.startswith("ux: ")]
    return document["ux"], shown, [item["rule"] for item in document["findings"] if item["rule"].startswith("ux.")]


@pytest.mark.parametrize(
    ("path", "sides", "expected"),
    [
        ("web/page.html", ("page/base.html", "page/named.html"), (100, [])),
        ("web/page.html", ("page/base.html", "page/named.html", NAMELESS), (90, ["ux.icon-only-control"])),
        ("web/page.html", ("page/named.html", None), (100, [])),
        ("web/toggle.js", (None, "script/page.js"), (100, [])),
        ("lib/load.js", ("script/base.js", "script/logic.js"), (None, [])),
        ("lib/load.js", ("script/base.js", "script/message.js"), (100, [])),
        ("tool.py", ("tool/base.py", "tool/logic.py"), (None, [])),
        ("tool.py", ("tool/base.py", "tool/message.py"), (100, [])),
        ("tool.py", ("tool/base.py", "tool/message.py", VAGUE), (95, ["ux.cli-message"])),
        ("hooks/staged", ("hook/base.sh", "hook/logic.sh"), (None, [])),
        ("hooks/staged", ("hook/base.sh", "hook/message.sh"), (100, [])),
        ("skills/count/SKILL.md", ("skill/base.md", "skill/body.md"), (None, [])),
        ("skills/count/SKILL.md", ("skill/base.md", "skill/description.md"), (100, [])),
        ("tests/page.html", ("page/base.html", "page/named.html", NAMELESS), (None, ["ux.icon-only-control"])),
    ],
)
def test_ux_is_a_number_only_where_the_change_speaks_to_a_person(target, mode, path: str, sides: tuple, expected: tuple):
    value, shown, rules = judged(target, mode, path, sides)
    assert (value, rules) == expected
    assert shown == [f"ux: {'–' if value is None else value}"]


def test_a_moved_message_stays_outside_the_scope(target, mode):
    text = (FIXTURES / "tool" / "base.py").read_text(encoding="utf-8")
    target.write("tool.py", text)
    target.start_feature(mode)
    target.write("tool.py", text.replace("import argparse\n", "import argparse\n\n"))
    target.advance(mode)
    assert report(target.judge(mode, "--json"))["ux"] is None


def test_a_whole_repository_has_no_ux_value(target):
    target.write("web/page.html", (FIXTURES / "page" / "named.html").read_text(encoding="utf-8").replace(*NAMELESS))
    target.commit()
    assert report(target.check("--all", "--json"))["ux"] is None
    assert not [line for line in target.check("--all").stdout.splitlines() if line.startswith("ux: ")]
