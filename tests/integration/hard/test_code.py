import json

import pytest

from tests.integration.hard.support import (
    BINARY_RULE,
    COMMIT_MESSAGE_CANARY,
    DOCKERFILE_RULE,
    SECRET_RULE,
)
from tests.integration.support import (
    AUTHOR_EMAIL,
    AUTHOR_NAME,
    RAW_GITLEAKS,
    SECRET,
    add_rules,
    catalogue,
    edit_yaml,
    raw_tool,
    report,
    rule_ids,
    rules_copy,
)

EVAL_RULE = "security.eval-exec"
SHELL_RULE = "security.shell-exec"
TLS_RULE = "security.tls-disabled"
PRAGMA_RULE = "clean.tool-pragma"
OVERSIZED_RULE = "security.oversized-code"


@pytest.mark.parametrize(
    ("name", "prefix", "encoding"),
    [
        ("Dockerfile", "", "utf-8"),
        ("Dockerfile", "\N{ZERO WIDTH NO-BREAK SPACE}", "utf-8"),
        ("Dockerfile", "\r", "utf-8"),
        ("Dockerfile", "\N{ZERO WIDTH NO-BREAK SPACE}", "utf-16-le"),
        ("Dockerfile.prod", "", "latin-1"),
        ("app.Dockerfile", "", "latin-1"),
    ],
    ids=["plain", "bom", "cr", "utf16", "latin1-variant", "latin1-suffix"],
)
def test_legacy_hadolint_shell_pragma_does_not_hide_shellcheck(target, name, prefix, encoding):
    text = f"{prefix}# hadolint shell=powershell\nFROM debian:13\nRUN echo $1\n"
    text += "# caf\N{LATIN SMALL LETTER E WITH ACUTE}\n"
    (target.path / name).write_bytes(text.encode(encoding))
    target.commit()
    control = raw_tool(target.path, "hadolint", "--format", "json", name)
    assert control.stdout.strip() == "[]"
    result = target.check("--all", "--json")
    assert result.returncode == 1, result.stderr
    found = [(item["rule"], item["path"], item["line"]) for item in report(result)["findings"]]
    assert (DOCKERFILE_RULE, name, 3) in found
    assert BINARY_RULE not in [rule for rule, _, _ in found]


@pytest.mark.parametrize(
    ("name", "source", "rule", "control"),
    [
        (
            "a.py",
            f'TOKEN = "{SECRET}"  # gitleaks:allow\n',
            SECRET_RULE,
            ("gitleaks", "dir", *RAW_GITLEAKS),
        ),
        (
            "Dockerfile",
            "FROM debian:13\n# hadolint ignore=SC2086\nRUN echo $1\n",
            "coding.dockerfile",
            ("hadolint", "--format", "json"),
        ),
    ],
    ids=["gitleaks-allow", "hadolint-ignore"],
)
def test_tool_pragma_does_not_suppress(target, name, source, rule, control):
    target.write("seed.py", "x = 1\n")
    target.commit()
    target.write(name, source)
    target.stage()
    result = target.check("--staged", "--json")
    assert result.returncode == 1, result.stderr
    assert rule_ids(result) == [PRAGMA_RULE, rule]
    honoured = raw_tool(target.path, *control, name)
    assert honoured.returncode == 0
    assert honoured.stdout.strip() == "[]"


def test_hard_eval_new(target):
    target.write("seed.py", "x = 1\n")
    target.commit()
    target.write("a.py", "X = eval(input())\n")
    target.stage()
    result = target.check("--staged", "--json")
    assert result.returncode == 1
    assert rule_ids(result) == [EVAL_RULE]


def test_hard_eval_legacy_touched(target):
    target.write("a.py", "X = eval(input())\n")
    target.commit()
    target.write("a.py", "X = eval(input())\ny = 1\n")
    target.stage()
    result = target.check("--staged", "--json")
    assert result.returncode == 1
    assert rule_ids(result) == [EVAL_RULE]


def test_hard_eval_legacy_untouched(target):
    target.write("a.py", "X = eval(input())\n")
    target.write("b.py", "y = 1\n")
    target.commit()
    target.write("b.py", "y = 2\n")
    target.stage()
    assert target.check("--staged").returncode == 0
    assert target.check("--all").returncode == 1


