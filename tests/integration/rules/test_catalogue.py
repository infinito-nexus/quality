import json
import re

import pytest
import yaml

from quality import QualityError
from quality.adapters import astgrep
from quality.report import BLOCKER_SEVERITY
from quality.ruledata import LENSES, build_rule, load, read_yaml
from tests.integration.support import (
    ROOT,
    RULES,
    add_rules,
    catalogue,
    coverage,
    quality,
    rules_copy,
    rules_without_tool,
)

PREFIXES = ("security.", "coding.", "clean.", "legal.", "architecture.", "test.", "version.", "repo.", "ux.", "convention.")
PRINT_CALL = {"python": {"tool": "ruff", "codes": ["T201"]}}

LIMIT_LEAK = re.compile(r"500|(?<!\.)MAX_")
CORE_COUPLING = re.compile(r"utils\.cache|PROJECT_ROOT")
AST_GREP = RULES / "ast-grep"
LONG = 1000
CENSUS = {
    "python": ("a.py", "x = 1\n"),
    "yaml": ("a.yml", "a: 1\n"),
    "markdown": ("README.md", "# Title\n"),
    "javascript": ("a.js", "const a = 1;\n"),
    "typescript": ("a.ts", "const a: number = 1;\n"),
    "tsx": ("a.tsx", "const a = <b />;\n"),
    "jinja": ("t.txt.j2", "{{ a }}\n"),
    "shell": ("a.sh", "#!/bin/bash\ntrue\n"),
    "json": ("a.json", "{}\n"),
    "env": (".env", "A=1\n"),
    "conf": ("app.conf", "a = 1\n"),
    "ini": ("a.ini", "[a]\nb = 1\n"),
    "nginx": ("nginx.conf", "events {}\n"),
    "workflow": (".github/workflows/ci.yml", "on: push\n"),
    "dockerfile": ("Dockerfile", "FROM scratch\n"),
    "html": ("a.html", "<p>a</p>\n"),
    "css": ("a.css", "a { color: red; }\n"),
    "sql": ("a.sql", "SELECT 1;\n"),
    "toml": ("a.toml", "a = 1\n"),
    "php": ("a.php", "<?php\necho 1;\n"),
    "make": ("Makefile", "all:\n\ttrue\n"),
    "ruby": ("a.rb", "puts 1\n"),
    "rust": ("a.rs", "fn main() {}\n"),
    "xml": ("a.xml", "<a/>\n"),
    "nix": ("a.nix", "{ }\n"),
    "systemd": ("a.service", "[Unit]\nDescription=a\n"),
    "tex": ("a.tex", "\\relax\n"),
    "lua": ("a.lua", "print(1)\n"),
    "hcl": ("main.tf", "locals {}\n"),
}


def test_catalogue_schema():
    rules = catalogue()
    assert rules
    for rule in rules:
        assert {"id", "severity", "summary", "enforcer"} <= set(rule), rule.get("id")
        assert rule["id"].startswith(PREFIXES), rule["id"]


def test_every_counted_rule_names_a_lens():
    rules = catalogue()
    counted = [rule for rule in rules if "architecture" in rule]
    assert [rule["id"] for rule in counted if "lens" not in rule] == []
    assert {rule["lens"] for rule in rules if "lens" in rule} <= set(LENSES)
    assert counted
    assert all(isinstance(rule["architecture"], int) and rule["architecture"] > 0 for rule in counted)


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ({"architecture": 10}, "sets architecture without lens"),
        ({"lens": "SOLID"}, "names a lens outside"),
        ({"lens": "SRP", "architecture": 0}, "positive integer"),
        ({"lens": "SRP", "architecture": True}, "positive integer"),
        ({"lens": "SRP", "architecture": "10"}, "positive integer"),
        ({"legal": 0}, "sets legal other than a positive integer"),
        ({"legal": False}, "sets legal other than a positive integer"),
        ({"legal": "25"}, "sets legal other than a positive integer"),
        ({"ux": 0}, "sets ux other than a positive integer"),
    ],
)
def test_malformed_architecture_raises(extra: dict, message: str):
    raw = {"id": "coding.print-call", "severity": "low", "summary": "s", "enforcer": PRINT_CALL, **extra}
    with pytest.raises(QualityError, match=message):
        build_rule(raw, "fixture.yml", {})


def legal_weights(rules: list) -> dict:
    """
    Returns:
        The legal weights the rules of each severity carry.
    """
    weights = {}
    for rule in rules:
        if "legal" in rule:
            weights.setdefault(rule["severity"], set()).add(rule["legal"])
    return weights


