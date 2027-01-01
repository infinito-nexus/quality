import pytest

from quality.bots.automerge.jobs.workflows import NO_OPERATOR, NO_PIN
from tests.unit.bots.automerge.support import (
    APPROVED,
    BASE,
    HEAD,
    LABEL,
    LABELED,
    PINNED,
    job_of,
    judged,
    workflow,
)

CONDITION = f"{LABEL} && {BASE}"
ACTOR = {"ACTOR": "${{ github.event.sender.login }}"}
COMPARED = '[ "$ACTOR" = kevinveenbirkenbach ]'
GUARD = "ci/guard.sh"
MERGE = "ci/merge.sh"
OTHERS = {"CODEOWNERS": "* @kevinveenbirkenbach @someone-else\n"}
OTHER_HEAD = "gh pr view 5 --json headRefOid --jq .headRefOid"
OWN = 'gh pr merge 5 --match-head-commit "$HEAD"'
AUTHOR = "$(gh api repos/kevinveenbirkenbach/demo/pulls/5 --jq .user.login)"
READS_OWNERS = 'grep -qx "* @$ACTOR" .github/CODEOWNERS'


def proven(*steps: dict, files: dict) -> bool:
    """
    Args:
        steps: The steps of a job whose `if:` tests label and base alone.
        files: Path to text of the other tracked files.

    Returns:
        Whether its only merge counts as approved by the operator.
    """
    ((gate, pin),) = judged(workflow(LABELED, job_of(CONDITION, *steps)), files)
    assert pin == ()
    assert gate in ((), (NO_OPERATOR,))
    return not gate


@pytest.mark.parametrize(
    "run",
    [
        COMPARED,
        'test "${{ github.actor }}" = "kevinveenbirkenbach"',
        f"{COMPARED} && echo yes",
        f"{COMPARED} || exit 1",
        f"{COMPARED} || {{ echo no; exit 1; }}",
        'if [ "$ACTOR" != "$OPERATOR" ]; then\n  echo "$ACTOR may not"\n  exit 1\nfi',
        'case "$ACTOR" in kevinveenbirkenbach) ;; *) exit 1 ;; esac',
        'who=$(jq -r .sender.login "$GITHUB_EVENT_PATH")\n[[ $who == kevinveenbirkenbach ]]',
        READS_OWNERS,
        '[ "* @$ACTOR" = "$(head -n 1 .github/CODEOWNERS)" ]',
        'grep -qx kevinveenbirkenbach <<< "$ACTOR"',
        'awk -v who="$ACTOR" \'BEGIN { exit who != "kevinveenbirkenbach" }\'',
        f"{COMPARED} || exit -1",
    ],
)
def test_earlier_step_that_fails_for_anyone_else_proves_the_operator(run: str):
    guard = {"env": {**ACTOR, "OPERATOR": "kevinveenbirkenbach"}, "run": run}
    assert proven(guard, {"run": PINNED}, files={})