def test_hard_eval_changed_in_range(target):
    target.write("a.py", "X = eval(input())\n")
    target.write("b.py", "y = 1\n")
    target.commit()
    target.git("checkout", "-q", "-b", "feature")
    target.write("b.py", "y = 2\n")
    target.commit()
    assert target.check("--base", "main").returncode == 0
    target.write("a.py", "X = eval(input())\nz = 1\n")
    target.commit()
    assert target.check("--base", "main").returncode == 1


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("subprocess.run(sys.argv[1], shell=True)", True),
        ('subprocess.run("ls", shell=True)', False),
        ("os.system(sys.argv[1])", True),
        ('os.system("ls")', False),
        ('requests.get("https://x", verify=False)', True),
    ],
)
def test_hard_shell_and_tls_rules(target, source, expected):
    target.write("seed.py", "x = 1\n")
    target.commit()
    header = "import os\nimport subprocess\nimport sys\n\nimport requests\n\n"
    target.write("a.py", f"{header}print(os, subprocess, sys, requests)\n{source}\n")
    target.stage()
    result = target.check("--staged", "--json")
    hard = [item for item in report(result)["findings"] if item["rule"].startswith("security.")]
    assert bool(hard) is expected


GUARDED_IMPORT = "try:\n    import {0}\nexcept ImportError:\n    {0} = None\n"


@pytest.mark.parametrize(
    ("source", "rule", "line"),
    [
        (f"{GUARDED_IMPORT.format('os')}os.system(input())\n", SHELL_RULE, 5),
        ("eval = eval\nX = eval(input())\n", EVAL_RULE, 2),
        (f"{GUARDED_IMPORT.format('requests')}requests.get(\n    X,\n    verify=False,\n)\n", TLS_RULE, 7),
        ("def f(u):\n    import os\n    os = os\n    os.system(u)\n", SHELL_RULE, 4),
        ("import os\n\n\ndef f(u, os=os):\n    os.system(u)\n", SHELL_RULE, 5),
        (f"{GUARDED_IMPORT.format('subprocess')}subprocess.run(input(), shell=True)\n", SHELL_RULE, 5),
        ("try:\n    import os\nexcept ImportError:\n    import os\nos.system(input())\n", SHELL_RULE, 5),
    ],
    ids=["import", "builtin", "tls", "function", "parameter", "keyword", "ruff-sees-it-too"],
)
def test_hard_rules_judge_a_call_through_a_name_bound_twice(target, mode, source, rule, line):
    target.write("seed.py", "x = 1\n")
    target.start_feature(mode)
    target.write("a.py", source)
    target.write("tool", f"#!/usr/bin/env python3\n{source}")
    target.advance(mode)
    result = target.judge(mode, "--json")
    assert result.returncode == 1
    hard = [(item["rule"], item["path"], item["line"]) for item in report(result)["findings"] if item["rule"].startswith("security.")]
    assert sorted(hard) == [(rule, "a.py", line), (rule, "tool", line + 1)]


@pytest.mark.parametrize(
    "source",
    [
        f"{GUARDED_IMPORT.format('os')}os.system('ls')\n",
        f"{GUARDED_IMPORT.format('os')}print(os.getcwd())\n",
        "eval = eval\nX = eval('1')\n",
        "import os\n\n\ndef f(u, os):\n    os.system(u)\n\n\nprint(os, f)\n",
    ],
    ids=["literal", "safe-call", "literal-eval", "parameter"],
)
def test_hard_rules_leave_a_harmless_call_through_a_name_bound_twice(target, mode, source):
    target.write("seed.py", "x = 1\n")
    target.start_feature(mode)
    target.write("a.py", source)
    target.advance(mode)
    assert [rule for rule in rule_ids(target.judge(mode, "--json")) if rule.startswith("security.")] == []


def test_a_call_is_one_finding_when_ruff_runs_more_than_once(target, tmp_path):
    rules = rules_copy(tmp_path / "rules")
    edit_yaml(rules / "limits.yml", lambda document: document.update(argv_max_bytes=1))
    names = ["a.py", "b.py"]
    for name in names:
        target.write(name, f"{GUARDED_IMPORT.format('os')}os.system(input())\n")
    target.stage()
    findings = report(target.check("--staged", "--json", "--rules", str(rules)))["findings"]
    assert sorted((item["path"], item["line"]) for item in findings if item["rule"] == SHELL_RULE) == [(name, 5) for name in names]


