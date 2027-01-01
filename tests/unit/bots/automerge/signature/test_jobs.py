import pytest
import yaml

from tests.unit.bots.automerge.signature.test_outputs import ASKED
from tests.unit.bots.automerge.support import (
    APPROVED,
    LABELED,
    OWNERS,
    SIGNATURE,
    WORKFLOW,
    findings,
    job_of,
    workflow,
)
from tests.unit.bots.automerge.test_signature import (
    ASK,
    CALL,
    ENV,
    FIELD,
    MERGE,
    VERIFIED,
    clean,
    signatures,
)

CHECK = {"id": "check", "run": VERIFIED}
TRIED = {**CHECK, "continue-on-error": True}
STOP = {"run": "exit 1"}
WRITES = 'echo "ok=true" >> "$GITHUB_OUTPUT"'
OK = {"if": "steps.check.outputs.ok == 'true'", "run": MERGE}


def test_variable_of_the_step_that_uses_an_action_wins_over_what_a_step_in_it_writes():
    write = {"run": f'{VERIFIED} || echo "OK=no" >> "$GITHUB_ENV"'}
    for merge in ({"if": "env.OK == 'yes'", "run": MERGE}, {"run": f'[ "$OK" = yes ] || exit 1\n{MERGE}'}):
        inside, behind = action("", write, merge), action("", write)
        deeper = {**inside, "outer/action.yml": action("", {"uses": "./check"})["check/action.yml"]}
        for steps, files, holds in (
            ([{"uses": "./check"}], inside, True),
            ([{"uses": "./check", "env": {"OK": "yes"}}], inside, False),
            ([{"uses": "./outer", "env": {"OK": "yes"}}], deeper, False),
            ([{"uses": "./check", "env": {"OK": "yes"}}, merge], behind, True),
        ):
            job = {**job_of(APPROVED, *steps), "env": {**ENV, "OK": "yes"}}
            assert (signatures(job, files=files) == []) is holds


@pytest.mark.parametrize(("name", "holds"), [("GITHUB_JOB", False), ("RUNNER_OS", False), ("MY_JOB", True)])
def test_variable_that_github_sets_for_each_step_is_not_changed_by_one(name: str, holds: bool):
    write = {"run": f'{VERIFIED} || echo "{name}=no" >> "$GITHUB_ENV"'}
    assert clean(write, {"run": f'[ "${name}" != no ] || exit 1\n{MERGE}'}, files={}) is holds


def action(value: str, *steps: dict) -> dict:
    """
    Args:
        value: The value of its output `ok`.
        steps: The steps of a local action.

    Returns:
        The files of the action at ./check.
    """
    runs = {"using": "composite", "steps": [{**step, "shell": "bash"} for step in steps]}
    return {"check/action.yml": yaml.safe_dump({"outputs": {"ok": {"value": value}}, "runs": runs})}


@pytest.mark.parametrize(
    ("check", "condition"),
    [
        (TRIED, "steps.check.outcome == 'success'"),
        (TRIED, "steps.check.outcome != 'failure'"),
        (TRIED, "always() && steps.check.outcome == 'success'"),
        (CHECK, "always() && steps.check.outcome == 'success'"),
        (CHECK, "!cancelled() && steps.check.conclusion == 'success'"),
        ({**TRIED, "if": "github.actor == 'x'"}, "steps.check.outcome == 'success'"),
    ],
)
def test_merge_that_needs_the_good_outcome_of_the_check_is_clean(check: dict, condition: str):
    assert clean(check, {"if": condition, "run": MERGE}, files={})


@pytest.mark.parametrize("condition", ["steps.check.outcome != 'success'", "steps.check.outcome == 'failure'", "always() && steps.check.outcome == 'failure'"])
def test_guard_step_that_reads_the_outcome_of_the_check_keeps_the_merge_away(condition: str):
    assert clean(TRIED, {**STOP, "if": condition}, {"run": MERGE}, files={})


