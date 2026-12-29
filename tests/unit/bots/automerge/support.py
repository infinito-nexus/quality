from pathlib import Path

import yaml

from quality.bots.automerge.offline import (
    automerge_hits,
    offline_rules,
    workflows_of,
)
from quality.ruledata import load
from tests.unit.bots.support import RULES, catalogue

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "automerge"
WORKFLOW = ".github/workflows/merge.yml"
OWNERS = "* @kevinveenbirkenbach\n"
GATE, PIN, OWNER = "repo.bots.automerge-gate", "repo.bots.merge-pin", "repo.bots.workflow-owner"
SIGNATURE = "repo.bots.merge-signature"
POLICY = "repo.bots.environment-policy"
HEAD = "${{ github.event.pull_request.head.sha }}"
LABEL = "github.event.label.name == 'operator-approved'"
SENDER = "github.event.sender.login == 'kevinveenbirkenbach'"
BASE = "github.event.pull_request.base.ref == github.event.repository.default_branch"
APPROVED = f"{LABEL} && {SENDER} && {BASE}"
LABELED = {"pull_request_target": {"types": ["labeled"]}}
PINNED = f'gh pr merge --merge --match-head-commit "{HEAD}" "$URL"'


class Side:
    def __init__(self, files: dict):
        """
        Args:
            files: Path to text of every tracked file.
        """
        self.files = files

    def data(self, path: str) -> bytes:
        return self.files[path].encode("utf-8")

    def source_key(self, path: str, row: int) -> str:
        return "".join(self.files[path].splitlines()[row - 1].split())


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def workflow(events, *jobs: dict) -> str:
    """
    Args:
        events: The value of `on:`.
        jobs: The jobs of the workflow.

    Returns:
        The text of the workflow.
    """
    return yaml.safe_dump({"on": events, "jobs": {f"job{index}": job for index, job in enumerate(jobs)}}, sort_keys=False)


def job_of(condition: str | None, *steps: dict) -> dict:
    return {"steps": list(steps)} if condition is None else {"if": condition, "steps": list(steps)}


def judged(text: str, files: dict) -> list:
    """
    Args:
        text: A workflow.
        files: Path to text of the other tracked files.

    Returns:
        (gate, pin) reasons per step of it that can merge a pull request.
    """
    side = Side({"CODEOWNERS": OWNERS, WORKFLOW: text, **files})
    return [(step.gate, step.pin) for step in workflows_of(catalogue().auto_merge, side, False).merging[WORKFLOW]]


def findings(files: dict) -> list:
    """
    Args:
        files: Path to text of every tracked file.

    Returns:
        (rule, path, line, reason) per offline finding, in the order found.
    """
    hits = automerge_hits(offline_rules(load(RULES)), catalogue().auto_merge, Side(files))
    return [(hit.rule.id, hit.path, hit.line, hit.value) for hit in hits]
