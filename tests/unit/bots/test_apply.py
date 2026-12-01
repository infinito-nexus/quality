import base64

import pytest

from quality import QualityError
from quality.bots.apply import build_plan, execute_apply
from quality.bots.export import render
from tests.unit.bots.support import (
    NOT_FOUND,
    PULL_URL,
    REPO,
    RULES,
    SLUG,
    STAND_IN,
    add_scorecard_run,
    catalogue,
    drop_app_runs,
    fake_github,
    recorded,
    settings_off,
    variant,
)

TREE = f"GET {REPO}/git/trees/main?recursive=1"
BRANCH = f"GET {REPO}/git/ref/heads/chore/quality-bot-baseline"
SETTING_WRITES = {
    ("PUT", f"{REPO}/vulnerability-alerts"),
    ("PUT", f"{REPO}/automated-security-fixes"),
    ("PATCH", REPO),
    ("PUT", f"{REPO}/private-vulnerability-reporting"),
}
PULL_WRITES = {
    ("POST", f"{REPO}/git/refs"),
    ("PUT", f"{REPO}/contents/.coderabbit.yaml"),
    ("PUT", f"{REPO}/contents/.github/dependabot.yml"),
    ("POST", f"{REPO}/pulls"),
}
CODEOWNERS_STEP = "operator: add .github/CODEOWNERS with a default owner line such as `* @<owner>`"
SCORECARD_STEP = "operator: set up OpenSSF Scorecard: https://github.com/ossf/scorecard-action#workflow-setup"
PULL_LINES = [
    f"POST {REPO}/git/refs (create chore/quality-bot-baseline)",
    f"PUT {REPO}/contents/.coderabbit.yaml (write .coderabbit.yaml)",
    f"PUT {REPO}/contents/.github/dependabot.yml (write .github/dependabot.yml)",
    f"POST {REPO}/pulls (open the config pull request)",
]


def run(monkeypatch, capsys, responses: dict, write: bool) -> tuple:
    github, transport = fake_github(responses)
    monkeypatch.setattr("quality.bots.apply.client", lambda _api, _environ: github)
    code = execute_apply(SLUG, write, str(RULES), {"GITHUB_TOKEN": STAND_IN})
    output = capsys.readouterr().out
    assert STAND_IN not in output
    return code, output.splitlines(), transport


def contents_of(text: str) -> dict:
    return {"status": 200, "body": {"sha": "1" * 40, "content": base64.b64encode(text.encode("utf-8")).decode("ascii")}}


def set_up() -> dict:
    responses = recorded()
    tree = responses[TREE]["body"]["tree"]
    tree += [{"path": ".coderabbit.yaml", "type": "blob"}, {"path": ".github/CODEOWNERS", "type": "blob"}]
    paths = [item["path"] for item in tree if item["type"] == "blob"]
    for name in ("coderabbit", "dependabot"):
        path, text = render(catalogue(), name, paths)
        responses[f"GET {REPO}/contents/{path}?ref=main"] = contents_of(text)
    responses[f"GET {REPO}/contents/.github/CODEOWNERS?ref=main"] = contents_of("* @infinito-nexus/maintainers\n")
    return add_scorecard_run(responses)


def test_dry_run_prints_the_planned_calls_and_writes_nothing(monkeypatch, capsys):
    code, lines, transport = run(monkeypatch, capsys, recorded(), False)
    assert code == 1
    assert transport.writes() == []
    assert lines == [
        *(f"plan: {line}" for line in PULL_LINES),
        "pull request: .coderabbit.yaml, .github/dependabot.yml",
        CODEOWNERS_STEP,
        SCORECARD_STEP,
        "quality: dry run, nothing written; --apply makes the planned calls",
    ]


def test_dry_run_plans_every_setting_that_is_off(monkeypatch, capsys):
    code, lines, transport = run(monkeypatch, capsys, settings_off(), False)
    assert code == 1
    assert transport.writes() == []
    assert lines[:5] == [
        f"plan: PUT {REPO}/vulnerability-alerts (switch on Dependabot alerts)",
        f"plan: PUT {REPO}/automated-security-fixes (switch on Dependabot security updates)",
        f"plan: PATCH {REPO} (switch on Secret scanning)",
        f"plan: PATCH {REPO} (switch on Secret scanning push protection)",
        f"plan: PUT {REPO}/private-vulnerability-reporting (switch on Private vulnerability reporting)",
    ]


def test_apply_calls_only_the_decision_5b_endpoints_and_opens_one_pull_request(monkeypatch, capsys):
    code, lines, transport = run(monkeypatch, capsys, settings_off(), True)
    assert code == 1
    writes = transport.writes()
    assert set(writes) == SETTING_WRITES | PULL_WRITES
    assert writes.count(("POST", f"{REPO}/pulls")) == 1
    patches = [body for method, _path, body in transport.calls if method == "PATCH"]
    assert patches == [
        {"security_and_analysis": {"secret_scanning": {"status": "enabled"}}},
        {"security_and_analysis": {"secret_scanning_push_protection": {"status": "enabled"}}},
    ]
    pull = next(body for method, path, body in transport.calls if (method, path) == ("POST", f"{REPO}/pulls"))
    assert (pull["head"], pull["base"]) == ("chore/quality-bot-baseline", "main")
    assert f"opened: {PULL_URL}" in lines