@pytest.mark.parametrize(
    ("check", "condition"),
    [
        (TRIED, "steps.check.conclusion == 'success'"),
        (TRIED, "steps.check.outcome == 'failure'"),
        (TRIED, "steps.other.outcome == 'success'"),
        (TRIED, "steps.check.outcome == 'success' || github.actor == 'x'"),
        ({**TRIED, "run": f"{VERIFIED} || true"}, "steps.check.outcome == 'success'"),
        ({**TRIED, "run": "true"}, "steps.check.outcome == 'success'"),
        ({**TRIED, "if": "github.actor == 'x'"}, "steps.check.outcome != 'failure'"),
        (CHECK, "always()"),
        (CHECK, "always() && steps.check.outcome != 'failure'"),
        (TRIED, "!cancelled() && steps.check.outcome != 'failure'"),
        (CHECK, "failure() && steps.check.conclusion != 'failure'"),
    ],
)
def test_condition_that_the_failed_check_meets_proves_nothing(check: dict, condition: str):
    assert not clean(check, {"if": condition, "run": MERGE}, files={})
    assert not clean({"if": condition, "run": MERGE}, check, files={})


@pytest.mark.parametrize(
    "steps",
    [
        [ASKED],
        [{"id": "s", "run": f'ok=false\nif {VERIFIED}; then ok=true; fi\necho "verified=$ok" >> "$GITHUB_OUTPUT"'}],
        [{"run": "date"}, ASKED, {"run": "echo done"}],
    ],
)
def test_output_of_a_local_action_holds_the_answer_its_steps_wrote(steps: list):
    files = action("${{ steps.s.outputs.verified }}", *steps)
    use = {"id": "check", "uses": "./check"}
    assert clean(use, OK, files=files)
    assert clean(use, {**STOP, "if": "steps.check.outputs.ok != 'true'"}, {"run": MERGE}, files=files)
    assert clean(use, {"env": {"OK": "${{ steps.check.outputs.ok }}"}, "run": f'[ "$OK" = true ]\n{MERGE}'}, files=files)
    word = action("${{ steps.t.outputs.ok }}", *steps, {"id": "t", "if": "steps.s.outputs.verified == 'true'", "run": 'echo "ok=yes" >> "$GITHUB_OUTPUT"'})
    assert clean(use, {**OK, "if": "steps.check.outputs.ok == 'yes'"}, files=word)
    says_false = "ok=false" in steps[0]["run"]
    assert clean(use, {**OK, "if": "steps.check.outputs.ok != 'false'"}, files=files) is says_false
    assert not clean(use, {**OK, "if": "steps.check.outputs.other == 'true'"}, files=files)
    assert not clean({**use, "id": "other"}, OK, files=files)


@pytest.mark.parametrize("value", ["true", "${{ steps.other.outputs.verified }}", "${{ steps.s.outputs.verified != '' }}", "${{ inputs.ok }}"])
def test_output_of_a_local_action_that_is_not_the_answer_proves_nothing(value: str):
    assert not clean({"id": "check", "uses": "./check"}, OK, files=action(value, ASKED))


def test_commit_a_local_action_puts_out_stays_a_named_commit():
    fetch = {"id": "s", "run": 'echo "sha=$(gh pr view 5 --json headRefOid --jq .headRefOid)" >> "$GITHUB_OUTPUT"'}
    files = action("${{ steps.s.outputs.sha }}", fetch)
    pinned = {"env": {"SHA": "${{ steps.head.outputs.ok }}"}}
    assert clean({"id": "head", "uses": "./check"}, {**pinned, "run": VERIFIED}, {**pinned, "run": MERGE}, files=files)


