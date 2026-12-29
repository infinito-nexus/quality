import os
import re
import subprocess
import time
from pathlib import Path

import pytest
import yaml

from quality.bots.automerge.jobs.repair import KEEP, LIMITS, TOKEN, WINDOWS
from quality.bots.automerge.jobs.workflows import CALLS, NAME_SHOWN, SECOND, SEVERAL, has_token
from tests.unit.bots.automerge.support import (
    HEAD,
    OWNERS,
    SIGNATURE,
    WORKFLOW,
    findings,
    fixture,
    job_of,
    workflow,
)

COMMIT, PUSHED = "c" * 40, "e" * 40
LONG, SECONDS = 40_000, 5
OPTIONS = "5 --repo o/r --squash"
FETCHED = f'gh pr merge {OPTIONS} --match-head-commit "$(gh pr view 5 --json headRefOid --jq .headRefOid)"'
PULL = {"pull_request": {"head": {"sha": COMMIT}}}
STARTS = {
    "pull_request_target": ({"types": ["labeled"]}, {"github.event": PULL, "github.sha": "d" * 40}),
    "pull_request_review": ({"types": ["submitted"]}, {"github.event": PULL, "github.sha": "d" * 40}),
    "workflow_run": ({"workflows": ["ci"], "types": ["completed"]}, {"github.event": {"workflow_run": {"head_sha": COMMIT}}, "github.sha": "d" * 40}),
    "check_suite": ({"types": ["completed"]}, {"github.event": {"check_suite": {"head_sha": COMMIT}}, "github.sha": "d" * 40}),
    "check_run": ({"types": ["completed"]}, {"github.event": {"check_run": {"head_sha": COMMIT}}, "github.sha": "d" * 40}),
    "status": ({}, {"github.event": {"sha": COMMIT}, "github.sha": "d" * 40}),
    "push": ({"branches": ["next"]}, {"github.event": {"after": PUSHED}, "github.sha": PUSHED}),
    "workflow_call": ({}, {"github.event": {}, "github.sha": "d" * 40, "inputs": {"sha": COMMIT, "commit": COMMIT}}),
    "workflow_dispatch": ({}, {"github.event": {}, "github.sha": "d" * 40, "inputs": {"sha": COMMIT, "commit": COMMIT}}),
    "schedule": ([{"cron": "0 5 * * *"}], {"github.event": {"schedule": "0 5 * * *"}, "github.sha": "d" * 40}),
    "issue_comment": ({"types": ["created"]}, {"github.event": {"issue": {"number": 5}}, "github.sha": "d" * 40}),
}


def reported(text: str) -> list:
    return [reason for rule, _path, _line, reason in findings({WORKFLOW: text, ".github/CODEOWNERS": OWNERS}) if rule == SIGNATURE]


def shown_in(reason: str) -> list:
    """
    Returns:
        What a message shows as code, without the names of the keys it
        speaks about.
    """
    return [part for part in re.findall(r"`([^`]+)`", reason) if part not in ("env:", "inputs:", "needs:", "with:")]


def with_input(options, given: dict) -> dict:
    """
    Args:
        options: What `on:` says about an event.
        given: The input the message shows, with its options.

    Returns:
        The same with that input, next to what it says about it already.
    """
    inputs = dict(options["inputs"]) if options and "inputs" in options else {}
    for name, more in given.items():
        inputs[name] = {**(inputs[name] if name in inputs else {}), **more}
    return {**(options if options else {}), "inputs": inputs}


def repaired(events: dict, reason: str, present: str) -> dict:
    """
    Args:
        events: The value of `on:` of a workflow that is reported.
        reason: The message of the finding.
        present: The command that merges there.

    Returns:
        The workflow with nothing but the lines the message shows. What it
        merges, where and how stays only when the message says so.
    """
    check, merge, variable, *others = shown_in(reason)
    tokens = [yaml.safe_load(others.pop(0))] if others[:1] == ["GH_TOKEN: ${{ github.token }}"] else []
    env = {name: value for given in [yaml.safe_load(variable), *tokens] for name, value in given.items()}
    kept = re.sub(r" --match-head-commit .*", merge.removeprefix("gh pr merge"), present) if KEEP in reason else merge
    job = {"runs-on": "ubuntu-latest", "steps": [{"env": env, "run": f"{check}\n{kept}"}]}
    jobs, started, declared = {}, dict(events), {}
    for part in others:
        if part in events:
            started[part] = with_input(started[part], declared)
        elif part.startswith("head:"):
            jobs = yaml.safe_load(part.replace("NUMBER", "5"))
            job["needs"] = [*jobs]
        else:
            declared.clear()
            declared.update(yaml.safe_load(part))
    return {"on": started, "jobs": {**jobs, "merge": job}}