def test_apply_writes_the_exported_files_on_the_pull_request_branch(monkeypatch, capsys):
    transport = run(monkeypatch, capsys, recorded(), True)[2]
    written = {
        path.removeprefix(f"{REPO}/contents/"): body
        for method, path, body in transport.calls
        if method == "PUT" and "/contents/" in path
    }
    paths = [item["path"] for item in recorded()[TREE]["body"]["tree"] if item["type"] == "blob"]
    for path, body in written.items():
        name = "coderabbit" if path == ".coderabbit.yaml" else "dependabot"
        assert base64.b64decode(body["content"]).decode("utf-8") == render(catalogue(), name, paths)[1]
        assert body["branch"] == "chore/quality-bot-baseline"
    assert "sha" not in written[".coderabbit.yaml"]
    assert written[".github/dependabot.yml"]["sha"] == "3f0c5e6a1b2d4c7e8f9a0b1c2d3e4f5a6b7c8d9e"


def test_missing_app_installation_is_an_operator_step_with_a_resolved_install_url(monkeypatch, capsys):
    responses = drop_app_runs(set_up(), "coderabbitai")
    code, lines, transport = run(monkeypatch, capsys, responses, False)
    assert code == 1
    assert "operator: install CodeRabbit: https://github.com/apps/coderabbitai/installations/new" in lines
    assert ("GET", "/apps/coderabbitai", None) in transport.calls


def test_unresolvable_install_slug_stops_the_plan():
    responses = drop_app_runs(set_up(), "coderabbitai")
    responses["GET /apps/coderabbitai"] = NOT_FOUND
    github = fake_github(responses)[0]
    with pytest.raises(QualityError, match="GET /apps/coderabbitai answered 404"):
        build_plan(github, SLUG, catalogue())


@pytest.mark.parametrize("status", [403, 429, 502])
def test_failed_branch_lookup_stops_the_plan_instead_of_creating_the_branch(status: int):
    responses = variant({BRANCH: {"status": status, "body": {"message": "no"}}})
    github = fake_github(responses)[0]
    with pytest.raises(QualityError, match=f"GitHub answered {status} for branch chore/quality-bot-baseline"):
        build_plan(github, SLUG, catalogue())


def test_set_up_repository_plans_nothing(monkeypatch, capsys):
    code, lines, transport = run(monkeypatch, capsys, set_up(), False)
    assert code == 0
    assert transport.writes() == []
    assert lines == ["quality: dry run, nothing written; --apply makes the planned calls"]


def test_existing_pull_request_branch_plans_no_second_pull_request(monkeypatch, capsys):
    branch = {"status": 200, "body": {"ref": "refs/heads/chore/quality-bot-baseline", "object": {"sha": "2" * 40}}}
    responses = variant({f"GET {REPO}/git/ref/heads/chore/quality-bot-baseline": branch})
    lines = run(monkeypatch, capsys, responses, False)[1]
    assert not [line for line in lines if line.startswith("plan:")]
    assert "unchecked: branch chore/quality-bot-baseline exists; merge or delete its pull request, then rerun" in lines


def test_config_repair_blocked_by_the_existing_branch_is_still_pending(monkeypatch, capsys):
    responses = set_up()
    responses[f"GET {REPO}/contents/.coderabbit.yaml?ref=main"] = contents_of("inheritance: false\n")
    responses[BRANCH] = {"status": 200, "body": {"ref": "refs/heads/chore/quality-bot-baseline", "object": {"sha": "2" * 40}}}
    code, lines, transport = run(monkeypatch, capsys, responses, False)
    assert code == 1
    assert transport.writes() == []
    assert "blocked: .coderabbit.yaml" in lines
    assert run(monkeypatch, capsys, responses, True)[0] == 1


def test_evidence_without_a_pull_request_stays_unchecked_in_the_plan(monkeypatch, capsys):
    responses = set_up()
    responses[f"GET {REPO}/pulls?state=all&sort=created&direction=desc&per_page=1"] = {"status": 200, "body": []}
    lines = run(monkeypatch, capsys, responses, False)[1]
    assert [line for line in lines if line.startswith(("unchecked:", "operator:"))] == [
        "unchecked: coderabbit: the repository has no pull request yet",
        "unchecked: codeql: the repository has no pull request yet",
    ]


def test_unplanned_write_is_refused_before_it_leaves():
    github, transport = fake_github(recorded())
    github.allow([("PUT", f"{REPO}/vulnerability-alerts")])
    with pytest.raises(QualityError, match="refuses DELETE"):
        github.send("DELETE", f"{REPO}/vulnerability-alerts", None)
    assert transport.calls == []


def test_apply_without_token_stops_with_the_variable_names():
    with pytest.raises(QualityError, match="needs GITHUB_TOKEN or GH_TOKEN"):
        execute_apply(SLUG, False, str(RULES), {})
