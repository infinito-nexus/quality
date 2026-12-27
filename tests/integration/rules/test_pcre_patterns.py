import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from quality import QualityError
from quality.adapters import rg
from tests.unit.deep.support import DATA, bound_of
from tests.unit.needs import demand

RULES = Path(__file__).resolve().parents[3] / "rules"
BUDGET = 5.0


def enforcer(rule_file: str, rule_id: str, kind: str):
    rules = yaml.safe_load((RULES / rule_file).read_text())
    rule = next(item for item in rules if item["id"] == rule_id)
    return rule["enforcer"][kind]["pattern"]


def lines_hit(tmp_path, pattern, text: str) -> tuple:
    target = tmp_path / "subject.txt"
    target.write_text(text)
    patterns = [pattern] if isinstance(pattern, str) else pattern
    command = ["rg", "--no-config", "--pcre2", "--line-number", "--no-heading", "--no-filename"]
    command += [part for item in patterns for part in ("--regexp", item)] + ["--", str(target)]
    demand("rg")
    start = time.perf_counter()
    done = subprocess.run(command, capture_output=True, text=True, timeout=120, check=False)
    return done.returncode, [int(line.split(":", 1)[0]) for line in done.stdout.splitlines()], time.perf_counter() - start


EXPANSIONS = [
    ("clean.yml", "clean.default-value", "dockerfile"),
    ("clean.yml", "clean.default-value", "env"),
    ("clean.yml", "clean.default-value", "make"),
    ("clean.yml", "clean.default-value", "jinja"),
    ("clean.yml", "clean.default-value", "yaml"),
]


@pytest.mark.parametrize("source", EXPANSIONS, ids=[item[2] for item in EXPANSIONS])
def test_an_expansion_without_a_closing_brace_scans_a_line_once(tmp_path, source):
    pattern = enforcer(*source)
    hostile = "A=" + "${a:-" * 100000 + "\n"
    code, rows, elapsed = lines_hit(tmp_path, pattern, hostile)
    assert code == 1
    assert rows == []
    assert elapsed < BUDGET


@pytest.mark.parametrize("source", EXPANSIONS, ids=[item[2] for item in EXPANSIONS])
def test_a_line_without_a_closing_brace_hides_no_later_line(tmp_path, source):
    pattern = enforcer(*source)
    text = "A=${a:-b\nA=${a:-b}\nA=${a:-}\nA=${a:-c}\n"
    code, rows, _ = lines_hit(tmp_path, pattern, text)
    assert code == 0
    assert rows == [2, 4]


def test_a_run_of_quotes_in_sql_does_not_backtrack_exponentially(tmp_path):
    pattern = enforcer("clean.yml", "clean.default-value", "sql")
    code, rows, elapsed = lines_hit(tmp_path, pattern, "select '" + "''" * 40 + " x\n")
    assert code in (0, 1)
    assert rows == []
    assert elapsed < BUDGET


def test_sql_default_values_keep_their_hits(tmp_path):
    pattern = enforcer("clean.yml", "clean.default-value", "sql")
    text = "alter table t add c int default 5;\nselect 'default 5';\nselect 'it''s', c int default 7;\n-- default 1\nc int default null,\nc int default  null,\nc text default  charset x\nc int default  9\n"
    code, rows, _ = lines_hit(tmp_path, pattern, text)
    assert code == 0
    assert rows == [1, 3, 8]


def test_a_line_too_long_for_a_pattern_stops_the_check_and_names_its_file_and_rule(tmp_path):
    bound = bound_of("clean.default-value", "rg", {"a.yml": "yaml", "x.yml": "yaml"})
    [command] = rg.commands([bound], {**DATA.tool("rg"), "threads": 1}, None)
    (tmp_path / "a.yml").write_text("a: b\n")
    (tmp_path / "x.yml").write_text(" " * 1_400_000 + "\n")
    demand("rg")
    done = subprocess.run(["rg", *command.prefix, *command.files], cwd=tmp_path, capture_output=True, timeout=120, check=False)
    with pytest.raises(QualityError, match="^rg could not search x.yml for clean.default-value, so it stays unchecked"):
        rg.refuse(SimpleNamespace(code=done.returncode, stderr=done.stderr), DATA.tool("rg"), command)


def test_many_todos_before_a_link_scan_a_line_once(tmp_path):
    pattern = enforcer("clean.yml", "clean.todo-without-link", "code")
    code, rows, elapsed = lines_hit(tmp_path, pattern, "# " + "TODO " * 100000 + "https://example.org/1\n")
    assert code == 1
    assert elapsed < BUDGET


def test_todo_hits_are_the_lines_with_a_todo_lacking_a_later_link(tmp_path):
    pattern = enforcer("clean.yml", "clean.todo-without-link", "code")
    text = "# TODO a\n# TODO https://x.org/1\n# https://x.org/1 TODO a\n# TODO a TODO b https://x.org/1\n# TODO a https://x.org/1 TODO b\n"
    code, rows, _ = lines_hit(tmp_path, pattern, text)
    assert code == 0
    assert rows == [1, 3, 5]


