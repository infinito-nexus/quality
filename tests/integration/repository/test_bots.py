from quality.bots.agents.online import AGENT_CHECKS
from quality.bots.automerge.online import ONLINE_CHECKS
from quality.bots.catalogue import MISSING_EVIDENCE, SETTING_OFF
from quality.ruledata import load
from tests.integration.support import RULES, quality, report

BOT_RULES = {rule.id: rule.enforcer for rule in load(RULES).rules if rule.id.startswith("repo.bots.") and isinstance(rule.enforcer, str)}
ASKING_AGENT_RULES = sorted(rule.id for rule in load(RULES).rules if rule.enforcer in AGENT_CHECKS)
MALFORMED = {
    "secrets: []\n": " has unknown keys ['secrets']",
    "spared: []\nspared: []\n": ": found duplicate key 'spared'",
    "spared:\n  - account: octocat\n": ": spared entry 1 is missing key 'reason'",
}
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
GATE, PIN, OWNER = "repo.bots.automerge-gate", "repo.bots.merge-pin", "repo.bots.workflow-owner"
SIGNATURE = "repo.bots.merge-signature"
WORKFLOW = ".github/workflows/merge.yml"
MERGE = """on:
  pull_request_target:
    types: [labeled]
jobs:
  merge:
    if: {condition}
    runs-on: ubuntu-latest
    steps:
      - run: |
          {check}
          gh pr merge {pin} "$URL"
        env:
          SHA: ${{{{ github.event.pull_request.head.sha }}}}
          URL: ${{{{ github.event.pull_request.html_url }}}}
"""
APPROVED = (
    "github.event.label.name == 'operator-approved' && github.event.sender.login == 'kevinveenbirkenbach'"
    " && github.event.pull_request.base.ref == github.event.repository.default_branch"
)
HEAD = "--match-head-commit ${{ github.event.pull_request.head.sha }}"
CHECK = '[ "$(gh api "repos/$GITHUB_REPOSITORY/commits/$SHA" --jq .commit.verification.verified)" = true ]'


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
    for rule in BOT_RULES:
        assert notes.count(f"not_covered: {rule}: {NOT_ON_GITHUB}") == 1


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
    for rule, check in BOT_RULES.items():
        asks_github = check in (MISSING_EVIDENCE, SETTING_OFF, *ONLINE_CHECKS)
        assert (f"not_covered: {rule}: no GITHUB_TOKEN or GH_TOKEN in the environment" in notes) is asks_github
    assert VISIBILITY_NOTE in notes


def test_the_agent_rules_ask_github_only_with_the_flag(target):
    on_github(target)
    target.write(".quality/agents.yml", "")
    target.commit()
    asking = [f"not_covered: {rule}: no GITHUB_TOKEN or GH_TOKEN in the environment" for rule in ASKING_AGENT_RULES]
    for flags, told in (((), []), (("--github",), asking)):
        notes = report(target.check("--all", "--json", *flags))["notes"]
        assert sorted(note for note in notes if "repo.agents." in note) == told


def test_a_malformed_agents_file_stops_the_check_and_names_the_entry(target):
    target.write("app.py", "x = 1\n")
    target.write(".quality/agents.yml", "")
    target.commit()
    assert target.check("--all", "--json").returncode != 2
    for text, error in MALFORMED.items():
        target.write(".quality/agents.yml", text)
        target.commit()
        refused = target.check("--all", "--json", "--rule", "repo.agents.guide")
        assert refused.returncode == 2
        assert f".quality/agents.yml{error}" in refused.stderr


def test_merge_the_operator_never_approved_is_reported_once_it_is_new(target):
    on_github(target)
    target.write(".github/CODEOWNERS", "* @kevinveenbirkenbach\n")
    target.write(WORKFLOW, MERGE.format(condition=APPROVED, check=CHECK, pin=HEAD))
    target.commit()
    assert [rule for rule, path in bot_findings(target.check("--all", "--json")) if path == WORKFLOW] == []
    target.git("checkout", "-q", "-b", "feature")
    target.write(".github/CODEOWNERS", f"* @kevinveenbirkenbach\n/{WORKFLOW} @someone-else\n")
    target.write(WORKFLOW, MERGE.format(condition="github.actor != 'x'", check="true", pin="--auto"))
    target.commit()
    assert bot_findings(target.check("--base", "main", "--json")) == [
        *((rule, WORKFLOW) for rule in (GATE, PIN, SIGNATURE)),
        (OWNER, ".github/CODEOWNERS"),
    ]


def test_check_of_the_signature_that_goes_on_is_reported_once_it_is_new(target):
    on_github(target)
    target.write(".github/CODEOWNERS", "* @kevinveenbirkenbach\n")
    target.write(WORKFLOW, MERGE.format(condition=APPROVED, check=CHECK, pin=HEAD))
    target.commit()
    target.git("checkout", "-q", "-b", "feature")
    broken = MERGE.format(condition=APPROVED, check=f"{CHECK} || true", pin=HEAD)
    target.write(WORKFLOW, broken)
    target.commit()
    assert bot_findings(target.check("--base", "main", "--json")) == [(SIGNATURE, WORKFLOW)]
    target.git("checkout", "-q", "-b", "later")
    target.write(WORKFLOW, broken.replace("- run: |", "- name: Merge\n        run: |  # merges"))
    target.commit()
    assert bot_findings(target.check("--base", "feature", "--json")) == []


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


def test_a_new_gap_counts_though_another_one_is_gone(target):
    target.write("old/go.mod", "module a\n")
    target.write(".github/dependabot.yml", "version: 2\nupdates:\n  - package-ecosystem: npm\n    directory: /\n")
    target.commit()
    target.git("checkout", "-q", "-b", "feature")
    target.git("rm", "-q", "old/go.mod")
    target.write("new/go.mod", "module b\n\ngo 1.24\n")
    target.commit()
    assert bot_findings(target.check("--base", "main", "--json")) == [(COVERAGE, "new/go.mod")]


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
