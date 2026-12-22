import pytest

from tests.integration.support import findings_of_rule

CASES = [
    ("coding.make-missing-target", "Makefile", ".PHONY: a\na:\n\t$(MAKE) gone\n", ".PHONY: a b\na:\n\t$(MAKE) b\nb:\n\techo\n", 3),
    ("coding.make-phony", "Makefile", "a:\n\techo\n", ".PHONY: a\na:\n\techo\n", 1),
    ("coding.make-phony", "rules.mk", ".PHONY: a gone\na:\n\techo\n", ".PHONY: a\na:\n\techo\n", 1),
    ("convention.make-target-order", "Makefile", "a:\nc:\nb:\n", "a:\nb:\nc:\n", 3),
    ("convention.make-comment-schema", "Makefile", "# Does a.\n# And more.\na:\n", "# Does a.\n# Note: more.\na:\n", 2),
    ("coding.env-file-syntax", "web.env", "A=1\nB: 2\n", "A=1\nB=2\n", 2),
    ("coding.env-file-syntax", ".env.production", "A=1 # one\n", "# one\nA=1\n", 1),
    ("coding.env-file-syntax", "roles/a/templates/env.j2", "A={{ a }}\nB: {{ b }}\n", "A={{ a }}\nB={{ b }}\n", 2),
    ("convention.env-key-order", "web.env", "B=1\nA=2\n", "A=2\nB=1\n", 2),
    ("convention.env-comment-lines", "web.env", "# one\n# two\nA=1\n", "# one\nA=1\n", 3),
    ("convention.env-comment-lines", "env/web.env", "A=1\n", "# one\nA=1\n", 1),
]


@pytest.mark.parametrize("case", CASES, ids=[f"{case[0]}-{index}" for index, case in enumerate(CASES)])
def test_a_source_rule_hits_its_line_and_not_the_control_nor_a_waived_line(target, case):
    rule, path, hit, clean, line = case
    target.write(path, hit)
    target.stage()
    assert findings_of_rule(target.check("--staged", "--json"), rule) == [(path, line)]
    target.write(path, clean)
    target.stage()
    assert findings_of_rule(target.check("--staged", "--json"), rule) == []
    target.write(path, hit)
    target.write(".qualityignore.yml", f"- rule: {rule}\n  paths: [{path}]\n  reason: kept as it is\n")
    target.stage()
    assert findings_of_rule(target.check("--staged", "--json"), rule) == []


def test_make_goals_of_scripts_and_workflows_are_looked_up_in_the_makefile(target):
    target.write("Makefile", ".PHONY: build\nbuild:\n\techo\n")
    target.write("run.sh", "#!/bin/bash\nmake build\nmake gone\nmake gone # nocheck: coding.make-missing-target -- made by the next release\n")
    target.write(".github/workflows/ci.yml", "on: push\njobs:\n  a:\n    runs-on: ubuntu-24.04\n    steps:\n      - run: make build\n      - run: make gone\n")
    target.write("tools/makefile/helper.py", "def b():\n    return 1\n")
    target.write("Makefile.j2", "{{ name }}:\n\t$(MAKE) gone\n")
    target.stage()
    result = target.check("--staged", "--json")
    assert findings_of_rule(result, "coding.make-missing-target") == [(".github/workflows/ci.yml", 7), ("run.sh", 3)]
    assert findings_of_rule(result, "coding.make-phony") == []


def test_a_file_of_another_format_is_no_env_file(target):
    target.write(".env.json", '{"a": 1}\n')
    target.write("env.md", "# Env\n")
    target.stage()
    assert findings_of_rule(target.check("--staged", "--json"), "coding.env-file-syntax") == []