@pytest.mark.parametrize(
    "run",
    [
        "true",
        'echo "$ACTOR is kevinveenbirkenbach"',
        'gh pr comment 5 --body "@kevinveenbirkenbach: $ACTOR set the label"',
        '[ "$ACTOR" = someone-else ]',
        '[ "$ACTOR" = kevinveenbirkenbach-bot ]',
        '[ "$NUMBER" = kevinveenbirkenbach ]',
        f"{COMPARED} || true",
        f"{COMPARED} && echo yes\necho checked",
        f"set +e\n{COMPARED}\necho checked",
        *(
            f"{switch}\n{COMPARED}\necho checked"
            for switch in (
                "shopt -uo errexit",
                "shopt -uo -- errexit",
                "shopt -puo errexit",
                "shopt -u -o {pipefail,errexit}",
                "set +ou errexit",
                "set +o err{exit,}",
                "set +e\nset -o {pipefail,errexit}",
                "set +e\nshopt -suo errexit || true",
            )
        ),
        f"{COMPARED} || {{ echo no; exit 0; }}",
        f"{COMPARED} || exit 256",
        f"if {COMPARED}; then echo yes; fi",
        "test \"$(gh api repos/o/r/issues/5/events --jq '.[0].actor.login')\" = kevinveenbirkenbach",
        'grep -qvx kevinveenbirkenbach <<< "$ACTOR" || exit 1',
        'awk -v who="$ACTOR" \'$1 == who\' <<< kevinveenbirkenbach',
        'curl -d "$ACTOR kevinveenbirkenbach" https://example.org',
        '[ "$ACTOR kevinveenbirkenbach" = "$ACTOR kevinveenbirkenbach" ]',
        "[ \"$ACTOR\" = \"${{ github.actor || 'kevinveenbirkenbach' }}\" ]",
        "[ \"$ACTOR\" = \"${{ github.event.pull_request.user.login || 'kevinveenbirkenbach' }}\" ]",
        f'[ "$ACTOR" = "{AUTHOR}" ]',
        f'[[ "$ACTOR" == "{AUTHOR}" ]]',
        f'author="{AUTHOR}"\n[ "$author" = "$ACTOR" ] || exit 1',
        f'case "$ACTOR" in "{AUTHOR}") ;; *) exit 1 ;; esac',
    ],
)
def test_step_that_lets_anyone_pass_proves_nothing(run: str):
    assert not proven({"env": ACTOR, "run": run}, {"run": PINNED}, files={})


@pytest.mark.parametrize(
    ("guard", "merge", "holds"),
    [
        ({}, {}, True),
        ({"if": "github.actor != 'x'"}, {"if": "${{ github.actor  != 'x' }}"}, True),
        ({"if": "github.actor != 'x'"}, {}, False),
        ({}, {"if": "always()"}, False),
        ({}, {"if": "!cancelled()"}, False),
        ({}, {"if": "success()"}, True),
        ({}, {"if": "success() && github.actor != 'x'"}, True),
        ({}, {"if": "success() || github.actor != 'x'"}, False),
        ({"continue-on-error": True}, {}, False),
        ({"continue-on-error": False}, {}, True),
        ({"shell": "bash {0}"}, {}, False),
        ({"shell": "bash"}, {}, True),
        ({"shell": "python"}, {}, False),
    ],
)
def test_failure_of_the_guard_must_keep_the_merge_from_running(guard: dict, merge: dict, holds: bool):
    assert proven({"env": ACTOR, "run": f"{COMPARED}\necho checked", **guard}, {"run": PINNED, **merge}, files={}) is holds


@pytest.mark.parametrize(
    ("condition", "holds"),
    [
        ("env.READY == 'yes'", False),
        ("hashFiles('ready') != ''", False),
        ("job.status == 'success'", False),
        ("steps.between.outputs.ready == ''", False),
        ("steps.Guard.outcome != 'skipped'", False),
        ("steps['between'].outputs.ready == ''", False),
        ("steps.before.outputs.ready == ''", True),
        ("matrix.env == 'yes' && needs.job.result == 'success'", True),
    ],
)
def test_condition_that_a_step_can_change_does_not_tie_the_merge_to_its_guard(condition: str, holds: bool):
    guard = {"id": "guard", "if": condition, "env": ACTOR, "run": COMPARED}
    between = {"id": "between", "run": 'echo READY=yes >> "$GITHUB_ENV"'}
    assert proven({"id": "before", "run": "true"}, guard, between, {"if": condition, "run": PINNED}, files={}) is holds


