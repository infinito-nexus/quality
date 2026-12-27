import copy
import json
import secrets
import shutil
from pathlib import Path

from quality.bots.catalogue import load_catalogue
from quality.bots.github import GitHub
from quality.ruledata import BOTS_FILE, load

RECORDED = Path(__file__).with_name("recorded.json")
RULES = Path(__file__).resolve().parents[3] / "rules"
SLUG = "infinito-nexus/quality"
API = "https://api.github.com"
REPO = f"/repos/{SLUG}"
STAND_IN = secrets.token_hex(16)
PULL_URL = f"https://github.com/{SLUG}/pull/34"
CHECK_RUNS = f"GET {REPO}/commits/93157e479d74f76dea57c714b34c02afe57de8ca/check-runs?per_page=100"
BRANCH_RUNS = f"GET {REPO}/commits/db454c39fa9044f53ef18f0353af3b031044fd17/check-runs?per_page=100"
CODEQL_RUN = {"name": "CodeQL", "status": "completed", "conclusion": "success", "app": {"slug": "github-advanced-security"}}
NOT_FOUND = {"status": 404, "body": {"message": "Not Found"}}
OFF = {"status": "disabled"}
SCORECARD_RUN = {"name": "Scorecard analysis", "status": "completed", "conclusion": "success", "app": {"slug": "github-actions"}}
WRITES = {
    f"POST {REPO}/git/refs": {"status": 201, "body": {"ref": "refs/heads/chore/quality-bot-baseline"}},
    f"PUT {REPO}/contents/.coderabbit.yaml": {"status": 201, "body": {"content": {"path": ".coderabbit.yaml"}}},
    f"PUT {REPO}/contents/.github/dependabot.yml": {"status": 200, "body": {"content": {"path": ".github/dependabot.yml"}}},
    f"POST {REPO}/pulls": {"status": 201, "body": {"number": 34, "html_url": PULL_URL}},
    f"PUT {REPO}/vulnerability-alerts": {"status": 204, "body": None},
    f"PUT {REPO}/automated-security-fixes": {"status": 204, "body": None},
    f"PUT {REPO}/private-vulnerability-reporting": {"status": 204, "body": None},
    f"PATCH {REPO}": {"status": 200, "body": {"full_name": SLUG}},
}


SYNTHETIC_BOTS = """api:
  url: https://api.github.com
  timeout: 30
  max_bytes: 8388608
bots:
  - name: reviewer
    title: Review Helper
    kind: app
    free_for_public: true
    source: https://example.org/reviewer
    checked: 2026-01-01
    required_for: public
    private: opt-in
    install: coderabbitai
    export: review-config
    evidence:
      check_run: {app: coderabbitai}
      file: [.coderabbit.yaml]
  - name: paid-reviewer
    title: Paid Reviewer
    kind: app
    free_for_public: false
    source: https://example.org/paid-reviewer
    checked: 2026-01-01
    required_for: opt-in
    private: opt-in
    install: paid-reviewer-app
    evidence:
      check_run: {app: paid-reviewer-app}
  - name: updater
    title: Update Helper
    kind: native
    free_for_public: true
    source: https://example.org/updater
    checked: 2026-01-01
    required_for: public
    private: required
    export: update-config
    evidence:
      file: [.github/dependabot.yml]
      setting: [alerts, fixes]
  - name: owners
    title: Owners File
    kind: file
    free_for_public: true
    source: https://example.org/owners
    checked: 2026-01-01
    required_for: public
    private: required
    evidence:
      file: [.github/CODEOWNERS, CODEOWNERS]
      default_owner: true
  - name: analyzer
    title: Code Analyzer
    kind: native
    free_for_public: true
    source: https://example.org/analyzer
    checked: 2026-01-01
    required_for: public
    private: opt-in
    setup: https://example.org/analyzer/{repo}
    evidence:
      check_run: {app: github-advanced-security, name: CodeQL}
  - name: rater
    title: Repository Rater
    kind: file
    free_for_public: true
    source: https://example.org/rater
    checked: 2026-01-01
    required_for: public
    private: opt-in
    setup: https://example.org/rater/{repo}
    evidence:
      check_run: {app: github-actions, name: Scorecard analysis, commit: default-branch}
settings:
  - name: alerts
    title: Alert Switch
    required_for: public
    private: required
    read: {path: /vulnerability-alerts, status: 204}
    enable: {method: PUT, path: /vulnerability-alerts}
  - name: fixes
    title: Fix Switch
    required_for: public
    private: required
    read: {path: /automated-security-fixes, field: [enabled], value: true}
    enable: {method: PUT, path: /automated-security-fixes}
  - name: scanning
    title: Scan Switch
    required_for: public
    private: opt-in
    read: {path: "", field: [security_and_analysis, secret_scanning, status], value: enabled}
    enable: {method: PATCH, path: "", body: {security_and_analysis: {secret_scanning: {status: enabled}}}}
  - name: push-guard
    title: Push Guard
    required_for: public
    private: opt-in
    read: {path: "", field: [security_and_analysis, secret_scanning_push_protection, status], value: enabled}
    enable: {method: PATCH, path: "", body: {security_and_analysis: {secret_scanning_push_protection: {status: enabled}}}}
  - name: private-reports
    title: Report Switch
    required_for: public
    private: opt-in
    read: {path: /private-vulnerability-reporting, field: [enabled], value: true}
    enable: {method: PUT, path: /private-vulnerability-reporting}
auto_merge:
  label: operator-approved
  operator: kevinveenbirkenbach
pull_request:
  branch: chore/quality-bot-baseline
  title: "chore: synthetic baseline"
  message: "chore: write {path}"
  body: Synthetic baseline.
exports:
  review-config:
    path: .coderabbit.yaml
    document:
      review:
        enabled: true
  update-config:
    path: .github/dependabot.yml
    interval: daily
    grouped_update_types: [patch]
    cooldown_days: 3
    updates: security
    ecosystems:
      github-actions:
        updates: version
        directories: ["/"]
"""


