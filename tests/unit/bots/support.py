import copy
import json
import secrets
from pathlib import Path

from quality.bots.catalogue import load_catalogue
from quality.bots.github import GitHub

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


def catalogue():
    return load_catalogue(RULES.resolve())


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
        responses: Request key `METHOD path` to its status and JSON body.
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
        return entry["status"], data

    def writes(self) -> list:
        return [(method, path) for method, path, _body in self.calls if method != "GET"]


def fake_github(responses: dict) -> tuple:
    transport = FakeTransport({**responses, **WRITES})
    return GitHub(STAND_IN, transport, API), transport