@pytest.mark.parametrize(
    "script",
    [
        f"if {VERIFIED}; then {WRITES}; fi",
        f"if {VERIFIED}; then\n{WRITES}\nelse\necho no\nfi",
        f'verified={ASK}\necho "GitHub says $verified"\nif [ "$verified" = true ]; then {WRITES}; fi',
        f'if {VERIFIED}; then echo ok=true; fi >> "$GITHUB_OUTPUT"',
        f"{CALL} --jq {FIELD} | grep -qx true && {WRITES}\ndate",
        f"sleep 1\nif {VERIFIED}; then {WRITES}; fi\ndate",
        f'echo "Is $SHA of $URL in $GITHUB_REPOSITORY verified?"\nif {VERIFIED}; then {WRITES}; fi',
        f'title="$(gh pr view 5 --json title --jq .title)"\nif {VERIFIED}; then {WRITES}; fi',
        f'if {VERIFIED}; then {WRITES}; else gh pr comment "$URL" --body "not verified"; fi',
        f"{CALL} --jq {FIELD}\nif {VERIFIED}; then {WRITES}; fi",
        f'gh pr edit 5 --add-label checked\nif {VERIFIED}; then {WRITES}; fi',
        f"cat list | grep -q x || true\ncat list > copy\nif {VERIFIED}; then {WRITES}; fi",
        f"version=$(cut -d. -f 2 VERSION)\nif {VERIFIED}; then {WRITES}; fi",
        f"head -n 2 list > copy\nif {VERIFIED}; then {WRITES}; fi",
    ],
)
def test_output_that_is_only_written_for_a_verified_commit_is_empty_without_one(script: str):
    check = {**CHECK, "run": script}
    assert clean(check, OK, files={})
    assert clean(check, {**STOP, "if": "steps.check.outputs.ok != 'true'"}, {"run": MERGE}, files={})
    assert clean(check, {"env": {"OK": "${{ steps.check.outputs.ok }}"}, "run": f'[ "$OK" = true ]\n{MERGE}'}, files={})
    assert clean(check, {"run": f'[ "${{{{ steps.check.outputs.ok }}}}" = true ]\n{MERGE}'}, files={})
    assert not clean({**check, "id": "other"}, OK, files={})