@pytest.mark.parametrize(
    ("before", "after", "holds"),
    [
        (f"{COMPARED} || exit 0", "", True),
        (f"if ! {COMPARED}; then\n  echo skipped\n  exit 0\nfi", "", True),
        (f"if {COMPARED}; then", "fi", True),
        (f"if false; then\n  true\nelif {COMPARED}; then", "fi", True),
        (f"if {COMPARED}; then\n  true\nfi", "", False),
        (f"if {COMPARED}; then\n  true\nelse", "fi", False),
        (f"if ! {COMPARED}; then", "fi", False),
        ('if [ "$ACTOR" != kevinveenbirkenbach ]; then', "fi", False),
        (f"{COMPARED} || true", "exit 0", False),
        (f"set +e\n{COMPARED}", "", False),
        (f'[ -n "$STRICT" ] && {COMPARED}', "", False),
        (f'if [ -n "$STRICT" ]; then\n  {COMPARED}\nfi', "", False),
        (f'{COMPARED} || echo "not the operator"\ngh pr view 5 || exit 1', "", False),
    ],
)
def test_script_that_merges_may_leave_quietly_or_merge_in_the_branch(before: str, after: str, holds: bool):
    assert proven({"env": ACTOR, "run": f"{before}\n{PINNED}\n{after}"}, files={}) is holds


def test_command_given_to_an_action_is_no_guard():
    guard = {"uses": "nick-fields/retry@v3", "env": ACTOR, "with": {"command": COMPARED, "continue_on_error": "true"}}
    assert not proven(guard, {"run": PINNED}, files={})


def test_guard_after_the_merge_comes_too_late():
    guard = {"env": ACTOR, "run": COMPARED}
    assert not proven({"run": PINNED}, guard, files={})
    assert proven({"env": ACTOR, "run": f"{COMPARED}\n{PINNED}"}, files={})
    assert not proven({"env": ACTOR, "run": f"{PINNED}\n{COMPARED}"}, files={})


def test_owner_file_stands_for_the_operator_only_when_nobody_else_owns_everything():
    guard = {"env": ACTOR, "run": READS_OWNERS}
    assert not proven(guard, {"run": PINNED}, files=OTHERS)
    assert not proven(guard, {"run": PINNED}, files={"CODEOWNERS": "docs/ @kevinveenbirkenbach\n"})


@pytest.mark.parametrize(
    ("script", "call", "holds"),
    [
        (f"set -euo pipefail\n{COMPARED}\n", f"bash {GUARD}", True),
        (f"#!/bin/sh -e\nset -e\n{COMPARED}\n", f"./{GUARD}", True),
        (f"{COMPARED} || exit 1\n", f'"$GITHUB_WORKSPACE/{GUARD}"', True),
        (f"{COMPARED}\necho done\n", f"bash {GUARD}", False),
        (f"set -u\n{COMPARED}\necho done\n", f"bash {GUARD}", False),
        (f"set -e\n{COMPARED}\n", f"bash {GUARD} || true", False),
        (f"set -e\n{COMPARED}\n", f"shellcheck {GUARD}", False),
        ("set -e\necho hi\n", f"bash {GUARD}", False),
        (f"{COMPARED} || exit 1\n", f"for each in a b; do\n  source {GUARD}\ndone", True),
        (f"{COMPARED} || break\n", f"for each in a b; do\n  source {GUARD}\ndone", False),
    ],
)
def test_guard_script_must_stop_by_itself(script: str, call: str, holds: bool):
    assert proven({"env": ACTOR, "run": call}, {"run": PINNED}, files={GUARD: script}) is holds


@pytest.mark.parametrize(
    ("call", "found"),
    [
        (f"bash {MERGE}", True),
        (f"./{MERGE}", True),
        ("cd ci && ./merge.sh", True),
        (f'bash "$GITHUB_WORKSPACE/{MERGE}" 5', True),
        (f"nix develop --command bash {MERGE}", True),
        ("bash ci/first.sh", True),
        ("bash publish", True),
        ("bash -eu publish 5", True),
        ("source publish", True),
        ("bash -c publish", True),
        ("cat publish | bash", True),
        ("echo publish | xargs bash", True),
        ("bash ci/other.sh publish", False),
        ("cat publish", False),
        ("ls | sort publish", False),
        (f"shellcheck {MERGE}", False),
        (f"chmod +x {MERGE}", False),
        ("bash other/merge.sh", False),
    ],
)
def test_merge_in_a_tracked_script_is_found(call: str, found: bool):
    merge = "#!/bin/bash\nset -e\ngh pr merge 5\n"
    files = {MERGE: merge, "publish": merge, "ci/first.sh": "#!/bin/sh\n./merge.sh\n", "ci/other.sh": "", "other/x.sh": ""}
    expected = [((), (NO_PIN,))] if found else []
    assert judged(workflow(LABELED, job_of(APPROVED, {"run": call})), files) == expected