def test_many_timeout_arrays_scan_a_line_once(tmp_path):
    pattern = enforcer("coding.yml", "coding.timeout-foreground", "python")
    hostile = "ARGV = " + "['timeout', " * 12000 + "'--foreground'\n"
    code, rows, elapsed = lines_hit(tmp_path, pattern, hostile)
    assert code == 0
    assert elapsed < BUDGET


def test_timeout_foreground_keeps_its_hits(tmp_path):
    pattern = enforcer("coding.yml", "coding.timeout-foreground", "python")
    text = "A = ['timeout', '5']\nB = ['timeout', '--foreground', '5']\nC = ['timeout', 'x', '--foreground']\n"  # nocheck: coding.timeout-foreground -- the rule's own hit fixture
    code, rows, _ = lines_hit(tmp_path, pattern, text)
    assert code == 0
    assert rows == [1]


DEFAULT = ("clean.yml", "clean.default-value")
LINK = ("clean.yml", "clean.line-reference", "markdown")
REPEATED = {
    "yaml-keys": ((*DEFAULT, "yaml"), "a: ", "x"),
    "yaml-quoted-keys": ((*DEFAULT, "yaml"), '"a":', "x"),
    "yaml-lookups": ((*DEFAULT, "yaml"), "lookup('env' ", "x"),
    "jinja-lookups": ((*DEFAULT, "jinja"), "lookup('env' ", "x"),
    "jinja-lookups-and-empty-defaults": ((*DEFAULT, "jinja"), "lookup('env' ${a:-} ", "x"),
    "links": (LINK, "](a:1](b#L1", "x)"),
    "links-with-a-scheme": (LINK, "](a://b:1](c://d#L1", "x)"),
}


@pytest.mark.parametrize("name", REPEATED)
def test_a_repeated_token_scans_a_line_once(tmp_path, name):
    source, token, end = REPEATED[name]
    code, rows, elapsed = lines_hit(tmp_path, enforcer(*source), token * 20000 + end + "\n")
    assert code == 1
    assert rows == []
    assert elapsed < BUDGET


@pytest.mark.parametrize(("kind", "start", "end"), [("dockerfile", "ARG A=", "''x"), ("make", "A ?=", "")])
def test_blanks_before_a_value_are_read_once(tmp_path, kind, start, end):
    pattern = enforcer(*DEFAULT, kind)
    code, rows, elapsed = lines_hit(tmp_path, pattern, f"{start}{' ' * 200000}{end}\n{start}b\n{start} \n")
    assert code == 0
    assert rows == ([1, 2] if end else [2])
    assert elapsed < BUDGET


HITS = {
    "dockerfile": ("ARG A=1\nARG A=\nARG A=''\nARG A=none \nARG A=''x\nENV A=${B:-1}\n", [1, 5, 6]),
    "make": ("A ?= 1\nA ?=\nA ?= # b\nA ?=1\nA := ${B:-1}\nA ?=none\n", [1, 4, 5]),
    "yaml": (
        "a: ${b:-c}\n${b:-c}: a\n\"a # ${b:-c}\": d\n\"a # b\": ${c:-d}\na: b # ${c:-d}\na: ${b:-}\n"
        "a: \"{{ b | default('c') }}\"\na: \"{{ b | default('') }}\"\na: \"{{ lookup('env', 'B') | default('') }}\"\n"
        "a: \"{{ lookup('env', 'B') }}\" # default(\na: [b, \"c # ${d:-e}\"]\na: \"{{ lookup('env', 'B') ~ lookup('env', 'C') | default('') }}\"\n",
        [1, 2, 3, 4, 7, 9, 11, 12],
    ),
    "jinja": (
        "{{ b | default('c') }}\n{{ b | default('') }}\n{{ lookup('env', 'B') | default('') }}\n{{ lookup('env', 'B') }}{{ c | default('') }}\n"
        "{{ lookup('env', 'B') ~ lookup('env', 'C') | default('') }}\n{# {{ b | default('c') }} #}\n",
        [1, 3, 5],
    ),
}


@pytest.mark.parametrize("kind", HITS)
def test_default_values_keep_their_hits(tmp_path, kind):
    text, expected = HITS[kind]
    _code, rows, _elapsed = lines_hit(tmp_path, enforcer(*DEFAULT, kind), text)
    assert rows == expected


def test_line_references_keep_their_hits(tmp_path):
    text = "[a](b.py#L3)\n[a](b.py:3)\n[a](https://b.org:3)\n[a](https://b.org/c#L3)\n[a](b.py#L3 c)\n[a](https://b](c:3)\n[a](b.py#Lx)\n"
    code, rows, _elapsed = lines_hit(tmp_path, enforcer(*LINK), text)
    assert code == 0
    assert rows == [1, 2, 4, 6]
