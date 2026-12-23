import re

import pytest

from quality import QualityError
from quality.declared.conventions import switched
from quality.ruledata import build_rule
from quality.suppress import (
    NOTHING,
    declaration,
    line_comment,
    nocheck_rule,
    python_comments,
    rule_matches,
    with_declaration,
)
from tests.unit.deep.support import DATA, snapshot_of

CAP = DATA.tools["ast-grep"]["comments"]["pattern_steps"]

CONVENTIONS = ".quality/conventions.yml"
TARGET_ORDER = "convention.make-target-order"
KEY_ORDER = "convention.env-key-order"
PHONY = "coding.make-phony"
FIXTURE_RULES = tuple(
    build_rule({"id": rule_id, "severity": "low", "summary": "s", "enforcer": {"make": {"tool": "rg", "pattern": "x"}}}, "fixture.yml", {})
    for rule_id in (TARGET_ORDER, KEY_ORDER, PHONY)
)


def test_no_declaration_is_empty():
    assert declaration(None, {"python"}, CAP) == {"directives": [], "pragmas_allowed": []}


def test_a_declaration_joins_the_catalogue_groups():
    catalogue = {"directives": [{"tool": "mypy", "spellings": ["type:"]}]}
    found = declaration(b"directives:\n  - spellings: ['nocheck:']\npragmas_allowed: ['noqa: E']\n", {"python"}, CAP)
    merged = with_declaration(catalogue, found)
    assert [group["spellings"] for group in merged["directives"]] == [["type:"], ["nocheck:"]]
    assert merged["pragmas_allowed"] == ["noqa: E"]


def test_without_allowed_pragmas_nothing_matches():
    assert re.search(NOTHING, "# noqa") is None


@pytest.mark.parametrize(
    "content",
    [b"- x\n", b"pragmas_allowed: []\n", b"directives: x\n", b"directives:\n  - [x]\n", b": :\n  - ["],
)
def test_a_malformed_declaration_is_refused(content):
    with pytest.raises(QualityError, match=r"^\.quality/comments\.yml: "):
        declaration(content, None, CAP)


@pytest.mark.parametrize(
    "pattern",
    ["noqa(?=:)", "(n)oqa:\\1", "noqa:\\s*+E", "(?>noqa)", "(?<=# )noqa", f"noqa:E{{{CAP + 1}}}"],
    ids=["look-ahead", "backreference", "possessive", "atomic group", "look-behind", "too many steps"],
)
def test_an_allowed_pragma_without_a_linear_time_match_is_refused(pattern):
    with pytest.raises(QualityError, match=r"^\.quality/comments\.yml: pragmas_allowed holds a regex without a linear-time match"):
        declaration(f"pragmas_allowed: ['{pattern}']\n".encode(), None, CAP)


@pytest.mark.parametrize("pattern", ["x(?=:)", f"x{{{CAP + 1}}}"], ids=["look-ahead", "too many steps"])
@pytest.mark.parametrize(("key", "group"), [("spellings", "spellings: [x, '{}']"), ("marker", "{{spellings: [x], marker: '{}'}}")])
def test_a_directive_group_without_a_linear_time_match_is_refused(pattern, key, group):
    with pytest.raises(QualityError, match=rf"^\.quality/comments\.yml: directives\[1\] {key} holds a regex without a linear-time match"):
        declaration(f"directives:\n  - spellings: ['(?i)x']\n  - {group.format(pattern)}\n".encode(), None, CAP)


def test_the_documented_allowed_pragma_is_accepted():
    pattern = "noqa:\\s*[A-Z]+\\d+(?:,\\s*[A-Z]+\\d+)*"
    assert declaration(f"pragmas_allowed: ['{pattern}']\n".encode(), None, CAP)["pragmas_allowed"] == [pattern]


@pytest.mark.parametrize(
    ("comment", "expected"),
    [
        ("# nocheck: coding.x -- because", "coding.x"),
        ("#nocheck:coding.x -- because", "coding.x"),
        ("// nocheck: clean -- group", "clean"),
        ("# nocheck: coding.x", None),
        ("# nocheck: coding.x --", None),
        ("# nocheck: coding.x -- ", None),
        ("# no check", None),
    ],
)
def test_nocheck_rule(comment: str, expected: str | None):
    assert nocheck_rule(comment) == expected