def looked_up(path: str, contexts: dict) -> str:
    for context, value in contexts.items():
        if path == context:
            return value
        if path.startswith(f"{context}."):
            for name in path.removeprefix(f"{context}.").split("."):
                value = value.get(name, {})
            return value or ""
    return ""


def evaluated(text: str, contexts: dict) -> str:
    """
    Args:
        text: A value of a workflow.
        contexts: Name to value of what an expression can read.

    Returns:
        The text the runner gives the step.
    """
    return re.sub(r"\$\{\{ (.+?) \}\}", lambda found: value_of(found.group(1), contexts), text)


def value_of(expression: str, contexts: dict) -> str:
    """
    Args:
        expression: What stands in a `${{ }}`.
        contexts: As in evaluated().

    Returns:
        Of `A || B` the first that is not empty, of `NAME == 'x' && B` the
        second where the first is true.
    """
    for way in expression.split(" || "):
        *tests, value = way.split(" && ")
        if all(looked_up(test.split(" == ")[0], contexts) == test.split("'")[1] for test in tests):
            found = "true" if " == " in value and looked_up(value.split(" == ")[0], contexts) == value.split("'")[1] else looked_up(value, contexts)
            if found:
                return found
    return ""


def ran(step: dict, contexts: dict, commit: str, answer: str, folder: Path) -> str:
    """
    Args:
        step: A step the message shows.
        contexts: As in evaluated().
        commit: The commit GitHub knows.
        answer: What it says about that one.
        folder: Holds the program that stands for `gh`.

    Returns:
        What the step merges and writes as its outputs.
    """
    log = folder / "log"
    log.write_text("", encoding="utf-8")
    script = folder / "script"
    script.write_text(step["run"], encoding="utf-8")
    given = {name: evaluated(value, contexts) for name, value in step["env"].items()}
    known = {"GITHUB_REPOSITORY": "o/r", "GITHUB_OUTPUT": str(log), "MERGED": str(log), "COMMIT": commit, "ANSWER": answer}
    env = {**os.environ, "PATH": f"{folder}{os.pathsep}{os.environ['PATH']}", **known, **given}
    subprocess.run(["bash", "-e", str(script)], env=env, check=False, capture_output=True, timeout=30)
    return log.read_text(encoding="utf-8")


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    program = tmp_path / "gh"
    program.write_text(fixture("gh.sh"), encoding="utf-8")
    program.chmod(0o755)
    return tmp_path


@pytest.mark.parametrize("merge", [FETCHED, f'gh pr merge {OPTIONS} --match-head-commit "{HEAD}"'])
@pytest.mark.parametrize(
    "names",
    [
        *([name] for name in STARTS),
        ["workflow_run", "schedule"],
        ["workflow_call", "pull_request_target"],
        ["push", "workflow_dispatch"],
        ["schedule", "push", "workflow_call", "workflow_run"],
        ["workflow_call", "workflow_dispatch"],
        ["status", "schedule"],
    ],
)
def test_shown_lines_repair_the_workflow_in_each_event_that_starts_it(names: list, merge: str, folder: Path):
    events = {name: STARTS[name][0] for name in names}
    (reason,) = reported(workflow(events, job_of(None, {"run": merge})))
    fixed = repaired(events, reason, merge)
    assert reported(yaml.safe_dump(fixed, sort_keys=False)) == []
    for name in names:
        contexts = {**STARTS[name][1], "github.event_name": name}
        commit = PUSHED if name == "push" else COMMIT
        assert merged(fixed, contexts, commit, "true", folder) == f"pr merge {OPTIONS} --match-head-commit {commit}\n"
        for answer in ("false", "null", "", "error"):
            assert merged(fixed, contexts, commit, answer, folder) == ""