@pytest.mark.parametrize(
    "script",
    [
        f"if {VERIFIED}; then echo yes; fi\n{WRITES}",
        f"if {VERIFIED}; then echo yes; fi\ntool",
        f"if {VERIFIED}; then echo yes; fi\nnpm run check",
        f"if {VERIFIED}; then echo yes; fi\nsource settings",
        f"if {VERIFIED}; then echo yes; fi\nexec >> \"$GITHUB_OUTPUT\"\necho ok=true",
        f"if {VERIFIED}; then echo yes; fi\nexec 3>> \"$GITHUB_OUTPUT\"\necho ok=true >&3",
        f"if {VERIFIED}; then echo yes; fi\ncat other >> \"$GITHUB_OUTPUT\"",
        f"if {VERIFIED}; then echo yes; fi\n\"$TOOL\" x",
        f"if {VERIFIED}; then echo yes; fi\n./write.sh",
        f"if {VERIFIED}; then echo yes; fi\npython3 write.py",
        f"if {VERIFIED}; then echo yes; fi\neval \"$CODE\"",
        f"if {VERIFIED}; then echo yes; fi\necho \"::set-output name=ok::true\"",
        f"if {VERIFIED}; then echo yes; fi\nout=\"$GITHUB_OUTPUT\"\necho ok=true >> \"$out\"",
        f"if {VERIFIED}; then echo yes; fi\nprintf '%s\\n' ok=true | tee -a \"$GITHUB_OUTPUT\"",
        f"if {VERIFIED}; then echo yes; fi\nbash -c \"$CODE\"",
        f"trap 'exit 0' EXIT\nif {VERIFIED}; then echo yes; fi",
        f'title="$(gh pr view 5 --json title --jq .title)"\necho "$title"\nif {VERIFIED}; then echo yes; fi',
        f"printf '%s\\n' \"${{{{ github.event.pull_request.title }}}}\"\nif {VERIFIED}; then echo yes; fi",
        f"gh pr view 5\nif {VERIFIED}; then echo yes; fi",
        f"gh decide\nif {VERIFIED}; then echo yes; fi",
        f"mode=$(gh decide)\nif {VERIFIED}; then echo yes; fi",
        f"gh variable get NAME\nif {VERIFIED}; then echo yes; fi",
        f'if {VERIFIED}; then echo yes; fi\n{{ echo "ok<<EOF"; echo true; echo EOF; }} >> "$GITHUB_OUTPUT"',
        f"cat list 2> /dev/null\nif {VERIFIED}; then echo yes; fi",
        f"grep ok list\nif {VERIFIED}; then echo yes; fi",
        f"gh pr view 5 --json body | jq -r .body\nif {VERIFIED}; then echo yes; fi",
        *(
            f"if {VERIFIED}; then echo yes; fi\n{line}"
            for line in (
                "echo '::set-output name=ok::true' >&2",
                "echo '::set-output name=ok::true' > /dev/stderr",
                "x=$(echo '::set-output name=ok::true' >&2)",
                "echo '::set-output name=ok::true' | tee /dev/stderr > /dev/null",
                "printf '::%s name=ok::true\\n' set-output",
                "date '+::set-output name=ok::true'",
                "seq -f '::set-output name=ok::true' 1",
            )
        ),
    ],
)
def test_output_of_a_step_nobody_can_follow_to_the_end_proves_nothing(script: str):
    files = {"write.py": "import os\nopen(os.environ['GITHUB_OUTPUT'], 'a').write('ok=true')\n", "settings": "echo ok=true >> $GITHUB_OUTPUT\n"}
    assert not clean({**CHECK, "run": script}, OK, files=files)


@pytest.mark.parametrize(
    ("between", "holds"),
    [
        ({"uses": "some/verify@v1"}, False),
        ({"run": "npm run verify"}, False),
        ({"uses": "./.github/verify"}, False),
        ({"uses": "./.github/missing"}, False),
        ({"uses": "./.github/image"}, False),
        ({"uses": "./.github/node"}, False),
        ({"uses": "actions/github-script@v7", "with": {"script": "await exec.exec('npm', ['run', 'verify'])"}}, False),
        ({"uses": "actions/github-script@v7", "with": {"script": "console.log('done')"}}, True),
        ({"shell": "pwsh", "run": "npm run verify"}, False),
        ({"shell": "python", "run": "print(1)"}, False),
        ({"run": "source ./other.sh"}, False),
        ({"run": "shopt -s lastpipe\ndate"}, False),
        ({"run": "python3 .github/verify.py"}, False),
        ({"env": {"ACTIONS_ALLOW_UNSECURE_COMMANDS": "true"}, "run": "echo '::set-env name=OK::yes'"}, False),
        ({"uses": "actions/checkout@v4"}, True),
        ({"run": "echo done"}, True),
    ],
)
def test_word_in_a_variable_is_known_until_a_program_nobody_follows_may_set_it(between: dict, holds: bool):
    action = {
        ".github/verify/action.yml": "runs:\n  using: composite\n  steps:\n    - run: npm run verify\n      shell: bash\n",
        ".github/image/action.yml": "runs:\n  using: docker\n  image: Dockerfile\n",
        ".github/node/action.yml": "runs:\n  using: node20\n  main: index.js\n",
        ".github/node/index.js": "require('child_process').execSync('npm run verify')\n",
        ".github/verify.py": "import subprocess\n",
    }
    write = f'{VERIFIED} || exit 0\necho "OK=yes" >> "$GITHUB_ENV"'
    for merge in ({"if": "env.OK == 'yes'", "run": MERGE}, {"run": f'[ "$OK" = yes ] || exit 0\n{MERGE}'}):
        job = {**job_of(APPROVED, between, {"run": write}, merge), "env": {**ENV, "OK": "no"}}
        assert (signatures(job, files=action) == []) is holds