def test_only_legal_rules_carry_a_legal_weight():
    rules = catalogue()
    weighed = {rule["id"] for rule in rules if "legal" in rule}
    assert weighed and weighed == {rule["id"] for rule in rules if rule["id"].startswith("legal.")}


def test_exactly_the_ux_rules_carry_a_ux_weight():
    rules = catalogue()
    weighed = {rule["id"] for rule in rules if "ux" in rule}
    assert weighed and weighed == {rule["id"] for rule in rules if rule["id"].startswith("ux.")}


def test_legal_weights_follow_the_severity_and_blockers_weigh_most():
    weights = legal_weights(catalogue())
    assert all(len(weight) == 1 for weight in weights.values()), weights
    blocker = weights.pop(BLOCKER_SEVERITY)
    assert weights and min(blocker) > max(max(weight) for weight in weights.values())


def test_lens_without_architecture_is_valid():
    raw = {"id": "coding.print-call", "severity": "low", "summary": "s", "enforcer": PRINT_CALL, "lens": "KISS/YAGNI"}
    rule = build_rule(raw, "fixture.yml", {})
    assert (rule.lens, rule.architecture) == ("KISS/YAGNI", None)


def test_architecture_without_lens_fails_closed(target, tmp_path):
    rules = rules_copy(tmp_path / "rules")
    weighed = {"id": "coding.print-call", "severity": "low", "summary": "s", "enforcer": PRINT_CALL, "architecture": 10}
    add_rules(rules, [weighed])
    target.write("a.py", "x = 1\n")
    target.commit()
    result = target.check("--all", "--rules", str(rules))
    assert result.returncode == 2
    assert "coding.print-call sets architecture without lens" in result.stderr


def test_unknown_runner_enforcer_fails_closed(target, tmp_path):
    rules = rules_copy(tmp_path / "rules")
    add_rules(rules, [{"id": "clean.typo", "severity": "low", "summary": "s", "enforcer": "size-gaurd"}])
    target.write("a.py", "x = 1\n")
    target.commit()
    result = target.check("--all", "--rules", str(rules))
    assert result.returncode == 2
    assert "clean.typo" in result.stderr


def test_duplicate_rule_id_fails_closed(target, tmp_path):
    rules = rules_copy(tmp_path / "rules")
    add_rules(rules, [{"id": "clean.folder-items", "severity": "low", "summary": "s", "enforcer": "folder-items"}])
    target.write("a.py", "x = 1\n")
    target.commit()
    result = target.check("--all", "--rules", str(rules))
    assert result.returncode == 2
    assert "duplicate rule id clean.folder-items" in result.stderr


def test_no_limit_or_core_coupling_in_runner():
    sources = sorted((ROOT / "src").rglob("*.py"))
    assert sources
    for path in sources:
        text = path.read_text(encoding="utf-8")
        assert not LIMIT_LEAK.search(text), path
        assert not CORE_COUPLING.search(text), path
    for path in sorted((ROOT / "rules").glob("*.yml")):
        assert not CORE_COUPLING.search(path.read_text(encoding="utf-8")), path


def test_coverage_census(target):
    for path, text in CENSUS.values():
        target.write(path, text)
    target.commit()
    kinds = coverage(target.path)["kinds"]
    for kind in CENSUS:
        assert kind in kinds, kind
        assert kinds[kind]["rules"], kind


def test_coverage_names_gaps(target, tmp_path):
    target.write("README.md", "# Title\n")
    target.write("settings.toml", "a = 1\n")
    target.write("data.xyz", "x\n")
    target.write("LICENSE", "MIT\n")
    target.write("a.py", "x = 1\n")
    target.commit()
    assert coverage(target.path)["gaps"] == ["unclassified *.xyz", "unclassified LICENSE"]
    without_rg = rules_without_tool(tmp_path / "rules", "rg")
    assert coverage(target.path, "--rules", str(without_rg))["gaps"] == [
        "toml",
        "unclassified *.xyz",
        "unclassified LICENSE",
    ]
    text = quality(target.path, "coverage", "--rules", str(without_rg))
    assert text.returncode == 0, text.stderr
    assert "toml (1 files): no rules" in text.stdout
    assert text.stdout.splitlines()[-1].endswith(
        "without rules: toml, unclassified *.xyz, unclassified LICENSE"
    )


