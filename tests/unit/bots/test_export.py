from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from quality import QualityError
from quality.bots.export import drifted, execute_export, render
from tests.unit.bots.support import RULES, catalogue

QUALITY_PATHS = [
    ".github/workflows/quality.yml",
    "pyproject.toml",
    "service/compose.yml",
    "service/web/Dockerfile",
    "service/web/Dockerfile.dockerignore",
    "service/web/requirements.txt",
    "tests/service/requirements.txt",
    "src/quality/cli.py",
]
DEPENDABOT_REFERENCE = """version: 2

updates:
  - package-ecosystem: "pip"
    directories:
      - "/"
      - "/service/web"
      - "/tests/service"
    schedule:
      interval: "weekly"
    open-pull-requests-limit: 0
    groups:
      pip-security:
        applies-to: security-updates
        patterns: ["*"]

  - package-ecosystem: "github-actions"
    directories:
      - "/"
    schedule:
      interval: "weekly"
    groups:
      github-actions:
        applies-to: version-updates
        patterns: ["*"]

  - package-ecosystem: "docker"
    directories:
      - "**/*"
    schedule:
      interval: "weekly"
    groups:
      docker:
        applies-to: version-updates
        patterns: ["*"]

  - package-ecosystem: "docker-compose"
    directories:
      - "**/*"
    exclude-paths:
      - "*.j2"
      - "**/*.j2"
    schedule:
      interval: "weekly"
    groups:
      docker-compose:
        applies-to: version-updates
        patterns: ["*"]
"""
CODERABBIT_REFERENCE = "---\ninheritance: true\nreviews:\n  auto_review:\n    drafts: true\n"


def test_dependabot_export_reproduces_the_reference_of_the_quality_repository():
    path, text = render(catalogue(), "dependabot", QUALITY_PATHS)
    assert path == ".github/dependabot.yml"
    assert text == DEPENDABOT_REFERENCE


def test_coderabbit_export_reproduces_the_reference():
    assert render(catalogue(), "coderabbit", []) == (".coderabbit.yaml", CODERABBIT_REFERENCE)


def test_dependabot_export_keeps_only_ecosystems_with_a_manifest():
    text = render(catalogue(), "dependabot", ["web/package.json", "go.mod"])[1]
    document = yaml.safe_load(text)
    assert [(entry["package-ecosystem"], entry["directories"]) for entry in document["updates"]] == [
        ("npm", ["/web"]),
        ("gomod", ["/"]),
    ]
    assert all(entry["open-pull-requests-limit"] == 0 for entry in document["updates"])
    assert yaml.safe_load(render(catalogue(), "dependabot", ["README.md"])[1]) == {"version": 2, "updates": []}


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
    assert (root / ".coderabbit.yaml").read_text(encoding="utf-8") == CODERABBIT_REFERENCE
    assert (root / ".github" / "dependabot.yml").read_text(encoding="utf-8").startswith("version: 2\n")


def test_unknown_export_is_refused():
    with pytest.raises(QualityError, match="quality export knows coderabbit, dependabot"):
        render(catalogue(), "renovate", [])
