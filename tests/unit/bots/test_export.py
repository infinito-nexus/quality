from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from quality import QualityError
from quality.bots.catalogue import load_catalogue
from quality.bots.export import drifted, execute_export, render
from quality.ruledata import load
from tests.unit.bots.support import RULES, catalogue, synthetic_rules
from tests.unit.delivery.support import rows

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
COVERAGE = "repo.bots.dependabot-coverage"
CONFIG = ".github/dependabot.yml"


def samples() -> list:
    """
    Returns:
        (ecosystem, path) per manifest pattern the coverage rule knows.
    """
    rule = next(rule for rule in load(RULES).rules if rule.id == COVERAGE)
    patterns = rule.enforcer["any"]["ecosystems"].items()
    return [(name, one.lstrip("/").replace("*", "x")) for name, listed in patterns for one in listed if not one.startswith("!")]


def updates_for(paths: list) -> dict:
    updates = yaml.safe_load(render(catalogue(), "dependabot", paths)[1])["updates"]
    return {entry["package-ecosystem"]: entry["directories"] for entry in updates}


@pytest.mark.parametrize(("ecosystem", "path"), samples())
def test_the_export_leaves_no_manifest_of_the_coverage_rule_without_an_update(tmp_path, ecosystem, path):
    assert ecosystem in updates_for([path])
    files = {CONFIG: render(catalogue(), "dependabot", [path])[1], path: "a\n"}
    assert rows(tmp_path, COVERAGE, files, list(files)) == []


@pytest.mark.parametrize(
    ("paths", "expected"),
    [
        (["README.md", "src/a.py"], {}),
        (["node_modules/a/package.json", "Dockerfile.j2", "Dockerfile.dockerignore", ".cache/go.mod"], {}),
        (["pyproject.toml", "uv.lock", "web/requirements.txt"], {"pip": ["/web"], "uv": ["/"]}),
        (["package.json", "bun.lock"], {"bun": ["/"]}),
        (["pyproject.toml", "uv.lock", "packages/a/pyproject.toml"], {"uv": ["/"]}),
        (["web/package.json", "web/bun.lock", "web/app/package.json", "package.json"], {"npm": ["/"], "bun": ["/web"]}),
        (["package.json", "bun.lockb"], {"npm": ["/"]}),
        (["infra/a/main.tf", "infra/b/main.tf"], {"terraform": ["/infra/a", "/infra/b"]}),
        ([".devcontainer/api/devcontainer.json"], {"devcontainers": ["/"]}),
    ],
    ids=["no-manifest", "skipped", "uv-beside-pip", "bun-beside-npm", "uv-workspace", "bun-workspace", "bun-binary-lock", "folders", "devcontainers"],
)
def test_the_export_names_one_package_manager_per_folder(paths, expected):
    assert updates_for(paths) == expected


@pytest.mark.parametrize(
    ("before", "after", "message"),
    [
        ("      github-actions:\n", "      github-action:\n", "github-action is no ecosystem of repo.bots.dependabot-coverage"),
        ("      github-actions:\n        updates: version\n        directories", "      - name: github-actions\n        directories", "ecosystems must map"),
    ],
    ids=["unknown", "list"],
)
def test_settings_for_an_ecosystem_the_coverage_rule_does_not_know_are_refused(tmp_path, before, after, message):
    rules = synthetic_rules(tmp_path)
    bots = rules / "bots.yml"
    text = bots.read_text(encoding="utf-8")
    assert before in text
    bots.write_text(text.replace(before, after), encoding="utf-8")
    with pytest.raises(QualityError, match=message):
        render(load_catalogue(rules), "update-config", ["go.mod"])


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


@pytest.mark.parametrize("value", ["-1", "91", "'7'", "true", "2.5"], ids=["below-0", "over-90", "string", "bool", "float"])
def test_a_cooldown_github_would_refuse_is_an_error_before_anything_is_written(tmp_path, value):
    rules = synthetic_rules(tmp_path)
    bots = rules / "bots.yml"
    bots.write_text(bots.read_text(encoding="utf-8").replace("cooldown_days: 3", f"cooldown_days: {value}"), encoding="utf-8")
    with pytest.raises(QualityError, match="cooldown_days must be a whole number from 0 to 90"):
        render(load_catalogue(rules), "update-config", [".github/workflows/ci.yml"])


@pytest.mark.parametrize(
    ("before", "after", "drifts"),
    [
        ('interval: "weekly"', "interval: daily", False),
        ('interval: "weekly"', "interval: monthly", True),
        ('interval: "weekly"', "interval: cron\n      cronjob: '0 1 * * *'", True),
        ('interval: "weekly"', "interval: [daily]", True),
        ('interval: "weekly"', "interval: daily\n      timezone: UTC", True),
        ("default-days: 0", "default-days: 1", True),
        ("    cooldown:\n      default-days: 0\n", "", True),
        ('directories:\n      - "/"', 'directories:\n      - "/a"', True),
        ('update-types: ["minor", "patch"]', "update-types: [patch]", True),
        ("version: 2", "version: 2\nmulti-ecosystem-groups: {all: {schedule: {interval: daily}}}", True),
        ("version: 2", "version: 1", True),
    ],
    ids=["daily", "monthly", "cron", "list", "timezone", "waits", "waits-unnamed", "folder", "types", "groups", "version"],
)
def test_only_a_more_frequent_update_is_no_drift(before, after, drifts):
    text = render(catalogue(), "dependabot", ["pyproject.toml", ".github/workflows/ci.yml"])[1]
    assert before in text
    assert drifted(text, text.replace(before, after).encode("utf-8")) == drifts


@pytest.mark.parametrize("held", ["[]", "updates: 3", "updates: [3]", "version: 2\nupdates: []", "3"])
def test_a_file_of_another_shape_is_drift(held):
    text = render(catalogue(), "dependabot", ["pyproject.toml"])[1]
    assert drifted(text, held.encode("utf-8"))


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
    with pytest.raises(QualityError, match="no export named 'renovate'"):
        render(catalogue(), "renovate", [])