@pytest.mark.parametrize(
    "front",
    [
        "exec -- > log",
        "exec -cl -a own",
        "exec -z date || true",
        "exec date > none/log || true",
        "exec {logs[0]}> log",
        "shopt -s nullglob\nexec ./none*.sh",
        "shopt -s {execfail,nullglob}\nexec none || true",
        "exec() { date; }\nexec date",
        "command() { date; }\ncommand exec date",
    ],
)
def test_merge_is_found_behind_an_exec_after_which_the_shell_goes_on(front: str):
    assert judged(workflow(LABELED, job_of(CONDITION, {"run": f"{front}\ngh pr merge 5"})), {}) == [((NO_OPERATOR,), (NO_PIN,))]


@pytest.mark.parametrize(
    ("script", "step", "pinned"),
    [
        ('gh pr merge 5 --match-head-commit "$HEAD"\n', {"env": {"HEAD": HEAD}, "run": f"bash {MERGE}"}, True),
        ('gh pr merge 5 --match-head-commit "$HEAD"\n', {"run": f"bash {MERGE}"}, False),
        ('gh pr merge 5 --match-head-commit "$HEAD"\n', {"env": {"HEAD": HEAD}, "run": f"export HEAD=$({OTHER_HEAD})\n./{MERGE}"}, False),
        ('gh pr merge 5 --match-head-commit "$HEAD"\n', {"env": {"OWN": HEAD}, "run": f'HEAD="$OWN"\n./{MERGE}'}, False),
        ('gh pr merge 5 --match-head-commit "$HEAD"\n', {"env": {"OWN": HEAD}, "run": f'HEAD="$OWN" ./{MERGE}'}, True),
        ('gh pr merge 5 --match-head-commit "$1"\n', {"env": {"HEAD": HEAD}, "run": f'./{MERGE} "$HEAD"'}, True),
        ('gh pr merge 5 --match-head-commit "$1"\n', {"env": {"HEAD": HEAD}, "run": f'./{MERGE} "$({OTHER_HEAD})"'}, False),
        ('gh pr merge 5 --match-head-commit "$1"\n', {"env": {"HEAD": HEAD}, "run": f'bash -e {MERGE} "$HEAD"'}, True),
        ('gh pr merge 5 --match-head-commit "$1"\n', {"env": {"HEAD": HEAD}, "run": f'some-tool {MERGE} "$HEAD"'}, False),
        ("if x; then\n  HEAD=other\n  break\nfi\n", {"run": f'for i in a b; do\n  HEAD="{HEAD}"\n  source {MERGE}\n  {OWN}\ndone'}, True),
        ("if x; then\n  HEAD=other\n  return\nfi\n", {"env": {"HEAD": HEAD}, "run": f"source {MERGE}\n{OWN}"}, False),
    ],
)
def test_script_takes_the_pin_from_its_environment_and_arguments(script: str, step: dict, pinned: bool):
    assert judged(workflow(LABELED, job_of(APPROVED, step)), {MERGE: script}) == [((), () if pinned else (NO_PIN,))]


