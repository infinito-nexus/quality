from tests.integration.support import quality, report

MISSING = "repo.bots.missing-config"
DRIFT = "repo.bots.config-drift"
COVERAGE = "repo.bots.dependabot-coverage"
VISIBILITY_NOTE = (
    "not_covered: repo.bots.missing-config: coderabbit: "
    "the visibility is unknown without `quality check --github` and a token"
)
OWNERS = "* @infinito-nexus/maintainers\n"
GITHUB_REMOTE = "git@github.com:example/app.git"
NOT_ON_GITHUB = "no github.com remote, so the GitHub bots do not apply"


def on_github(target) -> None:
    target.git("remote", "add", "origin", GITHUB_REMOTE)


def bot_findings(result) -> list:
    return sorted((item["rule"], item["path"]) for item in report(result)["findings"] if item["rule"].startswith("repo.bots."))


def exported(target, name: str) -> str:
    result = quality(target.path, "export", name)
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_repository_without_bot_files_misses_dependabot_and_codeowners(target):
    on_github(target)
    target.write("app.py", "x = 1\n")
    target.commit()
    result = target.check("--all", "--json")
    assert bot_findings(result) == [(MISSING, ".github/CODEOWNERS"), (MISSING, ".github/dependabot.yml")]
    assert VISIBILITY_NOTE in report(result)["notes"]


def test_repository_without_github_remote_gets_no_bot_finding(target):
    target.git("remote", "add", "origin", "https://git.example.org/example/app.git")
    target.write("app.py", "x = 1\n")
    target.commit()
    result = target.check("--all", "--json", "--github")
    assert bot_findings(result) == []
    notes = report(result)["notes"]
    for rule in (MISSING, DRIFT, "repo.bots.missing-evidence", "repo.bots.setting-off"):
        assert f"not_covered: {rule}: {NOT_ON_GITHUB}" in notes


def test_exported_files_are_clean_and_an_edit_drifts(target):
    on_github(target)
    target.write("pyproject.toml", "[project]\nname = 'x'\n")
    target.write(".github/CODEOWNERS", OWNERS)
    target.commit()
    target.write(".github/dependabot.yml", exported(target, "dependabot"))
    target.commit()
    assert bot_findings(target.check("--all", "--json")) == []
    target.git("checkout", "-q", "-b", "feature")
    target.write(".github/dependabot.yml", "version: 2\nupdates: []\n")
    target.commit()
    assert bot_findings(target.check("--base", "main", "--json")) == [(DRIFT, ".github/dependabot.yml"), (COVERAGE, "pyproject.toml")]


def test_export_write_puts_the_file_at_its_path(target):
    target.write("Dockerfile", "FROM scratch\n")
    target.commit()
    result = quality(target.path, "export", "dependabot", "--write")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "quality: wrote .github/dependabot.yml\n"
    assert (target.path / ".github/dependabot.yml").read_text(encoding="utf-8") == exported(target, "dependabot")


def test_unchanged_missing_file_is_not_new_on_a_branch(target):
    on_github(target)
    target.write("app.py", "x = 1\n")
    target.commit()
    target.git("checkout", "-q", "-b", "feature")
    target.write("other.py", "y = 2\n")
    target.commit()
    assert bot_findings(target.check("--base", "main", "--json")) == []
    target.write("third.py", "z = 3\n")
    target.stage()
    assert bot_findings(target.check("--staged", "--json")) == []


def test_disabled_bot_is_not_covered_and_an_entry_without_reason_exits_2(target):
    on_github(target)
    target.write("app.py", "x = 1\n")
    target.write(".github/CODEOWNERS", OWNERS)
    target.write(".quality/scanning.yml", "tools:\n  dependabot: {enabled: false, reason: renovate keeps the pins}\n")
    target.commit()
    result = target.check("--all", "--json")
    assert bot_findings(result) == []
    assert (
        "not_covered: repo.bots.missing-config: dependabot: disabled in .quality/scanning.yml: renovate keeps the pins"
        in report(result)["notes"]
    )
    target.write(".quality/scanning.yml", "tools:\n  dependabot: {enabled: false}\n")
    target.commit()
    refused = target.check("--all", "--json")
    assert refused.returncode == 2
    assert "tools.dependabot is missing key 'reason'" in refused.stderr


def test_github_without_token_reports_every_online_rule_not_covered(target):
    on_github(target)
    target.write("app.py", "x = 1\n")
    target.commit()
    notes = report(target.check("--all", "--json", "--github"))["notes"]
    assert "not_covered: repo.bots.missing-evidence: no GITHUB_TOKEN or GH_TOKEN in the environment" in notes
    assert "not_covered: repo.bots.setting-off: no GITHUB_TOKEN or GH_TOKEN in the environment" in notes
    assert VISIBILITY_NOTE in notes


def test_an_update_taken_out_leaves_its_manifest_uncovered(target):
    held = "version: 2\nupdates:\n  - package-ecosystem: npm\n    directory: /web\n"
    target.write("web/package.json", "{}\n")
    target.write("old/go.mod", "module a\n")
    target.write(".github/dependabot.yml", held)
    target.commit()
    assert bot_findings(target.check("--all", "--json")) == [(COVERAGE, "old/go.mod")]
    target.git("checkout", "-q", "-b", "feature")
    target.write(".github/dependabot.yml", held.replace("/web", "/gone"))
    target.commit()
    assert bot_findings(target.check("--base", "main", "--json")) == [(COVERAGE, "web/package.json")]


def test_a_language_codeql_leaves_out_is_found_at_its_step(target):
    steps = "    steps:\n      - uses: github/codeql-action/init@v4\n        with:\n          languages: "
    text = f"on: push\njobs:\n  scan:\n    runs-on: ubuntu-24.04\n{steps}"
    target.write("app.py", "x = 1\n")
    target.write("run.go", "package main\n")
    target.write(".github/workflows/codeql.yml", f"{text}python,actions\n")
    target.commit()
    found = report(target.check("--all", "--json"))["findings"]
    assert [(item["path"], item["line"]) for item in found if item["rule"] == "repo.bots.codeql-languages"] == [(".github/workflows/codeql.yml", 6)]
    target.write(".github/workflows/codeql.yml", f"{text}python,actions,go\n")
    target.commit()
    assert bot_findings(target.check("--all", "--json")) == []
