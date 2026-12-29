import json

import pytest

from quality.bots import online
from quality.bots.agents.guide import common_part, placed
from quality.bots.agents.rights import SETTINGS
from quality.bots.agents.switch import PATH
from quality.cli import main
from quality.ruledata import load
from tests.integration.support import Target
from tests.unit.agents.support import answer
from tests.unit.bots.support import (
    NOT_FOUND,
    REPO,
    RULES,
    SLUG,
    catalogue,
    fake_github,
    variant,
)

AGENT_RULES = [rule.id for rule in load(RULES).rules if rule.id.startswith("repo.agents.")]
SECRET = "repo.agents.open-secret"
OPEN_EVERYWHERE = {
    "/labels?per_page=100&page=1": answer([]),
    "/actions/secrets?per_page=100&page=1": answer({"secrets": [{"name": "DEPLOY"}]}),
    "/actions/organization-secrets?per_page=100&page=1": answer({"secrets": []}),
    "/rules/branches/main?per_page=100&page=1": answer([]),
    "/branches/main": answer({"protected": False}),
    "/branches?per_page=100&page=1": answer([{"name": "main"}]),
    "/git/matching-refs/tags/v?per_page=100": answer([]),
}
ON_GITHUB = answer({"sha": "3f0c5e6a", "encoding": "base64", "content": ""})


@pytest.fixture
def judged(tmp_path, monkeypatch, capsys):
    """
    Returns:
        Function from the index, the mode and the answer for the file on the
        default branch to the rules that report something, GitHub showing a
        gap to each rule that asks it.
    """
    target = Target.create(tmp_path / "repo")
    target.git("remote", "add", "origin", f"https://github.com/{SLUG}.git")
    monkeypatch.chdir(target.path)

    def run(change, mode: str, switch: dict) -> list:
        change(target)
        target.stage()
        answers = {**OPEN_EVERYWHERE, f"/contents/{PATH}?ref=main": switch}
        github, _transport = fake_github(variant({f"GET {REPO}{path}": body for path, body in answers.items()}))
        connection = online.Connection(github, online.remote_of(github, SLUG), catalogue())
        monkeypatch.setattr(online, "connect", lambda *_arguments: connection)
        main(["check", mode, "--json", "--github", *(word for rule in AGENT_RULES for word in ("--rule", rule))])
        return sorted({finding["rule"] for finding in json.loads(capsys.readouterr().out)["findings"]})

    return run


def test_without_the_file_no_agent_rule_reports_anything(judged):
    assert judged(lambda target: target.write("AGENTS.md", "# Rules\n"), "--all", NOT_FOUND) == []


def test_a_change_that_deletes_the_file_is_judged_by_every_agent_rule(judged):
    def deleted(target) -> None:
        target.write(PATH, "")
        target.write("AGENTS.md", placed(None, common_part(RULES)).decode("utf-8"))
        target.write(SETTINGS, '{"permissions": {"deny": ["*"]}}')
        target.commit()
        (target.path / PATH).unlink()
        target.write("AGENTS.md", "# Rules\n")
        target.write(SETTINGS, '{"permissions": {"ask": ["Bash"]}}')

    assert judged(deleted, "--staged", ON_GITHUB) == sorted(AGENT_RULES)


@pytest.mark.parametrize(("text", "reported"), [("", True), ("open_secrets:\n  - {name: DEPLOY, reason: read-only login}\n", False)])
def test_the_file_of_the_checked_side_decides_not_the_one_on_github(judged, text: str, reported: bool):
    assert (SECRET in judged(lambda target: target.write(PATH, text), "--all", ON_GITHUB)) is reported