def test_python_comments_ignore_strings_and_docstrings():
    source = b'x = "# not"  # real\n"""\n# neither\n"""\ny = 1\n# last\n'
    assert python_comments(source) == {1: "# real", 6: "# last"}


def test_python_comments_survive_a_broken_file():
    assert python_comments(b'# first\nx = "open\n(') == {1: "# first"}


@pytest.mark.parametrize(
    ("source", "comments"),
    [
        ("# coding: latin-1\nx = 1  # gr\xfcn\n".encode("latin-1"), {1: "# coding: latin-1", 2: "# gr\ufffdn"}),
        ("\ufeffx = 1  # gr\xfcn\n".encode(), {1: "# gr\xfcn"}),
        (b"# coding: rot13\nx = 1  # nocheck\n", {}),
        (b"# coding: no-such-one\nx = 1  # nocheck\n", {}),
    ],
    ids=["latin", "byte-order-mark", "no-text-encoding", "unknown"],
)
def test_python_comments_read_like_the_lines_they_stand_on(source, comments):
    assert python_comments(source) == comments


def test_python_comments_survive_undecodable_bytes():
    assert python_comments(b'# first\nx = 1\ny = "caf\xe9"\n# later\n').get(1) == "# first"
    assert python_comments(b'x = "caf\xe9"  # hidden\n') == {}


@pytest.mark.parametrize(
    ("text", "marker", "expected"),
    [
        ("echo hi # real", "#", "# real"),
        ('echo "# not" # real', "#", "# real"),
        ("echo '# not'", "#", None),
        ("echo $# ${#x}", "#", None),
        (r'echo "a\" # still quoted"', "#", None),
        ('x = "http://a"; // real', "//", "// real"),
        ("no comment", "//", None),
    ],
)
def test_line_comment(text: str, marker: str, expected: str | None):
    assert line_comment(text, marker) == expected


def test_rule_matches_id_and_group_only():
    assert rule_matches("coding.x", "coding.x")
    assert rule_matches("coding.x", "coding")
    assert not rule_matches("coding.x", "cod")
    assert not rule_matches("coding.x", "coding.y")


def running(root, switch: str | None, predicate) -> list:
    files = {"Makefile": "all:\n"} if switch is None else {"Makefile": "all:\n", CONVENTIONS: switch}
    keep = switched(snapshot_of(root, files), FIXTURE_RULES, predicate)
    return [rule.id for rule in FIXTURE_RULES if keep(rule)]


@pytest.mark.parametrize("switch", [None, "", "enabled: true\n", "disabled: []\n"])
def test_convention_rules_run_unless_switched_off(tmp_path, switch):
    assert running(tmp_path, switch, lambda _rule: True) == [TARGET_ORDER, KEY_ORDER, PHONY]


def test_enabled_false_silences_every_convention_rule(tmp_path):
    assert running(tmp_path, "enabled: false\ndisabled: [convention.env-key-order]\n", lambda _rule: True) == [PHONY]


def test_off_silences_only_the_named_convention_rule(tmp_path):
    assert running(tmp_path, f"disabled: [{KEY_ORDER}]\n", lambda _rule: True) == [TARGET_ORDER, PHONY]


def test_the_switch_keeps_the_run_selection(tmp_path):
    assert running(tmp_path, f"disabled: [{KEY_ORDER}]\n", lambda rule: rule.id != PHONY) == [TARGET_ORDER]


@pytest.mark.parametrize(
    "switch",
    [
        "- enabled\n",
        "enabled: 'false'\n",
        "enabled:\n",
        "enabled: null\n",
        "skip: []\n",
        f"disabled: {KEY_ORDER}\n",
        f"disabled: [{PHONY}]\n",
        "disabled: [convention.unknown]\n",
        "disabled: [\n",
    ],
)
def test_a_malformed_switch_is_refused(tmp_path, switch):
    with pytest.raises(QualityError, match=r"^\.quality/conventions\.yml"):
        running(tmp_path, switch, lambda _rule: True)