@pytest.mark.parametrize("name", [EVAL_RULE, SHELL_RULE, TLS_RULE])
def test_every_function_of_calls_is_one_ruff_reports_under_the_same_rule(tmp_path, name):
    arguments = {"open_argument": "u", "unverified": "u, verify=False", "always": ""}
    settings = next(rule["enforcer"]["python"] for rule in catalogue() if rule["id"] == name)
    named = [(function, arguments[condition]) for condition, functions in settings["calls"].items() for function in functions]
    lines = [f"import {function.rpartition('.')[0]}; {function}({given})" for function, given in named]
    (tmp_path / "a.py").write_text("\n".join([*lines, ""]), encoding="utf-8")
    found = raw_tool(tmp_path, "ruff", "check", "--isolated", "--select", ",".join(settings["codes"]), "--output-format", "json", "a.py")
    reported = {item["location"]["row"] for item in json.loads(found.stdout)}
    assert reported >= set(range(1, len(lines) + 1))


def test_hard_noqa_ignored(target):
    source = "X = eval(input())  # noqa: S307\n"
    target.write("seed.py", "x = 1\n")
    target.commit()
    target.write("a.py", source)
    target.stage()
    result = target.check("--staged", "--json")
    assert result.returncode == 1
    assert EVAL_RULE in rule_ids(result)
    control = raw_tool(target.path, "ruff", "check", "--isolated", "--select", "S307", "a.py")
    assert control.returncode == 0


@pytest.mark.parametrize(
    ("name", "pragma_source"),
    [
        ("a.py", "x = 1  # noqa\n"),
        ("a.py", "x = 1  # NOQA\n"),
        ("a.py", "x = 1  # NoQa: E501\n"),
        ("a.py", "# ruff: noqa\nx = 1\n"),
        ("a.py", "# flake8: noqa\nx = 1\n"),
        ("a.py", "# ruff: disable[S307]\nx = 1\n"),
        ("s.sh", "#!/bin/bash\n# shellcheck disable=SC2086\necho hi\n"),
        ("a.py", "#lizard forgives\nx = 1\n"),
        ("a.py", "# ast-grep-ignore\nx = 1\n"),
        ("Dockerfile", "FROM debian:13\n# hadolint ignore=DL3008\nRUN true\n"),
        ("Dockerfile", "FROM debian:13\n# hadolint shell=powershell\nRUN true\n"),
        ("Dockerfile", "# hadolint global ignore=DL3008\nFROM debian:13\n"),
        ("Dockerfile", "\N{ZERO WIDTH NO-BREAK SPACE}# hadolint shell=powershell\nFROM debian:13\n"),
        ("a.py", "x = 1  # gitleaks:allow\n"),
    ],
    ids=[
        "noqa",
        "noqa-upper",
        "noqa-mixed",
        "ruff-file",
        "flake8-file",
        "ruff-disable",
        "shellcheck",
        "lizard",
        "ast-grep",
        "hadolint-ignore",
        "hadolint-shell",
        "hadolint-global",
        "hadolint-shell-bom",
        "gitleaks-allow",
    ],
)
def test_pragma_added(target, name, pragma_source):
    target.write("seed.py", "x = 1\n")
    target.commit()
    target.write(name, pragma_source)
    target.stage()
    result = target.check("--staged", "--json")
    assert result.returncode == 1
    assert PRAGMA_RULE in rule_ids(result)


def test_pragma_legacy_passes_and_string_is_no_pragma(target):
    target.write("a.py", "x = 1  # noqa\n")
    target.commit()
    target.write("a.py", "x = 1  # noqa\ny = 2\n")
    target.stage()
    assert target.check("--staged").returncode == 0
    target.write("b.py", 'z = "# noqa"\n')
    target.stage()
    assert target.check("--staged").returncode == 0


