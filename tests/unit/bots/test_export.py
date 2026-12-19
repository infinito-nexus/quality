from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from quality import QualityError
from quality.bots.catalogue import load_catalogue
from quality.bots.export import drifted, execute_export, render
from tests.unit.bots.support import RULES, catalogue, synthetic_rules

QUALITY_PATHS = [
    ".github/workflows/quality.yml",
    "pyproject.toml",
    "scripts/requirements.txt",
    "service/compose.yml",
    "service/web/Dockerfile",
    "service/web/Dockerfile.dockerignore",
    "service/web/requirements.txt",
    "tests/service/requirements.txt",
    "src/quality/cli.py",
]
ROOT = Path(__file__).resolve().parents[3]


def test_dependabot_export_reproduces_the_committed_file_of_the_quality_repository():
    path, text = render(catalogue(), "dependabot", QUALITY_PATHS)
    assert text == (ROOT / path).read_text(encoding="utf-8")


def test_coderabbit_export_reproduces_the_committed_file():
    path, text = render(catalogue(), "coderabbit", [])
    assert text == (ROOT / path).read_text(encoding="utf-8")


def test_dependabot_export_keeps_only_ecosystems_with_a_manifest(tmp_path):
    loaded = load_catalogue(synthetic_rules(tmp_path))
    text = render(loaded, "update-config", ["web/package.json", "go.mod"])[1]
    document = yaml.safe_load(text)
    assert [(entry["package-ecosystem"], entry["directories"]) for entry in document["updates"]] == [
        ("npm", ["/web"]),
        ("gomod", ["/"]),
    ]
    assert all(entry["open-pull-requests-limit"] == 0 for entry in document["updates"])
    assert all(entry["schedule"]["interval"] == "daily" for entry in document["updates"])
    assert yaml.safe_load(render(loaded, "update-config", ["README.md"])[1]) == {"version": 2, "updates": []}


def test_a_version_group_takes_only_the_grouped_update_types_and_a_security_group_none(tmp_path):
    loaded = load_catalogue(synthetic_rules(tmp_path))
    document = yaml.safe_load(render(loaded, "update-config", [".github/workflows/ci.yml", "go.mod"])[1])
    groups = {entry["package-ecosystem"]: entry["groups"] for entry in document["updates"]}
    assert groups["github-actions"]["github-actions"]["update-types"] == ["patch"]
    assert "update-types" not in groups["gomod"]["gomod-security"]
    assert [entry.get("open-pull-requests-limit") for entry in document["updates"]] == [0, None]


def test_a_version_update_waits_the_cooldown_days_and_a_security_update_none(tmp_path):
    loaded = load_catalogue(synthetic_rules(tmp_path))
    document = yaml.safe_load(render(loaded, "update-config", [".github/workflows/ci.yml", "go.mod"])[1])
    cooldowns = {entry["package-ecosystem"]: entry.get("cooldown") for entry in document["updates"]}
    assert cooldowns == {"gomod": None, "github-actions": {"default-days": 3}}


@pytest.mark.parametrize("value", ["0", "91", "'7'", "true", "2.5"], ids=["zero", "over-90", "string", "bool", "float"])
def test_a_cooldown_github_would_refuse_is_an_error_before_anything_is_written(tmp_path, value):
    rules = synthetic_rules(tmp_path)
    bots = rules / "bots.yml"
    bots.write_text(bots.read_text(encoding="utf-8").replace("cooldown_days: 3", f"cooldown_days: {value}"), encoding="utf-8")
    with pytest.raises(QualityError, match="cooldown_days must be a whole number from 1 to 90"):
        render(load_catalogue(rules), "update-config", [".github/workflows/ci.yml"])


def test_drift_compares_parsed_yaml():
    text = render(catalogue(), "coderabbit", [])[1]
    assert not drifted(text, b"inheritance: true\nreviews: {auto_review: {drafts: true}}\n")
    assert drifted(text, b"inheritance: true\nreviews: {auto_review: {drafts: false}}\n")
    assert drifted(text, b"reviews: [\n")


def test_repeated_key_is_drift_while_comments_and_formatting_are_not():
    text = render(catalogue(), "dependabot", ["pyproject.toml"])[1]
    assert not drifted(text, ("# managed by quality\n" + text.replace("\n\n", "\n")).encode("utf-8"))
    assert drifted(text, ("version: 1\n" + text).encode("utf-8"))
    assert drifted(text, text.replace('    schedule:\n', '    schedule:\n      interval: "daily"\n', 1).encode("utf-8"))


def export_into(monkeypatch, root: Path, name: str) -> int:
    repo = SimpleNamespace(root=str(root), index_entries=lambda: [SimpleNamespace(path="pyproject.toml")])
    monkeypatch.setattr("quality.environment.validated_path", lambda _environ: "")
    monkeypatch.setattr("quality.environment.open_repository", lambda *_args: repo)
    return execute_export(name, True, str(RULES), str(root))


def test_export_write_refuses_symlinks_and_rewrites_regular_files(monkeypatch, tmp_path):
    root, outside = tmp_path / "repo", tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (outside / "target.yaml").write_text("kept\n", encoding="utf-8")
    (root / ".coderabbit.yaml").symlink_to(outside / "target.yaml")
    (root / ".github").symlink_to(outside, target_is_directory=True)
    for name in ("coderabbit", "dependabot"):
        with pytest.raises(QualityError, match="refuses to write"):
            export_into(monkeypatch, root, name)
    assert (outside / "target.yaml").read_text(encoding="utf-8") == "kept\n"
    assert sorted(item.name for item in outside.iterdir()) == ["target.yaml"]
    (root / ".coderabbit.yaml").unlink()
    (root / ".github").unlink()
    (root / ".coderabbit.yaml").write_text("old\n", encoding="utf-8")
    assert export_into(monkeypatch, root, "coderabbit") == 0
    assert export_into(monkeypatch, root, "dependabot") == 0
    assert (root / ".coderabbit.yaml").read_text(encoding="utf-8") == render(catalogue(), "coderabbit", [])[1]
    assert (root / ".github" / "dependabot.yml").read_text(encoding="utf-8").startswith("version: 2\n")


def test_unknown_export_is_refused():
    with pytest.raises(QualityError, match="quality export knows coderabbit, dependabot"):
        render(catalogue(), "renovate", [])