def catalogue():
    return load_catalogue(RULES.resolve())


def uncovered(checks: tuple, reason: str) -> list:
    """
    Args:
        checks: Enforcers of repo.bots rules.
        reason: Why they did not run.

    Returns:
        The not_covered note of each, under the id the rule data gives it.
    """
    data = load(RULES)
    return [f"not_covered: {data.runner_rule(check).id}: {reason}" for check in checks]


def synthetic_rules(directory: Path) -> Path:
    """
    Args:
        directory: Empty temporary directory.

    Returns:
        A copy of the rule data whose bots.yml is SYNTHETIC_BOTS: made-up bots
        and settings against the GitHub endpoints and apps the recorded
        responses hold.
    """
    rules = directory / "rules"
    shutil.copytree(RULES, rules)
    (rules / BOTS_FILE).write_text(SYNTHETIC_BOTS, encoding="utf-8")
    return rules.resolve()


def recorded() -> dict:
    """
    Returns:
        The recorded responses plus the default branch's check runs, which
        hold CodeQL but no Scorecard run.
    """
    responses = json.loads(RECORDED.read_text(encoding="utf-8"))
    responses[BRANCH_RUNS] = {"status": 200, "body": {"total_count": 1, "check_runs": [dict(CODEQL_RUN)]}}
    return responses


def variant(changes: dict) -> dict:
    """
    Args:
        changes: Request key to the response that replaces the recorded one.

    Returns:
        A copy of the recorded responses with those replaced.
    """
    responses = copy.deepcopy(recorded())
    responses.update(copy.deepcopy(changes))
    return responses


def repository_with(**fields) -> dict:
    document = copy.deepcopy(recorded()[f"GET {REPO}"])
    document["body"].update(fields)
    return document


def settings_off() -> dict:
    analysis = {"secret_scanning": OFF, "secret_scanning_push_protection": OFF}
    return variant(
        {
            f"GET {REPO}": repository_with(security_and_analysis=analysis),
            f"GET {REPO}/vulnerability-alerts": NOT_FOUND,
            f"GET {REPO}/automated-security-fixes": {"status": 200, "body": {"enabled": False, "paused": False}},
            f"GET {REPO}/private-vulnerability-reporting": {"status": 200, "body": {"enabled": False}},
        }
    )


def after(responses: dict, calls: list) -> dict:
    """
    Args:
        responses: What GitHub answers before the calls.
        calls: The method, path and body of each request that was sent.

    Returns:
        What GitHub answers after them: a PUT switches the setting it names
        on, a PATCH sets the fields of its body.
    """
    found = copy.deepcopy(responses)
    for method, path, body in calls:
        if method == "PATCH":
            document = found[f"GET {path}"]["body"]
            document.update({key: {**document[key], **value} if isinstance(value, dict) else value for key, value in body.items()})
        elif method == "PUT" and f"GET {path}" in found:
            found[f"GET {path}"] = recorded()[f"GET {path}"]
    return found


def add_scorecard_run(responses: dict) -> dict:
    responses[BRANCH_RUNS]["body"]["check_runs"].append(dict(SCORECARD_RUN))
    return responses


def drop_app_runs(responses: dict, app: str) -> dict:
    runs = responses[CHECK_RUNS]["body"]["check_runs"]
    responses[CHECK_RUNS]["body"]["check_runs"] = [item for item in runs if item["app"]["slug"] != app]
    return responses


class FakeTransport:
    """
    Args:
        responses: Request key `METHOD path` to its status and JSON body, and
            to its Link header as `link` where the answer has one.
    """

    def __init__(self, responses: dict):
        self.responses = responses
        self.calls = []

    def __call__(self, method: str, url: str, headers: dict, body: bytes | None) -> tuple:
        assert url.startswith(API), url
        assert headers["Authorization"] == f"Bearer {STAND_IN}"
        path = url.removeprefix(API)
        self.calls.append((method, path, None if body is None else json.loads(body)))
        key = f"{method} {path}"
        assert key in self.responses, f"unrecorded request {key}"
        entry = self.responses[key]
        data = b"" if entry["body"] is None else json.dumps(entry["body"]).encode("utf-8")
        return entry["status"], data, entry.get("link")

    def writes(self) -> list:
        return [(method, path) for method, path, _body in self.calls if method != "GET"]


def fake_github(responses: dict) -> tuple:
    transport = FakeTransport({**responses, **WRITES})
    return GitHub(STAND_IN, transport, API), transport