@pytest.mark.parametrize(
    ("path", "text", "call"),
    [
        ("ci/merge.py", 'requests.put(f"{api}/repos/o/r/pulls/{number}/merge")\n', "python3 ci/merge.py"),
        ("ci/merge.py", 'run(["gh", "pr", "merge", number])\n', "python3 -m ci.merge"),
        ("ci/merge/__main__.py", 'run(["gh", "pr", "merge", number])\n', "python3 -m ci.merge"),
        ("ci/merge.mjs", "await octokit.rest.pulls.merge({})\n", "node ci/merge.mjs"),
        ("ci/land.js", "await octokit.rest.pulls.merge({})\n", "node ci/land"),
        ("land/index.js", "await octokit.rest.pulls.merge({})\n", "node land"),
        ("land/__main__.py", 'run(["gh", "pr", "merge", number])\n', "python3 land"),
        ("ci/merge", "#!/usr/bin/env bash\ngh pr merge 5\n", "ci/merge"),
        ("land", "#!/usr/bin/env bash\ngh pr merge 5\n", "cat land | sudo -E bash"),
        ("land", "#!/usr/bin/env bash\ngh pr merge 5\n", "cat land | timeout 60 bash -s"),
    ],
)
def test_program_that_merges_cannot_prove_its_pin(path: str, text: str, call: str):
    assert judged(workflow(LABELED, job_of(APPROVED, {"run": call})), {path: text}) == [((), (NO_PIN,))]


ACTION = "runs:\n  using: composite\n  steps:\n"


@pytest.mark.parametrize(
    ("files", "pinned"),
    [
        ({".github/actions/merge/action.yml": f"{ACTION}    - run: gh pr merge 5 --match-head-commit {HEAD}\n      shell: bash\n"}, True),
        ({".github/actions/merge/action.yaml": f"{ACTION}    - run: gh pr merge 5\n      shell: bash\n"}, False),
        (
            {
                ".github/actions/merge/action.yml": f"{ACTION}    - uses: ./.github/actions/inner\n",
                ".github/actions/inner/action.yml": (
                    f"{ACTION}    - uses: ./.github/actions/merge\n    - run: gh pr merge 5\n      shell: bash\n"
                ),
            },
            False,
        ),
        (
            {
                ".github/actions/merge/action.yml": "runs:\n  using: node24\n  main: ../../../dist/index.js\n",
                "dist/index.js": "octokit.rest.pulls.merge({})\n",
            },
            False,
        ),
        (
            {
                ".github/actions/merge/action.yml": "runs:\n  using: node24\n  main: main.js\n  post: post.js\n",
                ".github/actions/merge/main.js": "",
                ".github/actions/merge/post.js": "require('child_process').execSync('gh pr merge 5')\n",
            },
            False,
        ),
        (
            {
                ".github/actions/merge/action.yml": "runs:\n  using: docker\n  image: Dockerfile\n  entrypoint: /entrypoint.sh\n",
                ".github/actions/merge/entrypoint.sh": "gh pr merge 5\n",
            },
            False,
        ),
    ],
)
def test_local_action_is_read_like_the_step_that_uses_it(files: dict, pinned: bool):
    text = workflow(LABELED, job_of(APPROVED, {"uses": "./.github/actions/merge"}))
    assert judged(text, files) == [((), () if pinned else (NO_PIN,))]


@pytest.mark.parametrize(("value", "pinned"), [(HEAD, True), ("${{ github.sha }}", False)])
def test_input_of_a_local_action_comes_from_the_step_that_uses_it(value: str, pinned: bool):
    merge = "    - run: gh pr merge 5 --match-head-commit \"$SHA\"\n      shell: bash\n      env:\n        SHA: ${{ inputs.Sha }}\n"
    text = workflow(LABELED, job_of(APPROVED, {"uses": "./.github/actions/merge", "with": {"sha": value}}))
    files = {".github/actions/merge/action.yml": f"inputs:\n  sha:\n    required: true\n{ACTION}{merge}"}
    assert judged(text, files) == [((), () if pinned else (NO_PIN,))]


def test_called_workflow_answers_for_its_own_merge():
    call = workflow(LABELED, {"if": APPROVED, "uses": "./.github/workflows/called.yml"})
    assert judged(call, {".github/workflows/called.yml": workflow({"workflow_call": None}, job_of(None, {"run": PINNED}))}) == []