@pytest.mark.parametrize(
    ("name", "running"),
    [("deploy.sh", {"coding.reads-text", "coding.parses-file"}), ("deploy.sh.j2", {"coding.reads-text"})],
    ids=["script", "template"],
)
def test_coverage_lists_only_rules_that_run(target, tmp_path, name, running):
    rules = rules_copy(tmp_path / "rules")
    enforcers = {
        "coding.reads-text": {"tool": "rg", "pattern": "greeting"},
        "coding.parses-file": {"builtin": "shell-not-executable", "parses": True, "folders": ["bin"]},
    }
    add_rules(rules, [{"id": rule, "severity": "low", "summary": "s", "enforcer": {"shell": settings}} for rule, settings in enforcers.items()])
    target.write(name, "#!/bin/bash\necho {{ greeting }}\n")
    target.commit()
    listed = coverage(target.path, "--rules", str(rules))["kinds"]["shell"]["rules"]
    assert enforcers.keys() & set(listed) == running


def ast_grep_documents(language: str) -> list:
    (path,) = AST_GREP.glob(f"*/{language}.yml")
    return list(yaml.safe_load_all(path.read_text(encoding="utf-8")))


def ast_grep_bindings() -> set:
    found = set()
    for rule in catalogue():
        enforcer = rule["enforcer"]
        for settings in enforcer.values() if isinstance(enforcer, dict) else ():
            if settings.get("tool") == "ast-grep":
                found.add((rule["id"], settings["language"]))
    return found


def prefixes(documents: list) -> set:
    return {document["id"].split("/", 1)[0] for document in documents}


def test_ast_grep_rule_files_match_the_catalogue():
    bindings = ast_grep_bindings()
    languages = {language for _, language in bindings}
    assert sorted(path.stem for path in AST_GREP.glob("*/*.yml") if path.name != astgrep.SHARED_FILE) == sorted(languages)
    assert (AST_GREP / astgrep.SHARED_FILE).is_file()
    assert all(path.name == astgrep.SHARED_FILE for path in AST_GREP.glob("*.yml"))
    shared = yaml.safe_load((AST_GREP / astgrep.SHARED_FILE).read_text(encoding="utf-8"))
    assert set(shared["languages"]) == languages
    settings = load(RULES).tool("ast-grep")
    for language in languages:
        own = ast_grep_documents(language)
        bound = {rule for rule, where in bindings if where == language}
        assert {document["language"] for document in own} == ({language} if bound - prefixes(shared["documents"]) else set())
        assert not prefixes(own) & prefixes(shared["documents"]), language
        assert prefixes(own) <= bound, language
        composed = astgrep.composed(AST_GREP, language, settings)
        assert bound <= prefixes(composed), language
        assert '"@' not in json.dumps(composed), language


def test_no_document_stands_in_two_languages_of_one_folder():
    places = {}
    for path in AST_GREP.glob("*/*.yml"):
        for document in ast_grep_documents(path.stem) if path.name != astgrep.SHARED_FILE else ():
            text = json.dumps({key: value for key, value in document.items() if key not in {"id", "language"}}, sort_keys=True)
            places.setdefault((path.parent.name, *prefixes([document]), text), []).append(path.stem)
    assert {rule: sorted(stems) for (_folder, rule, text), stems in places.items() if len(stems) > 1 and len(text) > LONG} == {}


def folder_shares() -> list:
    shares = [(path.parent, document) for path in sorted(AST_GREP.glob(f"*/{astgrep.SHARED_FILE}")) for document in read_yaml(path)["documents"]]
    return [pytest.param(folder, language, document, id=f"{language}-{document['id']}") for folder, document in shares for language in document["languages"]]


@pytest.mark.parametrize("folder, language, document", folder_shares())
def test_a_folder_shares_a_document_with_the_grammars_beside_it(folder, language, document):
    composed = {found["id"]: found for found in astgrep.composed(AST_GREP, language, load(RULES).tool("ast-grep"))}
    assert (folder / f"{language}.yml").is_file()
    assert document["id"] not in [found["id"] for found in ast_grep_documents(language)]
    assert composed[document["id"]] == {**{key: value for key, value in document.items() if key != "languages"}, "language": language}
    assert (*prefixes([document]), language) in ast_grep_bindings()


@pytest.mark.parametrize(
    "path",
    [*sorted(RULES.glob("*.yml")), *sorted(AST_GREP.glob(f"**/{astgrep.SHARED_FILE}"))],
    ids=lambda path: str(path.relative_to(RULES)),
)
def test_rule_data_reads_alike_with_its_loader_and_the_pure_python_one(path):
    assert read_yaml(path) == yaml.safe_load(path.read_bytes())
