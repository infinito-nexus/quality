import pytest
import yaml

from quality.bots.automerge.jobs.workflows import NO_COMMIT
from tests.unit.bots.automerge.support import APPROVED, HEAD, job_of
from tests.unit.bots.automerge.test_signature import (
    ENV,
    MERGE,
    OTHER_HEAD,
    VERIFIED,
    clean,
    signatures,
)

RUN = "github.event.workflow_run.pull_requests[0].head.sha"


def pinned(value: str) -> dict:
    return {"SHA": value if value.startswith(("$", "'")) else "${{ " + value + " }}"}


@pytest.mark.parametrize(
    ("value", "same"),
    [
        (RUN, "github.event.workflow_run['pull_requests'][0].head['sha']"),
        ("github.event.client_payload.head-sha", "github.event.client_payload['head-sha']"),
        ("inputs.sha", "inputs['sha']"),
        ("github.event.inputs.sha", "github.event.inputs.SHA"),
        ("github.sha", "github.sha"),
        ("matrix.pull.sha", "matrix['pull'].sha"),
        ("needs.gate.outputs.head-sha", "needs.gate.outputs['head-sha']"),
        ("github.event.pull_request.head.sha || inputs.sha", "github.event.pull_request.head.sha||inputs.sha"),
        ("inputs.sha || ''", "inputs.sha || ''"),
    ],
)
def test_value_the_job_did_not_fetch_itself_names_one_commit(value: str, same: str):
    check, merge = {"env": pinned(value), "run": VERIFIED}, {"env": pinned(same), "run": MERGE}
    assert clean(check, merge, files={})
    assert not clean({"run": VERIFIED}, merge, files={})
    assert not clean({"run": "true"}, merge, files={})


@pytest.mark.parametrize(
    ("value", "other"),
    [
        (RUN, "github.event.workflow_run.pull_requests[1].head.sha"),
        ("inputs.sha", "inputs.other"),
        ("github.sha", HEAD),
        ("inputs.sha || github.sha", "github.sha || inputs.sha"),
    ],
)
def test_check_of_one_such_value_proves_nothing_for_another_one(value: str, other: str):
    assert not clean({"env": pinned(value), "run": VERIFIED}, {"env": pinned(other), "run": MERGE}, files={})


@pytest.mark.parametrize(
    "value",
    [
        "vars.SHA",
        "secrets.SHA",
        "env.SHA_OF_THE_RUNNER",
        "github.event.workflow_run.pull_requests.*.head.sha",
        "github.event.workflow_run.pull_requests[matrix.place].head.sha",
        "fromJSON(needs.list.outputs.pull).sha",
        "inputs.sha && github.sha",
        "steps.fetch.outputs.sha || github.sha",
    ],
)
def test_value_that_can_change_or_that_nobody_can_name_is_refused(value: str):
    assert not clean({"env": pinned(value), "run": f"{VERIFIED}\n{MERGE}"}, files={})


def test_commit_the_job_fetches_into_an_output_stays_refused_behind_another_value():
    fetch = {"id": "fetch", "run": f'echo "sha={OTHER_HEAD[1:-1]}" >> "$GITHUB_OUTPUT"'}
    assert not clean(fetch, {"env": pinned("steps.fetch.outputs.sha || github.sha"), "run": f"{VERIFIED}\n{MERGE}"}, files={})


def test_input_of_an_action_with_another_value_in_each_use_is_another_commit():
    def action(run: str) -> str:
        step = {"shell": "bash", "env": pinned("inputs.sha || github.sha"), "run": run}
        return yaml.safe_dump({"inputs": {"sha": {}}, "runs": {"using": "composite", "steps": [step]}})

    files = {"check/action.yml": action(VERIFIED), "merge/action.yml": action(MERGE), "both/action.yml": action(f"{VERIFIED}\n{MERGE}")}
    given = [{"uses": f"./{name}", "with": {"sha": f"${{{{ inputs.{name} }}}}"}} for name in ("check", "merge")]
    assert not clean(*given, files=files)
    assert clean({"uses": "./both", "with": {"sha": "${{ inputs.check }}"}}, files=files)