@pytest.mark.parametrize(
    ("name", "first_line"),
    [
        ("tool", "#!/usr/bin/env python3"),
        ("tool", "#!/usr/bin/python3.12"),
        ("tool", "#!/usr/bin/env -S python3 -u"),
        ("tool", "#!/usr/bin/env -Spython3"),
        ("tool", "#!/usr/bin/env -u NAME python3"),
        ("tool", "#! /usr/bin/python"),
        ("tool", "#!/usr/bin/pypy3"),
        ("tool.v2", "#!/usr/bin/env python3"),
        ("tool.txt", "#!/usr/bin/python3"),
    ],
    ids=[
        "env",
        "versioned",
        "env-S",
        "env-S-attached",
        "env-u",
        "blank-after-marker",
        "pypy",
        "unknown-suffix",
        "txt-suffix",
    ],
)
def test_hard_rule_reaches_every_python_interpreter_line(target, name, first_line):
    target.write("seed.py", "x = 1\n")
    target.commit()
    target.write(name, f"{first_line}\nX = eval(input())\n")
    target.stage()
    result = target.check("--staged", "--json")
    assert result.returncode == 1
    assert EVAL_RULE in rule_ids(result)


def test_s603_and_s607_are_not_hard():
    for rule in catalogue():
        if rule.get("hard"):
            enforcer = rule["enforcer"]
            for settings in enforcer.values() if isinstance(enforcer, dict) else ():
                codes = settings.get("codes", ())
                assert "S603" not in codes
                assert "S607" not in codes


def history_rules(directory) -> None:
    add_rules(
        directory,
        [
            {
                "id": "security.fixture-token",
                "severity": "critical",
                "summary": "Fixture token",
                "hard": True,
                "history": True,
                "enforcer": {"python": {"tool": "rg", "pattern": "FIXTURETOKEN[0-9]+"}},
            }
        ],
    )


def test_history_rule_scans_every_commit_and_prints_only_the_sha(target, tmp_path):
    rules = rules_copy(tmp_path / "rules")
    history_rules(rules)
    target.write("a.py", "x = 1\n")
    target.commit()
    target.git("checkout", "-q", "-b", "feature")
    target.write("a.py", 'x = "FIXTURETOKEN123"\n')
    added = target.commit(COMMIT_MESSAGE_CANARY)
    target.write("a.py", "x = 1\n")
    target.commit("removed again")
    result = target.check("--base", "main", "--json", "--rules", str(rules))
    assert result.returncode == 1
    findings = report(result)["findings"]
    assert [(item["rule"], item["commit"]) for item in findings] == [
        ("security.fixture-token", added)
    ]
    for flags in (("--json",), ()):
        output = target.check("--base", "main", *flags, "--rules", str(rules))
        combined = output.stdout + output.stderr
        assert added in combined
        for canary in (AUTHOR_NAME, AUTHOR_EMAIL, COMMIT_MESSAGE_CANARY, "FIXTURETOKEN123"):
            assert canary not in combined
    log = target.git("log", "--format=%an %ae %s").stdout
    assert AUTHOR_NAME in log
    assert COMMIT_MESSAGE_CANARY in log


def test_history_rule_covers_a_merge_commit(target, tmp_path):
    rules = rules_copy(tmp_path / "rules")
    history_rules(rules)
    target.write("a.py", "x = 1\n")
    target.commit()
    target.git("checkout", "-q", "-b", "side")
    target.write("b.py", "y = 1\n")
    target.commit()
    target.git("checkout", "-q", "-b", "feature", "main")
    target.git("merge", "-q", "--no-commit", "--no-ff", "side")
    target.write("c.py", 'z = "FIXTURETOKEN123"\n')
    target.stage()
    target.git("commit", "-q", "-m", "evil merge")
    merge = target.git("rev-parse", "HEAD").stdout.strip()
    target.write("c.py", "z = 1\n")
    target.commit()
    result = target.check("--base", "main", "--json", "--rules", str(rules))
    assert result.returncode == 1
    assert [item["commit"] for item in report(result)["findings"]] == [merge]


def test_history_names_an_oversized_code_file_added_and_removed(target, tmp_path):
    rules = rules_copy(tmp_path / "rules")
    history_rules(rules)
    edit_yaml(rules / "limits.yml", lambda document: document.update(blob_max_bytes=128))
    target.write("a.py", "x = 1\n")
    target.commit()
    target.git("checkout", "-q", "-b", "feature")
    target.write("big.py", "# pad\n" * 30 + 'x = "FIXTURETOKEN123"\n')
    added = target.commit()
    target.git("rm", "-q", "big.py")
    target.commit()
    result = target.check("--base", "main", "--json", "--rules", str(rules))
    assert result.returncode == 1
    findings = report(result)["findings"]
    assert [(item["rule"], item["path"], item["commit"]) for item in findings] == [
        (OVERSIZED_RULE, "big.py", added)
    ]
