from quality.adapters.base import Bound
from quality.adapters.builtin import run_builtin
from quality.export.render import render
from quality.ruledata import BUILTIN, rule_bindings
from quality.scanning import SCANNING_FILE
from quality.snapshot import Snapshot
from tests.unit.export.support import DATA, RULES, SETTINGS

RULE = "repo.tool-config-drift"


def drift(root, files: dict) -> list:
    """
    Args:
        root: Directory the snapshot lies in.
        files: Path to content of every file of the run.

    Returns:
        (path, rule) of each finding of the drift builtin.
    """
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    snapshot = Snapshot(root, dict.fromkeys(files), [], set(), DATA.kinds, set(), {}, None, {})
    rule = next(rule for rule in DATA.rules if rule.id == RULE)
    (binding,) = [item for item in rule_bindings(rule, DATA.kinds) if item.tool == BUILTIN]
    paths = list(files)
    item = Bound(binding, paths, {path: snapshot.kinds_of(path) for path in paths})
    hits = run_builtin(item, snapshot, {"rules_dir": RULES})
    assert all(hit.rule.id == RULE for hit in hits)
    return [hit.path for hit in hits]


def exported(name: str) -> str:
    return render(name, SETTINGS, DATA, None)


def test_matching_exports_pass(tmp_path):
    files = {
        path: exported(name) for path, name in (("ruff.toml", "ruff"), (".codacy.yml", "codacy"), (".lizard", "lizard"))
    }
    assert drift(tmp_path, files) == []


def test_differing_config_is_reported(tmp_path):
    stale = {
        "ruff.toml": exported("ruff") + "\n",
        ".prospector.yaml": exported("prospector") + "\n",
    }
    current = {".bandit.yml": exported("bandit")}
    assert drift(tmp_path, {**stale, **current}) == list(stale)


def test_opted_out_export_stays_quiet(tmp_path):
    files = {
        SCANNING_FILE: "tools:\n  codacy: {enabled: false, reason: Codacy runs its own engines here}\n",
        ".codacy.yml": "engines: {}\n",
    }
    assert drift(tmp_path, files) == []


def test_enabled_entry_still_compares(tmp_path):
    stale = {".codacy.yml": "engines: {}\n"}
    scanning = {SCANNING_FILE: "tools:\n  codacy: {enabled: true, reason: Codacy reviews every pull request}\n"}
    assert drift(tmp_path, {**scanning, **stale}) == list(stale)


def test_declared_docstring_style_decides_the_expected_export(tmp_path):
    styled = render("ruff", SETTINGS, DATA, "args-returns")
    declared = {SCANNING_FILE: "docstring_style: args-returns\n"}
    assert drift(tmp_path, {**declared, "ruff.toml": styled}) == []
    plain = {"ruff.toml": exported("ruff")}
    assert drift(tmp_path, {**declared, **plain}) == list(plain)
    assert drift(tmp_path, {"ruff.toml": styled}) == list(plain)


def test_nested_or_unrelated_files_are_not_compared(tmp_path):
    files = {"docs/ruff.toml": "x = 1\n", "a.py": "x = 1\n"}
    assert drift(tmp_path, files) == []