@pytest.mark.parametrize(
    ("start", "script", "holds"),
    [
        ("yes", f"{VERIFIED} || {{set}}no{{end}}", True),
        ("yes", f"if ! {VERIFIED}; then {{set}}no{{end}}; fi", True),
        ("no", f"if {VERIFIED}; then {{set}}yes{{end}}; else {{set}}no{{end}}; fi", True),
        ("no", f"if {VERIFIED}; then {{set}}yes{{end}}; fi", True),
        ("yes", f"if {VERIFIED}; then {{set}}yes{{end}}; fi", False),
        ("yes", f"[ -f x ] || {VERIFIED} || {{set}}no{{end}}", False),
        ("yes", f"{VERIFIED} || {{set}}no{{end}}\n[ -f x ] && {{set}}yes{{end}}", False),
    ],
)
def test_variable_of_the_job_holds_what_a_step_sets_it_to_anew(start: str, script: str, holds: bool):
    step = {"run": script.replace("{set}", 'echo "OK=').replace("{end}", '" >> "$GITHUB_ENV"')}
    for merge in ({"if": "env.OK == 'yes'", "run": MERGE}, {"run": f'[ "$OK" = yes ] || exit 1\n{MERGE}'}):
        job = {**job_of(APPROVED, step, merge), "env": {**ENV, "OK": start}}
        assert (signatures(job, files={}) == []) is holds


def test_output_of_a_step_is_not_the_one_of_a_step_with_its_name_inside_an_action():
    action = """
runs:
  using: composite
  steps:
    - {id: check, uses: some/check@v1}
    - {if: steps.check.outputs.ok == 'true', shell: bash, run: gh pr merge --merge --match-head-commit "$SHA" "$URL"}
"""
    outer = {"id": "check", "run": f"{VERIFIED} || echo no"}
    assert not clean(outer, {"uses": "./act"}, files={"act/action.yml": action})


@pytest.mark.parametrize(
    ("condition", "holds"),
    [
        ("steps.s.outputs.verified == 'true'", True),
        ("steps.s.outputs['verified'] == 'true'", True),
        ("steps['s'].outputs.verified == 'true'", True),
        ("steps['s'].outputs['verified'] != 'false'", False),
        ("steps.s.outputs.verified != 'false'", False), ("steps.s.outputs.verified == 'true' || github.actor == 'x'", False)],
)
def test_output_of_a_step_that_does_not_run_is_empty(condition: str, holds: bool):
    word = {"id": "t", "if": condition, "run": 'echo "ok=yes" >> "$GITHUB_OUTPUT"'}
    for merging in ("steps.t.outputs.ok == 'yes'", "steps.t.outputs.ok", "steps.t.outputs.ok != ''"):
        assert clean(ASKED, word, {"if": merging, "run": MERGE}, files={}) is holds
    assert not clean(ASKED, word, {"if": "steps.t.outputs.ok != 'yes'", "run": MERGE}, files={})


@pytest.mark.parametrize(
    ("value", "test", "holds"),
    [
        ("True", '[ "$MODE" = True ]', False),
        ("True", '[ "$MODE" = true ]', True),
        ("'True'", '[ "$MODE" = True ]', True),
        ("yes", '[ "$MODE" = yes ]', True),
        ("3.10", '[ "$MODE" = 3.10 ]', False),
        ("0x10", '[ "$MODE" = 0x10 ]', False),
        ("5", '[ "$MODE" = 5 ]', True),
        ("null", '[ -n "$MODE" ]', False),
        ("'null'", '[ -n "$MODE" ]', True),
    ],
)
def test_value_without_quotes_reaches_the_step_as_github_writes_it(value: str, test: str, holds: bool):
    script = f"if {test}; then {VERIFIED} || exit 1; fi\n{MERGE}"
    for where in ("step", "job"):
        job = job_of(APPROVED, {"env": {"MODE": "@"} if where == "step" else {}, "run": script})
        job["env"] = {**ENV, **({"MODE": "@"} if where == "job" else {})}
        text = workflow(LABELED, job).replace("'@'", "@").replace("@", value)
        assert ([rule for rule, *_ in findings({WORKFLOW: text, ".github/CODEOWNERS": OWNERS}) if rule == SIGNATURE] == []) is holds