def merged(fixed: dict, contexts: dict, commit: str, answer: str, folder: Path) -> str:
    """
    Args:
        fixed: The result of repaired().
        contexts: As in evaluated().
        commit: The commit the event is about.
        answer: What GitHub says about it.
        folder: Holds the program that stands for `gh`.

    Returns:
        What the job that merges does, nothing when the one it needs fails.
    """
    known = dict(contexts)
    if "head" in fixed["jobs"]:
        head = fixed["jobs"]["head"]
        (fetch,) = head["steps"]
        runs = "if" not in fetch or value_of(fetch["if"], known) == "true"
        written = ran(fetch, known, commit, answer, folder).strip() if runs else "sha="
        if not written:
            return ""
        known["needs.head.outputs"] = {"sha": evaluated(head["outputs"]["sha"], {**known, "steps.head.outputs": dict([written.split("=", 1)])})}
    (step,) = fixed["jobs"]["merge"]["steps"]
    return ran(step, known, commit, answer, folder)


def test_push_and_a_call_do_not_wait_for_the_lookup_of_a_schedule(folder: Path):
    events = {name: STARTS[name][0] for name in ("push", "workflow_run", "schedule")}
    (reason,) = reported(workflow(events, job_of(None, {"run": FETCHED})))
    fixed = repaired(events, reason, FETCHED)
    (fetch,) = fixed["jobs"]["head"]["steps"]
    fetch["run"] = "exit 1"
    for name in events:
        contexts = {**STARTS[name][1], "github.event_name": name}
        commit = PUSHED if name == "push" else COMMIT
        assert (merged(fixed, contexts, commit, "true", folder) != "") is (name != "schedule")


def test_value_of_an_event_that_does_not_start_the_job_is_not_shown():
    events = {"pull_request_target": {"types": ["labeled"]}, "schedule": [{"cron": "0 5 * * *"}]}
    for name, shown, hidden in [("schedule", "needs.head.outputs.sha", "pull_request"), ("pull_request_target", "github.event.pull_request.head.sha", "needs.head")]:
        (reason,) = reported(workflow(events, job_of(f"github.event_name == '{name}'", {"run": FETCHED})))
        assert shown in reason
        assert hidden not in reason


@pytest.mark.parametrize(
    ("commit", "names", "shown"),
    [
        ("github.event.workflow_run.head_sha", ["workflow_run"], "github.event.workflow_run.head_sha"),
        ("github.event.workflow_run.head_sha", ["workflow_run", "schedule"], "github.event.workflow_run.head_sha || needs.head.outputs.sha"),
        ("inputs.commit", ["workflow_call", "pull_request_target"], "inputs.commit || github.event.pull_request.head.sha"),
        ("inputs.commit", ["workflow_dispatch"], "inputs.commit"),
        ("github.event.inputs.commit", ["workflow_dispatch"], "github.event.inputs.commit"),
        ("github.event.inputs.commit", ["workflow_call"], "inputs.sha"),
        ("inputs.commit || github.sha", ["workflow_call", "push"], "inputs.commit || github.sha"),
        ("needs.gate.outputs.sha", ["schedule", "push"], "needs.gate.outputs.sha"),
        ("steps.gate.outputs.sha", ["schedule"], "steps.gate.outputs.sha"),
        ("github.event.client_payload.sha", ["repository_dispatch"], "github.event.client_payload.sha"),
        ("github.event.client_payload.sha", ["repository_dispatch", "schedule"], "github.event.client_payload.sha || needs.head.outputs.sha"),
        ("github.event.sha", ["status", "schedule"], "github.event.sha || needs.head.outputs.sha"),
        ("github.event.after", ["push", "workflow_run"], "github.event.after || github.event.workflow_run.head_sha"),
        ("github.event.deployment.sha", ["deployment", "deployment_status"], "github.event.deployment.sha"),
        ("github.event.deployment.sha", ["deployment", "status"], "github.event.deployment.sha || github.event.sha"),
        ("github.event.merge_group.head_sha", ["merge_group", "schedule"], "github.event.merge_group.head_sha || needs.head.outputs.sha"),
        ("github.event.release.target_commitish", ["release"], "github.event.release.target_commitish"),
        ("github.event.release.target_commitish", ["release", "schedule"], "needs.head.outputs.sha"),
        ("inputs.sha || ''", ["workflow_dispatch", "schedule"], "inputs.sha || needs.head.outputs.sha"),
    ],
)
def test_commit_the_merge_names_is_kept_where_its_event_has_it(commit: str, names: list, shown: str):
    merge = {"run": f"gh pr merge 5 --match-head-commit '${{{{ {commit} }}}}'"}
    (reason,) = reported(workflow(names, job_of(None, merge)))
    assert f"`SHA: ${{{{ {shown} }}}}`" in reason


