import pytest

from tests.integration.hardening.decisions.support import entry, places
from tests.integration.support import catalogue, raw_tool, report

EVAL_RULE = "security.eval-exec"
SHELL_RULE = "security.shell-exec"
SYNTAX_RULE = "coding.syntax-error"
UNREAD_RULE = "security.unread-python"
IGNORE_FILE = ".qualityignore.yml"
LATIN = "NAME = '\N{LATIN SMALL LETTER E WITH ACUTE}'\n"
EVAL = "X = eval(input())\n"
SHEBANG = "#!/usr/bin/env python3\n"
BROKEN = "def f(:\n    pass\n"


def write(target, name: str, text: str) -> None:
    (target.path / name).write_bytes(text.encode("latin-1"))


@pytest.mark.parametrize(("before", "after"), [(LATIN, LATIN + EVAL), (BROKEN, BROKEN + EVAL)], ids=["decode", "parse"])
def test_a_changed_file_ruff_cannot_read_is_a_finding_although_the_base_side_held_it(target, mode, before, after):
    write(target, "old.py", before)
    target.start_feature(mode)
    write(target, "old.py", after)
    target.advance(mode)
    result = target.judge(mode, "--json")
    assert result.returncode == 1
    assert places(report(result), UNREAD_RULE) == [("old.py", None)]


@pytest.mark.parametrize("head", [LATIN, "def f(:  # nocheck: {rule} -- old\n"], ids=["decode", "parse"])
@pytest.mark.parametrize("rule", [SYNTAX_RULE, UNREAD_RULE, "security"])
def test_no_inline_nocheck_waives_a_file_ruff_cannot_read(target, mode, head, rule):
    target.write("seed.py", "x = 1\n")
    target.start_feature(mode)
    write(target, "new.py", f"# nocheck: {rule} -- old\n{head.format(rule=rule)}{EVAL}")
    target.advance(mode)
    result = target.judge(mode, "--json")
    assert result.returncode == 1
    assert places(report(result), UNREAD_RULE) == [("new.py", None)]


def test_only_a_path_entry_of_the_base_side_waives_a_file_ruff_cannot_read(target):
    write(target, "old.py", LATIN)
    target.write(IGNORE_FILE, entry(UNREAD_RULE, "/old.py"))
    target.start_feature("base")
    write(target, "old.py", LATIN + "y = 1\n")
    write(target, "new.py", LATIN)
    target.write(IGNORE_FILE, entry(UNREAD_RULE, "/old.py", "/new.py"))
    target.advance("base")
    assert places(report(target.judge("base", "--json")), UNREAD_RULE) == [("new.py", None)]


def test_a_file_that_binds_more_names_twice_than_a_rule_follows_is_one_finding(target):
    most = next(rule["enforcer"]["python"]["names_max"] for rule in catalogue() if rule["id"] == SHELL_RULE)
    names = [f"os{index}" for index in range(most + 1)]
    target.write("seed.py", "x = 1\n")
    target.commit()
    target.write("new.py", "".join(f"import os as {name}\n{name} = {name}\n" for name in names) + f"{names[0]}.system(input())\n")
    target.stage()
    result = target.check("--staged", "--json")
    assert result.returncode == 1
    assert places(report(result), UNREAD_RULE) == [("new.py", None)]


@pytest.mark.parametrize(
    ("name", "text"),
    [("new.py", LATIN), ("new.py", BROKEN), ("Pipfile", SHEBANG), ("new.py", "".join(f"import os as a{index}\na{index} = 1\n" for index in range(100)))],
    ids=["decode", "parse", "other-format", "many-names"],
)
def test_a_run_of_one_hard_rule_stops_on_a_file_it_cannot_judge(target, name, text):
    target.write("seed.py", "x = 1\n")
    target.commit()
    write(target, name, f"{text}import os\nos.system(input())\n")
    target.stage()
    result = target.check("--staged", "--rule", SHELL_RULE)
    assert result.returncode == 2
    assert result.stderr.startswith("quality: ")


def test_the_whole_scan_names_the_file_without_a_finding_of_the_changed_only_rule(target):
    write(target, "old.py", LATIN)
    target.commit()
    whole = target.check("--all", "--json")
    assert places(report(whole), UNREAD_RULE) == []
    assert places(report(whole), SYNTAX_RULE) == [("old.py", 1)]
    assert "parse incomplete: old.py" in report(whole)["notes"]


@pytest.mark.parametrize("name", ["Pipfile", "poetry.lock"])
def test_a_script_ruff_takes_for_another_format_is_a_finding(target, name):
    target.write("seed.py", "x = 1\n")
    target.start_feature("staged")
    target.write(name, SHEBANG + EVAL)
    target.advance("staged")
    control = raw_tool(target.path, "ruff", "check", "--isolated", "--select", "S307", name)
    assert "No Python files found" in control.stderr
    assert places(report(target.judge("staged", "--json")), UNREAD_RULE) == [(name, None)]


@pytest.mark.parametrize(("name", "text"), [("a.py", EVAL), ("tool", SHEBANG + EVAL), ("a.pyi", EVAL)])
def test_a_file_ruff_reads_is_judged_by_its_rules_alone(target, name, text):
    target.write("seed.py", "x = 1\n")
    target.start_feature("staged")
    target.write(name, text)
    target.advance("staged")
    document = report(target.judge("staged", "--json"))
    assert places(document, UNREAD_RULE) == []
    assert places(document, EVAL_RULE) == [(name, text.count("\n"))]