@pytest.mark.parametrize(
    ("condition", "holds"),
    [("env.go == 'yes'", True), ("env.GO == 'yes' && env.go == 'no'", False), ("steps.s.outputs.count == null", False), ("steps.s.outputs.count == '1'", True)],
)
def test_condition_compares_as_github_does(condition: str, holds: bool):
    job = job_of(APPROVED, {"id": "s", "run": f'{VERIFIED} || echo no\necho "count=0" >> "$GITHUB_OUTPUT"'}, {"if": condition, "run": MERGE})
    assert (signatures({**job, "env": {**ENV, "go": "no", "GO": "yes"}}, files={}) == []) is holds


@pytest.mark.parametrize(
    ("start", "holds"),
    [
        ("ci/merge.sh", True),
        ("sudo ci/merge.sh", False),
        ("env -u MODE ci/merge.sh", False),
        ("timeout 60 env MODE=loose ci/merge.sh", False),
        ("exec ci/merge.sh", True),
        ("exec -l bash -e ci/merge.sh", True),
        ("exec -- ci/merge.sh", True),
        ("bash -c ci/merge.sh", True),
        ("exec -c ci/merge.sh", False),
        ("exec -c bash ci/merge.sh", False),
        ("exec -lc ci/merge.sh", False),
        ("exec -l -c ci/merge.sh", False),
        ("exec -caname ci/merge.sh", False),
        ("exec -a bash -c ci/merge.sh", False),
        ("exec -{c,l} ci/merge.sh", False),
        ("exec $(echo -c) ci/merge.sh", False),
        ("exec $UNSET -c ci/merge.sh", False),
        ("command exec -c ci/merge.sh", False),
    ],
)
def test_variable_is_known_in_a_script_only_when_it_surely_gets_it(start: str, holds: bool):
    files = {"ci/merge.sh": f'#!/bin/bash\nif [ "$MODE" = strict ]; then {VERIFIED} || exit 1; fi\n{MERGE}\n'}
    assert clean({"env": {"MODE": "strict"}, "run": start}, files=files) is holds


@pytest.mark.parametrize(
    ("between", "start"),
    [
        ({"uses": "some/setup@v1"}, 'bash "$DIR/merge.sh"'),
        ({"uses": "some/setup@v1"}, "gh pr $VERB --merge --match-head-commit \"$SHA\" \"$URL\""),
        ({"run": "echo"}, "shopt -s extdebug lastpipe\nbash ci/merge.sh"),
        ({"run": "echo"}, 'set -C\nbash "$DIR/merge.sh"'),
        ({"run": "echo"}, "set -C\n$MERGING"),
    ],
)
def test_merge_that_is_only_out_of_sight_behind_a_failed_check_is_reported(between: dict, start: str):
    job = job_of(APPROVED, {"run": f"{VERIFIED} || true"}, between, {"run": start})
    assert signatures({**job, "env": {**ENV, "DIR": "ci", "VERB": "merge", "MERGING": "ci/merge.sh"}}, files={"ci/merge.sh": f"{MERGE}\n"})


def test_merge_a_function_starts_only_behind_a_good_check_is_clean():
    script = f'run() {{ echo "$1"; "$@" || exit 1; }}\ncheck() {{ {VERIFIED}; }}\nrun check\nrun {MERGE}'
    assert clean({"run": script}, files={})
