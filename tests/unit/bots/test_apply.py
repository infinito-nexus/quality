import base64

import pytest

from quality import QualityError
from quality.bots.apply import build_plan, execute_apply
from quality.bots.catalogue import load_catalogue
from quality.bots.export import render
from tests.unit.bots.support import (
    NOT_FOUND,
    PULL_URL,
    REPO,
    RULES,
    SLUG,
    STAND_IN,
    add_scorecard_run,
    after,
    catalogue,
    drop_app_runs,
    fake_github,
    recorded,
    repository_with,
    settings_off,
    synthetic_rules,
    variant,
)

TREE = f"GET {REPO}/git/trees/main?recursive=1"
BRANCH = f"GET {REPO}/git/ref/heads/chore/quality-bot-baseline"
PULL_WRITES = {
    ("POST", f"{REPO}/git/refs"),
    ("PUT", f"{REPO}/contents/.coderabbit.yaml"),
    ("PUT", f"{REPO}/contents/.github/dependabot.yml"),
    ("POST", f"{REPO}/pulls"),
}
CODEOWNERS_STEP = "operator: add .github/CODEOWNERS with a default owner line such as `* @<owner>`"
RATER_STEP = f"operator: set up Repository Rater: https://example.org/rater/{SLUG}"
PULL_LINES = [
    f"POST {REPO}/git/refs (create chore/quality-bot-baseline)",
    f"PUT {REPO}/contents/.coderabbit.yaml (write .coderabbit.yaml)",
    f"PUT {REPO}/contents/.github/dependabot.yml (write .github/dependabot.yml)",
    f"POST {REPO}/pulls (open the config pull request)",
]
EXPORTS = {".coderabbit.yaml": "review-config", ".github/dependabot.yml": "update-config"}


def run(monkeypatch, capsys, responses: dict, write: bool, rules) -> tuple:
    github, transport = fake_github(responses)
    monkeypatch.setattr("quality.bots.apply.client", lambda _api, _environ: github)
    code = execute_apply(SLUG, write, str(rules), {"GITHUB_TOKEN": STAND_IN})
    output = capsys.readouterr().out
    assert STAND_IN not in output
    return code, output.splitlines(), transport


def contents_of(text: str) -> dict:
    return {"status": 200, "body": {"sha": "1" * 40, "content": base64.b64encode(text.encode("utf-8")).decode("ascii")}}


def set_up(loaded) -> dict:
    responses = recorded()
    tree = responses[TREE]["body"]["tree"]
    tree += [{"path": ".coderabbit.yaml", "type": "blob"}, {"path": ".github/CODEOWNERS", "type": "blob"}]
    paths = [item["path"] for item in tree if item["type"] == "blob"]
    for name in [entry["export"] for entry in loaded.bots if "export" in entry]:
        path, text = render(loaded, name, paths)
        responses[f"GET {REPO}/contents/{path}?ref=main"] = contents_of(text)
    responses[f"GET {REPO}/contents/.github/CODEOWNERS?ref=main"] = contents_of("* @example/maintainers\n")
    return add_scorecard_run(responses)


def test_dry_run_prints_the_planned_calls_and_writes_nothing(tmp_path, monkeypatch, capsys):
    code, lines, transport = run(monkeypatch, capsys, recorded(), False, synthetic_rules(tmp_path))
    assert code == 1
    assert transport.writes() == []
    assert lines == [
        *(f"plan: {line}" for line in PULL_LINES),
        "pull request: .coderabbit.yaml, .github/dependabot.yml",
        CODEOWNERS_STEP,
        RATER_STEP,
        "quality: dry run, nothing written; --apply makes the planned calls",
    ]


def test_dry_run_plans_every_setting_that_is_off(tmp_path, monkeypatch, capsys):
    code, lines, transport = run(monkeypatch, capsys, settings_off(), False, synthetic_rules(tmp_path))
    assert code == 1
    assert transport.writes() == []
    assert lines[:5] == [
        f"plan: PUT {REPO}/vulnerability-alerts (switch on Alert Switch)",
        f"plan: PUT {REPO}/automated-security-fixes (switch on Fix Switch)",
        f"plan: PATCH {REPO} (switch on Scan Switch)",
        f"plan: PATCH {REPO} (switch on Push Guard)",
        f"plan: PUT {REPO}/private-vulnerability-reporting (switch on Report Switch)",
    ]


def test_apply_calls_only_the_catalogue_endpoints_and_opens_one_pull_request(tmp_path, monkeypatch, capsys):
    rules = synthetic_rules(tmp_path)
    settings = load_catalogue(rules).settings
    code, lines, transport = run(monkeypatch, capsys, settings_off(), True, rules)
    assert code == 1
    writes = transport.writes()
    assert set(writes) == {(entry["enable"]["method"], REPO + entry["enable"]["path"]) for entry in settings} | PULL_WRITES
    assert writes.count(("POST", f"{REPO}/pulls")) == 1
    patches = [body for method, _path, body in transport.calls if method == "PATCH"]
    assert patches == [entry["enable"]["body"] for entry in settings if entry["enable"]["method"] == "PATCH"]
    pull = next(body for method, path, body in transport.calls if (method, path) == ("POST", f"{REPO}/pulls"))
    assert (pull["head"], pull["base"], pull["title"]) == ("chore/quality-bot-baseline", "main", "chore: synthetic baseline")
    assert f"opened: {PULL_URL}" in lines