@pytest.mark.parametrize(
    ("value", "read"),
    [
        ("github.event.workflow_run.head_sha", "context.payload.workflow_run.head_sha"),
        ("github.event.workflow_run.head_sha", "context.payload.workflow_run?.head_sha"),
        (RUN, "context.payload.workflow_run.pull_requests[0].head.sha"),
        ("github.event.client_payload.head-sha", 'context.payload.client_payload["head-sha"]'),
        ("github.event.client_payload.head-sha", "context.payload.client_payload['head-sha']"),
        ("github.event.pull_request.head.sha", "context.payload.pull_request['head'].sha"),
        ("github.sha", "context.sha"),
    ],
)
@pytest.mark.parametrize("script", ["await github.rest.pulls.merge({pull_number: 5, sha: %s});", "const sha = %s;\nawait github.rest.pulls.merge({pull_number: 5, sha});"])
def test_event_a_script_of_github_reads_is_the_event_of_the_workflow(value: str, read: str, script: str):
    merge = {"uses": "actions/github-script@v7", "with": {"script": script % read}}
    assert clean({"env": pinned(value), "run": VERIFIED}, merge, files={})
    assert not clean(merge, files={})
    assert not clean({"env": pinned("github.event.workflow_run.other"), "run": VERIFIED}, merge, files={})
    assert not clean({"env": pinned(value), "run": f"{VERIFIED} || true"}, merge, files={})


@pytest.mark.parametrize("read", ["context.payload.workflow_run[place].head_sha", "payload.workflow_run.head_sha", "context.payload.head_sha + suffix", "pull.data.head.sha"])
def test_value_a_script_of_github_works_out_names_no_commit(read: str):
    merge = {"uses": "actions/github-script@v7", "with": {"script": f"await github.rest.pulls.merge({{pull_number: 5, sha: {read}}});"}}
    assert not clean({"env": pinned("github.event.workflow_run.head_sha"), "run": VERIFIED}, merge, files={})


@pytest.mark.parametrize(
    "line",
    [
        'export "SHA=$OTHER"',
        'declare "SHA=$OTHER"',
        'name=SHA\nexport "$name=$OTHER"',
        "trap 'SHA=$OTHER' DEBUG",
        "wait -p SHA",
        'read -r "SHA[0]" < file',
        'unset "all[1]" "all[2]"',
    ],
)
def test_commit_that_changes_between_the_check_and_the_merge_is_not_the_checked_one(line: str):
    words = 'all=(--merge --match-head-commit "$SHA")'
    merge = 'gh pr merge "${all[@]}" "$URL"' if line.startswith("unset") else MERGE
    (reason,) = signatures({**job_of(APPROVED, {"run": f"{words}\n{VERIFIED} || exit 1\n{line}\n{merge}"}), "env": ENV}, files={})
    assert NO_COMMIT in reason
    assert clean({"run": f"{words}\n{VERIFIED} || exit 1\n{merge}"}, files={})


@pytest.mark.parametrize(
    "script",
    [
        "{check} || exit 1\nexport SHA URL\n{merge}",
        "{check} || exit 1\nfor try in 1 2 3; do {merge} && break; sleep 5; done",
        'pin="$SHA"\nend() {{ gh pr merge --merge --match-head-commit "$1" "$URL"; }}\n{check} || exit 1\nend "$pin"',
        '{check} || exit 1\nset -- --merge --match-head-commit "$SHA"\ngh pr merge "$@" "$URL"',
        '{check} || exit 1\nall=(--merge --match-head-commit "$SHA")\n[ -z "$X" ] || all+=(--auto)\ngh pr merge "${{all[@]}}" "$URL"',
        "{check} || exit 1\ndate & wait\n{merge}",
    ],
)
def test_commit_a_script_hands_on_after_the_check_is_the_checked_one(script: str):
    assert clean({"run": script.format(check=VERIFIED, merge=MERGE)}, files={})