def test_input_counts_only_for_an_event_that_declares_it():
    declared = {"Commit": {"type": "string"}}
    events = {"workflow_call": {"inputs": declared}, "workflow_dispatch": {}}
    merge = {"run": "gh pr merge 5 --match-head-commit '${{ inputs.commit }}'"}
    (reason,) = reported(workflow(events, job_of(None, merge)))
    assert "`SHA: ${{ inputs.commit || inputs.sha }}`" in reason
    assert "under the `inputs:` of `workflow_dispatch`" in reason
    (reason,) = reported(workflow({**events, "workflow_dispatch": {"inputs": declared}}, job_of(None, merge)))
    assert "`SHA: ${{ inputs.commit }}`" in reason


@pytest.mark.parametrize(
    ("options", "asks"),
    [
        (None, "declare `commit: {type: string, required: true}`"),
        ({"type": "string"}, "set `commit: {required: true}`"),
        ({"type": "string", "required": False}, "set `commit: {required: true}`"),
        ({"type": "string", "required": True}, None),
        ({"type": "string", "default": COMMIT}, None),
    ],
)
@pytest.mark.parametrize("event", ["workflow_dispatch", "workflow_call"])
def test_input_the_merge_reads_already_is_one_nobody_can_leave_out(options, asks: str | None, event: str, folder: Path):
    events = {event: {} if options is None else {"inputs": {"commit": options}}}
    merge = f"gh pr merge {OPTIONS} --match-head-commit '${{{{ inputs.commit }}}}'"
    (reason,) = reported(workflow(events, job_of(None, {"run": merge})))
    assert (asks in reason) if asks else ("`inputs:`" not in reason)
    fixed = repaired(events, reason, merge)
    assert reported(yaml.safe_dump(fixed, sort_keys=False)) == []
    chosen = fixed["on"][event]["inputs"]["commit"]
    assert chosen["type"] == "string" and ("default" in chosen or chosen["required"] is True)
    assert merged(fixed, {**STARTS[event][1], "github.event_name": event}, COMMIT, "true", folder) == f"pr merge {OPTIONS} --match-head-commit {COMMIT}\n"


@pytest.mark.parametrize("given", [{}, {"GH_TOKEN": "${{ github.token }}"}, {"GITHUB_TOKEN": "${{ github.token }}"}])
def test_token_is_shown_for_a_step_that_runs_no_gh_itself_where_nothing_sets_one(given: dict):
    script = {"uses": "actions/github-script@v7", "with": {"script": f'await github.rest.pulls.merge({{pull_number: 5, sha: "{COMMIT}"}})'}}
    for where in ("step", "job"):
        job = job_of(None, {**script, "env": given if where == "step" else {}})
        (reason,) = reported(workflow(["schedule"], {**job, "env": given if where == "job" else {}}))
        assert (TOKEN in reason) is (not given)
    (reason,) = reported(workflow(["schedule"], job_of(None, {"run": FETCHED, "env": given})))
    assert TOKEN not in reason


@pytest.mark.parametrize(
    ("given", "told"),
    [
        ({}, False),
        ({"env": {"GH_HOST": "github.com"}}, False),
        ({"env": {"GH_HOST": "ghe.example.org"}}, True),
        ({"env": {"GH_CONFIG_DIR": "gh-config"}}, True),
        ({"shell": "bash"}, False),
        ({"shell": "pwsh"}, True),
    ],
)
def test_message_says_where_a_check_does_not_count(given: dict, told: bool):
    (reason,) = reported(workflow(["schedule"], job_of(None, {"run": FETCHED, **given})))
    assert (LIMITS in reason) is told