def test_apply_switches_on_every_setting_that_is_off_and_changes_no_other(monkeypatch, capsys):
    _code, lines, transport = run(monkeypatch, capsys, settings_off(), True, RULES)
    assert not [line for line in lines if line.startswith("unchecked:")]
    scanning = repository_with(security_and_analysis=dict.fromkeys(["secret_scanning", "secret_scanning_push_protection"], {"status": "enabled"}))
    assert after(settings_off(), transport.calls) == variant({f"GET {REPO}": scanning})


def test_apply_writes_the_exported_files_on_the_pull_request_branch(tmp_path, monkeypatch, capsys):
    rules = synthetic_rules(tmp_path)
    transport = run(monkeypatch, capsys, recorded(), True, rules)[2]
    written = {
        path.removeprefix(f"{REPO}/contents/"): body
        for method, path, body in transport.calls
        if method == "PUT" and "/contents/" in path
    }
    paths = [item["path"] for item in recorded()[TREE]["body"]["tree"] if item["type"] == "blob"]
    assert set(written) == set(EXPORTS)
    for path, body in written.items():
        assert base64.b64decode(body["content"]).decode("utf-8") == render(load_catalogue(rules), EXPORTS[path], paths)[1]
        assert body["branch"] == "chore/quality-bot-baseline"
    assert "sha" not in written[".coderabbit.yaml"]
    assert written[".github/dependabot.yml"]["sha"] == "3f0c5e6a1b2d4c7e8f9a0b1c2d3e4f5a6b7c8d9e"


@pytest.mark.parametrize("write", [False, True])
def test_missing_app_installation_is_an_operator_step_with_a_resolved_install_url(tmp_path, monkeypatch, capsys, write: bool):
    rules = synthetic_rules(tmp_path)
    responses = drop_app_runs(set_up(load_catalogue(rules)), "coderabbitai")
    code, lines, transport = run(monkeypatch, capsys, responses, write, rules)
    assert code == 1
    assert "operator: install Review Helper: https://github.com/apps/coderabbitai/installations/new" in lines
    assert ("GET", "/apps/coderabbitai", None) in transport.calls


def test_unresolvable_install_slug_stops_the_plan():
    responses = drop_app_runs(set_up(catalogue()), "coderabbitai")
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


def test_set_up_repository_plans_nothing(tmp_path, monkeypatch, capsys):
    rules = synthetic_rules(tmp_path)
    code, lines, transport = run(monkeypatch, capsys, set_up(load_catalogue(rules)), False, rules)
    assert code == 0
    assert transport.writes() == []
    assert lines == ["quality: dry run, nothing written; --apply makes the planned calls"]


def test_existing_pull_request_branch_plans_no_second_pull_request(monkeypatch, capsys):
    branch = {"status": 200, "body": {"ref": "refs/heads/chore/quality-bot-baseline", "object": {"sha": "2" * 40}}}
    responses = variant({f"GET {REPO}/git/ref/heads/chore/quality-bot-baseline": branch})
    lines = run(monkeypatch, capsys, responses, False, RULES)[1]
    assert not [line for line in lines if line.startswith("plan:")]
    assert "unchecked: branch chore/quality-bot-baseline exists; merge or delete its pull request, then rerun" in lines


def test_config_repair_blocked_by_the_existing_branch_is_still_pending(tmp_path, monkeypatch, capsys):
    rules = synthetic_rules(tmp_path)
    responses = set_up(load_catalogue(rules))
    responses[f"GET {REPO}/contents/.coderabbit.yaml?ref=main"] = contents_of("review: {enabled: false}\n")
    responses[BRANCH] = {"status": 200, "body": {"ref": "refs/heads/chore/quality-bot-baseline", "object": {"sha": "2" * 40}}}
    code, lines, transport = run(monkeypatch, capsys, responses, False, rules)
    assert code == 1
    assert transport.writes() == []
    assert "blocked: .coderabbit.yaml" in lines
    assert run(monkeypatch, capsys, responses, True, rules)[0] == 1


def test_evidence_without_a_pull_request_stays_unchecked_in_the_plan(tmp_path, monkeypatch, capsys):
    rules = synthetic_rules(tmp_path)
    responses = set_up(load_catalogue(rules))
    responses[f"GET {REPO}/pulls?state=all&sort=created&direction=desc&per_page=1"] = {"status": 200, "body": []}
    lines = run(monkeypatch, capsys, responses, False, rules)[1]
    assert [line for line in lines if line.startswith(("unchecked:", "operator:"))] == [
        "unchecked: reviewer: the repository has no pull request yet",
        "unchecked: analyzer: the repository has no pull request yet",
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
