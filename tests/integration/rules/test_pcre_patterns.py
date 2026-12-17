import subprocess
import time
from pathlib import Path

import pytest
import yaml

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
    text = "alter table t add c int default 5;\nselect 'default 5';\nselect 'it''s', c int default 7;\n-- default 1\nc int default null,\n"
    code, rows, _ = lines_hit(tmp_path, pattern, text)
    assert code == 0
    assert rows == [1, 3]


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