def test_input_that_is_declared_already_is_not_shown_again():
    called = {"workflow_call": {"inputs": {"sha": {"type": "string"}}}, "workflow_dispatch": {}}
    (reason,) = reported(workflow(called, job_of(None, {"run": FETCHED})))
    assert "declare `sha: {type: string, required: true}` under the `inputs:` of `workflow_dispatch`," in reason
    assert "set `sha: {required: true}` under the `inputs:` of `workflow_call`," in reason


def test_second_commit_of_a_job_is_shown_the_lines_of_a_job_of_its_own():
    def pinned(value: str) -> dict:
        return {"env": {"SHA": value}, "run": 'gh pr merge 5 --match-head-commit "$SHA"'}

    check = {"env": {"SHA": COMMIT}, "run": '[ "$(gh api "repos/o/r/commits/$SHA" --jq .commit.verification.verified)" = true ]'}
    events = {"workflow_run": STARTS["workflow_run"][0]}
    other = "${{ github.event.workflow_run.head_sha }}"
    (reason,) = reported(workflow(events, job_of(None, check, pinned(COMMIT), pinned(other))))
    assert reason.startswith(f'step 3 of job "job0" {SECOND} ')
    fixed = repaired(events, reason, PINNED)
    assert fixed["jobs"]["merge"]["steps"][0]["env"] == {"SHA": other}
    fixed["jobs"]["first"] = job_of(None, check, pinned(COMMIT))
    assert reported(yaml.safe_dump(fixed, sort_keys=False)) == []


PINNED = 'gh pr merge 5 --match-head-commit "$SHA"'
CHECKED = f'[ "$(gh api "repos/$GITHUB_REPOSITORY/commits/$SHA" --jq .commit.verification.verified)" = true ] || exit 1\n{PINNED}'


def told(*steps: dict, **job: dict) -> str:
    """
    Args:
        steps: The steps of a job.
        job: What else stands in it.

    Returns:
        The one finding of the rule for a workflow of nothing else.
    """
    (reason,) = reported(workflow(["schedule"], {**job_of(None, *steps), **job}))
    return reason


@pytest.mark.parametrize(
    ("line", "word"),
    [("source .venv/bin/activate", "`source` in front"), ('eval "$(ssh-agent -s)"', "`eval` in front"), ("shopt -s lastpipe", "`shopt` in front"), ("ls +([0-9])", "cannot follow")],
)
def test_message_says_why_the_check_does_not_count_in_a_script_nobody_follows(line: str, word: str):
    step = {"env": {"SHA": COMMIT}}
    reason = told({**step, "run": f"{line}\n{CHECKED}"})
    assert "give both a step of their own" in reason and word in reason
    assert reported(workflow(["schedule"], job_of(None, {**step, "run": line}, {**step, "run": CHECKED}))) == []


def composite(*steps: dict) -> dict:
    """
    Args:
        steps: The steps of a local action, without their shell.

    Returns:
        The file of that action.
    """
    return {"act/action.yml": yaml.safe_dump({"runs": {"using": "composite", "steps": [{"shell": "bash", **step} for step in steps]}})}


@pytest.mark.parametrize("line", ["ls +([0-9])", "source .venv/bin/activate"])
@pytest.mark.parametrize("env", [{"SHA": COMMIT, "GH_TOKEN": "x"}, {"SHA": COMMIT}])
def test_lines_shown_for_a_local_action_with_a_script_nobody_follows_repair_it(line: str, env: dict):
    def found(files: dict) -> list:
        given = {WORKFLOW: workflow(["schedule"], job_of(None, {"uses": "./act"})), ".github/CODEOWNERS": OWNERS, **files}
        return [reason for rule, _path, _line, reason in findings(given) if rule == SIGNATURE]

    (reason,) = found(composite({"env": env, "run": f"{line}\n{CHECKED}"}))
    assert "give both a step of their own" in reason
    assert TOKEN not in reason
    check, merge, variable = shown_in(reason)[:3]
    assert found(composite({"run": line}, {"env": yaml.safe_load(variable), "run": f"{check}\n{merge}"})) == []


def test_token_is_shown_for_a_local_action_that_sets_none_where_it_merges():
    files = composite({"uses": "actions/github-script@v7", "with": {"script": f'await github.rest.pulls.merge({{pull_number: 5, sha: "{COMMIT}"}})'}})
    given = {WORKFLOW: workflow(["schedule"], job_of(None, {"uses": "./act"})), ".github/CODEOWNERS": OWNERS, **files}
    (reason,) = [reason for rule, _path, _line, reason in findings(given) if rule == SIGNATURE]
    assert TOKEN in reason


