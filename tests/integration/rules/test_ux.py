import pytest

from tests.integration.support import ROOT, findings_of_rule, report

FIXTURES = ROOT / "tests" / "unit" / "fixtures" / "ux" / "change"
NAMELESS = (' aria-label="Delete the file" title="Delete the file"', "")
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


def judged(target, mode: str, path: str, edit: tuple | None) -> tuple:
    """
    Args:
        target: The scratch repository, holding the file before the change.
        mode: staged or base.
        path: Where the file lies in it.
        edit: The text the change replaces in it and the new one, or None to
            delete the file.

    Returns:
        The UX value of --json, the UX line of the text and the rules found.
    """
    target.start_feature(mode)
    if edit is None:
        (target.path / path).unlink()
    else:
        text = (target.path / path).read_text(encoding="utf-8")
        assert edit[0] in text
        target.write(path, text.replace(*edit))
    target.advance(mode)
    document = report(target.judge(mode, "--json"))
    shown = [line for line in target.judge(mode).stdout.splitlines() if line.startswith("ux: ")]
    return document["ux"], shown, [item["rule"] for item in document["findings"] if item["rule"].startswith("ux.")]


@pytest.mark.parametrize(
    ("path", "edit", "expected"),
    [
        ("web/page.html", ("Files", "All files"), (100, [])),
        ("web/page.html", NAMELESS, (90, ["ux.icon-only-control"])),
        ("web/page.html", None, (100, [])),
        ("tests/page.html", NAMELESS, (None, ["ux.icon-only-control"])),
        ("web/toggle.js", ("hidden", "open"), (100, [])),
        ("lib/load.js", ("text.split", "text.trim().split"), (None, [])),
        ("lib/load.js", ("the file is empty", "nothing is in it"), (100, [])),
        ("bin/tool.py", ("sum(1 for _line in stream)", "len(stream.readlines())"), (None, [])),
        ("bin/tool.py", ("the file is not readable", "no such file"), (100, [])),
        ("bin/tool.py", ("not readable; check its path", "gone"), (95, ["ux.cli-message"])),
        ("bin/tool.py", ('; run it from the repository root"', '"'), (100, [])),
        ("hooks/hook.sh", ("wc -l", "grep -c ."), (None, [])),
        ("hooks/hook.sh", ("nothing is staged", "no staged file"), (100, [])),
        ("skills/count/skill.md", ("each file", "every file"), (None, [])),
        ("skills/count/skill.md", ("Count the lines", "Count lines"), (100, [])),
    ],
)
def test_ux_is_a_number_only_where_the_change_speaks_to_a_person(target, mode, path: str, edit: tuple | None, expected: tuple):
    folder, name = path.rsplit("/", 1)
    place = f"{folder}/SKILL.md" if name == "skill.md" else path
    target.write(place, (FIXTURES / name).read_text(encoding="utf-8"))
    value, shown, rules = judged(target, mode, place, edit)
    assert (value, rules) == expected
    assert shown == [f"ux: {'–' if value is None else value}"]


@pytest.mark.parametrize(
    ("name", "place", "message", "ending"),
    [
        ("tool.py", "tool.py", "the file is not readable", b"\r"),
        ("tool.py", "tool.py", "the file is not readable", b"\r\n"),
        ("skill.md", "skills/count/SKILL.md", "Count the lines", b"\r\n"),
    ],
)
def test_no_line_end_and_no_byte_order_mark_hides_a_message(target, name: str, place: str, message: str, ending: bytes):
    text = b"\xef\xbb\xbf" + (FIXTURES / name).read_bytes().replace(b"\n", ending)
    (target.path / place).parent.mkdir(parents=True, exist_ok=True)
    (target.path / place).write_bytes(text)
    target.start_feature("staged")
    (target.path / place).write_bytes(text.replace(message.encode(), b"Say it anew"))
    target.advance("staged")
    assert report(target.judge("staged", "--json"))["ux"] == 100


def test_a_moved_message_stays_outside_the_scope(target, mode):
    text = (FIXTURES / "tool.py").read_text(encoding="utf-8")
    target.write("tool.py", text)
    target.start_feature(mode)
    target.write("tool.py", text.replace("import argparse\n", "import argparse\n\n"))
    target.advance(mode)
    assert report(target.judge(mode, "--json"))["ux"] is None


def test_a_whole_repository_has_no_ux_value(target):
    target.write("web/page.html", (FIXTURES / "page.html").read_text(encoding="utf-8").replace(*NAMELESS))
    target.commit()
    assert report(target.check("--all", "--json"))["ux"] is None
    assert not [line for line in target.check("--all").stdout.splitlines() if line.startswith("ux: ")]
