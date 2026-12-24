import pytest

LONG_NUMBER = "0x" + "f" * 5000
QUICK = ("--rule", "clean.comment", "--rule", "clean.tool-pragma", "--rule", "repo.agents.guide")
CLEAN = {
    ".quality/scanning.yml": "tools:\n  ruff: {enabled: true, reason: wanted}\n",
    ".quality/agents.yml": "open_secrets:\n- {name: TOKEN, reason: read by all}\n",
    ".quality/comments.yml": "directives:\n- {tool: own, spellings: ['own:\\s*\\w+'], languages: [python]}\n",
    ".qualityignore.yml": "- {rule: clean.comment, paths: [a.py], reason: wanted}\n",
}
HOSTILE = {
    "long number, scanning": (".quality/scanning.yml", f"tools:\n  ? {LONG_NUMBER}\n  : 1\n", "line 2: a number of 5002 characters"),
    "long number, agents": (".quality/agents.yml", f"? {LONG_NUMBER}\n: 1\n", "line 1: a number of 5002 characters"),
    "mixed keys": (".quality/comments.yml", "1: a\nb: c\n", "top level has unknown keys [1, 'b']"),
    "list in a list": (".quality/comments.yml", "directives:\n- {spellings: [a], languages: [[python]]}\n", "directives[0] languages must be a list of"),
    "null as key": (".quality/scanning.yml", "tools:\n  null: {enabled: true, reason: x}\n", "tools: the name null is no text; put it in quotes"),
    "date as text": (".qualityignore.yml", "- {rule: 2020-01-01, reason: x}\n", "entry 1 needs a non-empty rule"),
    "no such time": (".qualityignore.yml", "- {rule: !!timestamp later, reason: x}\n", "not valid YAML"),
    "list as mapping": (".quality/scanning.yml", "tools: !!map [a]\n", "is not valid YAML"),
    "10,000 lists": (".quality/comments.yml", "[" * 10_000 + "]" * 10_000, "line 1: the file holds more than 2000 keys and values"),
    "1,000 lists": (".quality/comments.yml", "[" * 1_000 + "]" * 1_000, "is not valid YAML"),
    "large map": (".quality/scanning.yml", "tools:\n" + "".join(f"  tool{number}: 1\n" for number in range(513)), "line 2: a mapping holds 513 entries"),
    "large file": (".quality/scanning.yml", "#" * 524_289, "holds more than 524288 bytes"),
}


def with_file(target, path: str, content: str):
    target.write("a.py", "x = 1  # own: note\n")
    target.write("AGENTS.md", "# Agents\n")
    target.write(path, content)
    target.commit()
    return target.check("--all", *QUICK)


@pytest.mark.parametrize("path", CLEAN)
def test_a_clean_settings_file_stops_no_check(target, path):
    result = with_file(target, path, CLEAN[path])
    assert result.returncode in (0, 1), result.stderr
    assert "quality: " not in result.stderr


@pytest.mark.parametrize("name", HOSTILE)
def test_a_hostile_settings_file_stops_the_check_with_its_name(target, name):
    path, content, reason = HOSTILE[name]
    result = with_file(target, path, content)
    assert result.returncode == 2
    said = result.stderr.splitlines()[-1]
    assert said.startswith(f"quality: error: {path}")
    assert reason in said


def test_a_settings_file_over_a_limit_stops_the_check_before_a_rule_that_reads_it_as_yaml(target):
    target.write("a.yml", "a: 1\n")
    target.write(".quality/ports.yml", "a:\n" + "".join(f"  k{number}: 1\n" for number in range(513)))
    target.commit()
    result = target.check("--all", "--rule", "coding.syntax-error")
    assert result.returncode == 2
    assert result.stderr.splitlines()[-1].startswith("quality: error: .quality/ports.yml line 2: a mapping holds 513 entries")