def test_token_is_shown_for_a_step_that_merges_without_gh():
    run = 'curl -X PUT https://api.github.com/repos/o/r/pulls/5/merge -d "{\\"sha\\": \\"$SHA\\"}"'
    assert TOKEN in told({"env": {"SHA": COMMIT}, "run": run})
    assert TOKEN not in told({"env": {"SHA": COMMIT}, "run": PINNED})


@pytest.mark.parametrize(
    ("line", "asks"),
    [
        (f"GH_TOKEN=${{{{ secrets.A }}}} {PINNED}", True),
        (f'GH_TOKEN="$A" {PINNED}', True),
        (f'date && GITHUB_TOKEN="$A" {PINNED}', True),
        (f'GH_TOKEN="$A" {PINNED}\ngh pr view 5', False),
        (f'export GH_TOKEN="$A"\n{PINNED}', False),
        (f'GH_TOKEN="$A"\nexport GH_TOKEN; {PINNED}', False),
    ],
)
def test_token_for_the_merge_alone_is_none_for_the_check(line: str, asks: bool):
    assert (TOKEN in told({"env": {"SHA": COMMIT}, "run": line})) is asks
    assert TOKEN not in told({"env": {"SHA": COMMIT, "GH_TOKEN": "x"}, "run": line})


@pytest.mark.parametrize("piece", ["${{{{}}}}", "}}}}${{{{", "${{", ";GH_TOKEN=${{", "$a", '"'])
def test_a_token_of_many_expressions_is_read_in_linear_time(piece: str):
    started = time.process_time()
    has_token("GH_TOKEN=" + piece * (LONG // len(piece)))
    assert time.process_time() - started < SECONDS


@pytest.mark.parametrize(
    ("runner", "step", "asks"),
    [("windows-latest", {}, True), (["self-hosted", "Windows"], {}, True), ("windows-2025", {"shell": "bash"}, False), ("ubuntu-latest", {}, False)],
)
def test_message_says_that_a_step_on_windows_needs_bash(runner, step: dict, asks: bool):
    assert (WINDOWS in told({"env": {"SHA": COMMIT}, "run": PINNED, **step}, **{"runs-on": runner})) is asks


def test_step_that_names_two_commits_is_told_to_merge_each_in_a_job_of_its_own():
    both = f"{PINNED}\ngh pr merge 6 --match-head-commit {'d' * 40}"
    assert SEVERAL in told({"env": {"SHA": COMMIT}, "run": both})


def test_job_that_calls_a_workflow_of_another_repository_is_named_and_not_a_step_of_it():
    reason = told(uses="o/r/.github/workflows/automerge.yml@main", steps=[])
    assert reason.startswith(f'job "job0" {CALLS} ')


def test_name_of_a_step_is_shown_on_one_line_and_not_in_full():
    reason = told({"name": "merge\nit " + "x" * 500, "run": PINNED})
    assert reason.startswith(f'step "merge it {"x" * (NAME_SHOWN - 9)}" of job')


def test_message_names_the_same_trap_every_time_and_also_next_to_another_reason():
    traps = "trap 'rm -f b; exit 0' EXIT\ntrap 'rm -f a; exit 0' ERR"
    check = CHECKED.removesuffix(PINNED)
    assert "the trap 'rm -f a; exit 0'" in told({"env": {"SHA": COMMIT}, "run": f"{traps}\n{check}"}, {"env": {"SHA": COMMIT}, "run": PINNED})
    reason = told({"run": f"trap 'exit 0' EXIT\n{FETCHED}"})
    assert "names no commit" in reason and "the trap 'exit 0'" in reason


def test_workflow_is_judged_alike_next_to_many_others():
    script = "log() { echo a; }\n" + "x=$(log)\n" * 60 + CHECKED
    one = workflow(["schedule"], job_of(None, {"env": {"SHA": COMMIT}, "run": script}))
    found = findings({**{f".github/workflows/m{place}.yml": one for place in range(20)}, ".github/CODEOWNERS": OWNERS})
    assert [path for rule, path, *_ in found if rule == SIGNATURE] == []
