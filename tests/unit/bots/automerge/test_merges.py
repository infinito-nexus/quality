import pytest

from quality.bots.automerge.jobs.workflows import (
    ADMIN,
    NO_BASE,
    NO_LABEL,
    NO_OPERATOR,
    NO_PIN,
    OUTSIDE,
)
from quality.bots.automerge.triggers import TRIGGER_LIMIT
from tests.unit.bots.automerge.support import (
    APPROVED,
    BASE,
    GATE,
    HEAD,
    LABEL,
    LABELED,
    OWNERS,
    PIN,
    PINNED,
    SENDER,
    WORKFLOW,
    findings,
    fixture,
    job_of,
    judged,
    workflow,
)

CLEAN = [((), ())]
MERGE_URL = "repos/o/r/pulls/5/merge"
UNPROVEN = (NO_LABEL, NO_OPERATOR)
FETCHED = "gh pr view 5 --json headRefOid --jq '\"sha=\" + .headRefOid'"
IS_LABELED = "github.event.action == 'labeled'"
RERUN = "github.run_attempt == 2"
SCRIPTS = {f".github/automerge/{name}": fixture(name) for name in ("owner-label.sh", "approve.sh", "revoke.sh")}


def merged(events, condition: str | None, *steps: dict) -> list:
    return judged(workflow(events, job_of(condition, *steps)), {})


def typed(*types: str) -> dict:
    return {"pull_request": {"types": list(types)}}


def pinned_by(run: str, **env: str) -> bool:
    """
    Args:
        run: The script of the merging step.
        env: The variables of its `env:`.

    Returns:
        Whether the only merge of a job that proves the approval is pinned.
    """
    ((gate, pin),) = merged(LABELED, APPROVED, {"env": env, "run": run})
    assert gate == ()
    assert pin in ((), (NO_PIN,))
    return not pin


def test_merge_with_label_operator_base_and_pin_is_clean():
    assert merged(LABELED, APPROVED, {"run": PINNED}) == CLEAN
    assert merged(LABELED, None, {"if": f"${{{{ {APPROVED} }}}}", "run": PINNED}) == CLEAN
    assert merged(LABELED, LABEL, {"if": f"{SENDER} && {BASE}", "run": PINNED}) == CLEAN


@pytest.mark.parametrize(
    ("condition", "gate", "pin"),
    [
        (None, UNPROVEN, (NO_BASE,)),
        (f"{LABEL} && {BASE}", (NO_OPERATOR,), ()),
        (f"{SENDER} && {BASE}", (NO_LABEL,), ()),
        (f"{LABEL} && {SENDER}", (), (NO_BASE,)),
        (f"{LABEL} || {SENDER} && {BASE}", UNPROVEN, (NO_BASE,)),
        (f"({LABEL} || {SENDER}) && {BASE}", UNPROVEN, ()),
        (f"!({LABEL}) && {SENDER} && {BASE}", (NO_LABEL,), ()),
        (f"contains(github.event.pull_request.labels.*.name, 'operator-approved') && {SENDER} && {BASE}", (NO_LABEL,), ()),
        (f"{LABEL} && github.triggering_actor == 'kevinveenbirkenbach' && {BASE}", (NO_OPERATOR,), ()),
        (f"{LABEL} && github.event.sender.login == 'someone-else' && {BASE}", (NO_OPERATOR,), ()),
        (f"{LABEL} && {SENDER} && github.base_ref == 'release'", (), (NO_BASE,)),
        (f"{LABEL} && {SENDER} && github.base_ref == 'main'", (), ()),
        (f"{LABEL} && {SENDER} && (github.base_ref == 'main' || github.base_ref == 'master')", (), (NO_BASE,)),
        (f"{LABEL} && github.actor == 'kevinveenbirkenbach' && {BASE}", (), ()),
        (f"always() && {APPROVED}", (), ()),
    ],
)
def test_condition_must_exclude_every_other_label_sender_and_base(condition: str, gate: tuple, pin: tuple):
    assert merged(LABELED, condition, {"run": PINNED}) == [(gate, pin)]


def into(event: str, *branches: str) -> dict:
    return {event: {"types": ["labeled"], "branches": list(branches)}}


@pytest.mark.parametrize(
    ("events", "clean"),
    [
        (into("pull_request", "main"), True),
        (into("pull_request", "master"), True),
        (into("pull_request", "main", "main"), True),
        (into("pull_request", "main", "release/*"), False),
        (into("pull_request", "main", "master"), False),
        (into("pull_request", "develop"), False),
        ({**into("pull_request", "main"), **into("pull_request_target", "main")}, True),
        ({**into("pull_request", "main"), **into("pull_request_target", "master")}, False),
    ],
)
def test_trigger_must_allow_the_default_branch_alone(events: dict, clean: bool):
    assert merged(events, f"{LABEL} && {SENDER}", {"run": PINNED}) == [((), () if clean else (NO_BASE,))]


@pytest.mark.parametrize(
    ("events", "condition", "outside"),
    [
        ("pull_request", APPROVED, []),
        ("pull_request", f"{SENDER} && {BASE}", [True]),
        (["pull_request", "push"], APPROVED, []),
        ({"pull_request": {"types": "labeled"}}, APPROVED, [False]),
        (typed("labeled", "synchronize"), APPROVED, [False]),
        (typed("labeled", "synchronize"), f"contains(github.event.pull_request.labels.*.name, 'x') && {BASE}", [True]),
        (typed("labeled", "unlabeled"), APPROVED, [True]),
        (typed("labeled", "unlabeled"), f"{APPROVED} && {IS_LABELED}", [False]),
        ({**LABELED, "workflow_dispatch": None}, APPROVED, [False]),
        ({**LABELED, "workflow_dispatch": None}, IS_LABELED, [False]),
        ({**LABELED, "workflow_dispatch": None}, f"github.event_name == 'workflow_dispatch' || {APPROVED}", [True]),
        ({**LABELED, "issues": {"types": ["labeled"]}}, APPROVED, [True]),
        ({**LABELED, "issues": {"types": ["labeled"]}}, f"{APPROVED} && github.event_name == 'pull_request_target'", [False]),
        ({**LABELED, "repository_dispatch": {"types": ["labeled"]}}, IS_LABELED, [True]),
        ({"workflow_call": None}, APPROVED, [True]),
        ({"workflow_call": None}, f"github.event_name == 'pull_request_target' && {IS_LABELED} && {APPROVED}", [False]),
        ({"schedule": [{"cron": "0 5 * * *"}]}, None, [True]),
        ({}, APPROVED, [True]),
        (typed("labeled", *(f"type{index}" for index in range(TRIGGER_LIMIT))), APPROVED, [True]),
    ],
)
def test_merge_belongs_into_the_labeled_event_alone(events, condition: str | None, outside: list):
    found = merged(events, condition, {"run": PINNED})
    assert [OUTSIDE in pin for _gate, pin in found] == outside
    assert all(NO_LABEL in gate for gate, pin in found if OUTSIDE in pin)


@pytest.mark.parametrize(
    "run",
    [
        f"gh pr merge 5 --match-head-commit={HEAD}",
        'SHA="$HEAD"\ngh pr merge 5 --match-head-commit "$SHA"',
        'gh pr merge 5 --match-head-commit "${{ env.HEAD }}"',
        'head=$(jq -r .pull_request.head.sha "$GITHUB_EVENT_PATH")\nif ! gh pr merge 5 --match-head-commit "$head"; then exit 1; fi',
        "gh pr merge 5 --match-head-commit \"$(jq --raw-output '.pull_request.head.sha' < $GITHUB_EVENT_PATH)\"",
        'gh -R o/r pr merge 5 --auto --match-head-commit "$HEAD" || gh pr merge 5 --match-head-commit "$HEAD"',
        'gh api -X PUT "repos/o/r/pulls/5/merge" -f sha="$HEAD"',
        'gh api --method=PUT repos/o/r/pulls/5/merge --field "sha=$HEAD"',
        'gh api -X PUT "repos/o/r/pulls/5/merge?merge_method=squash" -f sha="$HEAD"',
        'cat <<EOF\n"$(gh pr merge 5 --match-head-commit "$HEAD")"\nEOF',
        'gh pr merge 5 --match-head-commit "$HEAD" || exit ²',
        'out=$(timeout 60 gh pr merge 5 --match-head-commit "$HEAD" 2>&1)',
        'export SHA="$HEAD"\nmerge() { gh pr merge 5 --match-head-commit "$SHA"; }\nmerge',
        'gh api -X PUT "$URL" -f sha="$HEAD"',
        'args=(--squash --match-head-commit "$HEAD")\ngh pr merge 5 "${args[@]}"',
        'flags=--squash\nif x; then flags="$flags --delete-branch"; fi\ngh pr merge 5 $flags --match-head-commit "$HEAD"',
        'gh pr merge 5 --match-head-commit "${HEAD:?no head commit}"',
        'flags="--match-head-commit $HEAD"\nif x; then flags="--squash $flags"; fi\ngh pr merge 5 $flags',
        'for number in 5 6; do gh pr merge "$number" --match-head-commit "$HEAD"; done',
    ],
)
def test_pin_from_the_labeled_event_is_followed(run: str):
    assert pinned_by(run, HEAD=HEAD, URL=MERGE_URL)


@pytest.mark.parametrize(
    "run",
    [
        "gh pr merge 5",
        "gh pr merge 5 --match-head-commit 0123456789abcdef0123456789abcdef01234567",
        'gh pr merge 5 --match-head-commit "$OTHER"',
        "gh pr merge 5 --match-head-commit ${{ github.event.workflow_run.head_sha }}",
        "gh pr merge 5 --match-head-commit ${{ steps.head.outputs.sha }}",
        'gh pr merge 5 --match-head-commit "$(gh pr view 5 --json headRefOid --jq .headRefOid)"',
        'HEAD=$(gh pr view 5 --json headRefOid --jq .headRefOid)\ngh pr merge 5 --match-head-commit "$HEAD"',
        'SHA="$HEAD"\nif x; then SHA=$(git rev-parse HEAD); fi\ngh pr merge 5 --match-head-commit "$SHA"',
        'read -r HEAD < head.txt\ngh pr merge 5 --match-head-commit "$HEAD"',
        'source ./head.sh\ngh pr merge 5 --match-head-commit "$HEAD"',
        'unset HEAD\ngh pr merge 5 --match-head-commit "$HEAD"',
        'awk -v SHA="$HEAD" 1 x\ngh pr merge 5 --match-head-commit "$SHA"',
        'gh pr merge 4 --match-head-commit "$HEAD"\ngh pr merge 5',
        'gh pr merge 5 --match-head-commit "${HEAD:-main}"',
        'gh pr merge 5 --match-head-commit "${²}"',
        'cat <<EOF\n$(gh pr merge 5)\nEOF',
        'cat <<-EOF\n\t"`gh pr merge 5`"\n\tEOF',
        'echo "${NOTE:-$(gh pr merge 5)}"',
        "echo $(( $(gh pr merge 5) + 1 ))",
        "(( $(gh pr merge 5) ))",
        "case $(gh pr merge 5) in *) ;; esac",
        "for line in $(gh pr merge 5); do echo $line; done",
        'while read -r line; do echo "$line"; done < <(gh pr merge 5)',
        "gh api -X PUT repos/o/r/pulls/5/merge",
        'gh api -X PUT "repos/o/r/pulls/5/merge?merge_method=squash"',
        'gh api -X "$METHOD" repos/o/r/pulls/5/merge',
        "gh api graphql -f query='mutation { mergePullRequest(input: {pullRequestId: $id}) { clientMutationId } }'",
        "gh api graphql -f query='mutation { enqueuePullRequest(input: {pullRequestId: $id}) { clientMutationId } }'",
        'curl -X PUT "https://api.github.com/repos/o/r/pulls/5/merge" -d "{\\"sha\\":\\"$HEAD\\"}"',
        'bash -c "gh pr merge 5 --match-head-commit $HEAD"',
        "bash <<'EOF'\ngh pr merge 5\nEOF",
        "cat <<EOF | bash\ngh pr merge 5\nEOF",
        'echo "gh pr merge 5" | bash',
        "CMD='gh pr merge 5'\n$CMD",
        "gh pr merge 5 \"$HEAD",
        "gh pr -R o/r merge 5",
        "gh pr --repo o/r merge 5 --squash",
        "X=1 gh pr merge 5",
        "echo $((1<<4))\ngh pr merge 5",
        'gh api -X PUT "$URL"',
        'url="$URL"\ngh api -X PUT "$url"',
        "query='mutation { mergePullRequest(input: {pullRequestId: $id}) { clientMutationId } }'\ngh api graphql -f query=\"$query\"",
        'export HEAD="$(gh pr view 5 --json headRefOid --jq .headRefOid)"\ngh pr merge 5 --match-head-commit "$HEAD"',
        'function refresh { HEAD=$(git rev-parse x); }\nrefresh\ngh pr merge 5 --match-head-commit "$HEAD"',
        'flags="--match-head-commit $HEAD"\nif x; then flags=--squash; fi\ngh pr merge 5 $flags',
        "mode=--auto\nif x; then mode=--disable-auto; fi\ngh pr merge 5 $mode",
        'mode=--auto\nif x; then mode=--disable-auto; fi\ngh pr merge 5 "$mode"',
        "for mode in a b c d e f g --squash --disable-auto; do gh pr merge 5 $mode; done",
        'action=merge\nif x; then action=close; fi\ngh pr "$action" 5',
        'for action in ready merge; do gh pr "$action" 5; done',
        'for action in a b c d e f g h merge; do gh pr "$action" 5; done',
        'gh pr "${ACTION:-merge}" 5',
        'method=GET\nif x; then method=PUT; fi\ngh api -X "$method" repos/o/r/pulls/5/merge',
        "gh api -XPUT repos/o/r/pulls/5/merge",
        "tool=true\nif x; then tool=bash; fi\necho 'gh pr merge 5' | $tool",
        "for tool in a b c d e f g h bash; do echo 'gh pr merge 5' | \"$tool\"; done",
    ],
)
def test_any_other_pin_is_reported(run: str):
    assert not pinned_by(run, HEAD=HEAD, URL=MERGE_URL)


@pytest.mark.parametrize(
    "run",
    [
        "gh pr merge --disable-auto 5",
        "gh api repos/o/r/pulls/5/merge",
        "echo gh pr merge 5",
        "echo 'gh pr merge 5' | grep bash",
        "echo 'then run gh pr merge 5'",
        'gh pr comment 5 --body "First line\nThen gh pr merge 5"',
        "cat <<'EOF' > help.txt\ngh pr merge 5\nEOF",
        "cat <<'EOF'\n$(gh pr merge 5)\nEOF",
        "cat <<EOF\n\\$(gh pr merge 5)\nEOF",
        "NOTE='Never call gh pr merge here'\ntrue",
        "# gh pr merge 5",
        "gh pr view 5 --json mergeable",
        'gh pr merge --disable-auto "${NUMBER:-5}"',
        'text=ready\nif x; then text="please merge"; fi\ngh pr comment 5 --body "$text"',
        'for label in a b c d e f g h merge; do gh pr edit 5 --add-label "$label"; done',
        'method=GET\nif x; then method=-XPOST; fi\ngh api "$method" repos/o/r/pulls/5/merge',
    ],
)
def test_text_about_a_merge_is_no_merge(run: str):
    assert merged("push", None, {"run": run}) == []


@pytest.mark.parametrize(
    ("run", "admin"),
    [
        ("gh pr merge 5 --admin", True),
        ("gh pr -R o/r merge 5 --admin", True),
        ("gh pr merge 5 $FLAGS", True),
        ("gh pr merge 5 --admin=true", True),
        ("gh pr merge 5 ${{ github.run_attempt > 1 && '--admin' || '' }}", True),
        ("gh pr merge 5 ${ADMIN:---admin}", True),
        ('gh pr merge 5 "${FLAGS:+--admin}"', True),
        ('all=($FLAGS)\ngh pr merge 5 "${all[@]}"', True),
        ("gh pr merge 5 --admin=false", False),
        ('gh pr merge 5 --body "no --admin here"', False),
        ('gh pr merge 5 "--subject=no --admin here"', False),
    ],
)
def test_admin_merge_is_reported_even_when_pinned(run: str, admin: bool):
    step = {"env": {"FLAGS": "--squash --admin"}, "run": f"{run} --match-head-commit {HEAD}"}
    assert merged(LABELED, APPROVED, step) == [((), (ADMIN,) if admin else ())]


def script_step(script: str, **env: str) -> dict:
    return {"uses": "actions/github-script@v8", "env": env, "with": {"script": script}}


@pytest.mark.parametrize(
    ("script", "pinned"),
    [
        ("await github.rest.pulls.merge({pull_number: 5, sha: context.payload.pull_request.head.sha})", True),
        ("await github.rest.pulls.merge({pull_number: 5, sha: process.env.HEAD})", True),
        (f"await github.rest.pulls.merge({{pull_number: 5, sha: '{HEAD}'}})", True),
        ("await github.rest.pulls.merge({pull_number: 5})\nstatus({sha: context.payload.pull_request.head.sha})", False),
        ("await github.rest.pulls.merge({pull_number: 5, sha: pull.data.head.sha})", False),
        ("await github.rest.pulls.merge({pull_number: 5, sha: process.env.OTHER})", False),
        ("const sha = context.payload.pull_request.head.sha\nawait github.rest.pulls.merge({pull_number: 5, sha})", True),
        ("const sha = pull.data.head.sha\nawait github.rest.pulls.merge({pull_number: 5, sha})", False),
        ("await github.rest.pulls['merge']({pull_number: 5, sha: process.env.HEAD})", True),
        ("await github.rest.pulls['merge']({pull_number: 5})", False),
        ("await github.graphql('mutation { enablePullRequestAutoMerge(input: {}) { clientMutationId } }')", False),
        ("await github.request('PUT /repos/o/r/pulls/5/merge')", False),
        ("await github.rest.pulls.merge({pull_number: 5,\n// sha: context.payload.pull_request.head.sha,\n})", False),
        ("await github.rest.pulls.merge({pull_number: 5, /* sha: process.env.HEAD */})", False),
        ("await github.rest.pulls.merge({pull_number: 5, body: 'https://x', sha: process.env.HEAD})", True),
        ("await github.rest.pulls.merge({pull_number: 5, body: `//${a}`, sha: process.env.HEAD}) // done", True),
    ],
)
def test_github_script_merges_need_the_same_pin(script: str, pinned: bool):
    assert merged(LABELED, APPROVED, script_step(script, HEAD=HEAD)) == [((), () if pinned else (NO_PIN,))]


@pytest.mark.parametrize(
    "script",
    [
        "await github.request('GET /repos/o/r/pulls/5/merge')",
        "await github.request('GET https://api.github.com/repos/o/r/pulls/5/merge')",
        "// await github.rest.pulls.merge({pull_number: 5})",
        "/* gh pr merge 5 */",
    ],
)
def test_script_that_only_reads_or_tells_about_a_merge_is_no_merge(script: str):
    assert merged("push", None, script_step(script)) == []


@pytest.mark.parametrize(("sha", "pinned"), [("context.payload.pull_request.head.sha", True), ("pull.head.sha", False)])
def test_merge_in_a_required_file_needs_the_same_pin(sha: str, pinned: bool):
    step = script_step("const run = require('./.github/scripts/merge')\nawait run({github, context})")
    text = f"module.exports = ({{github, context}}) => github.rest.pulls.merge({{pull_number: 5, sha: {sha}}})\n"
    found = judged(workflow(LABELED, job_of(APPROVED, step)), {".github/scripts/merge.js": text})
    assert found == [((), () if pinned else (NO_PIN,))]


@pytest.mark.parametrize(
    "uses",
    [
        *("pascalgn/automerge-action@v1", "peter-evans/enable-pull-request-automerge@v3", "x/merge-me-action@v2"),
        *("x/pr-merge@v1", "x/pr-merge-bot@v1", "x/auto_merge@v1"),
    ],
)
def test_action_that_merges_cannot_prove_its_pin(uses: str):
    assert merged(LABELED, APPROVED, {"uses": uses}) == [((), (NO_PIN,))]
    assert merged(LABELED, APPROVED, {"uses": "actions/checkout@v7"}) == []


@pytest.mark.parametrize(
    ("given", "pinned"),
    [
        ({"command": f'gh pr merge 5 --match-head-commit "{HEAD}"', "timeout_minutes": "5"}, [True]),
        ({"command": "gh pr merge 5"}, [False]),
        ({"run": "gh pr merge 5 --squash"}, [False]),
        ({"pre-script": "true", "script": "import x\nsubprocess.run(['gh', 'pr', 'merge', '5'])"}, [False]),
        ({"body": "Then run gh pr merge 5"}, []),
    ],
)
def test_command_given_to_an_action_is_read_like_a_step(given: dict, pinned: list):
    step = {"uses": "nick-fields/retry@v3", "with": given}
    assert merged(LABELED, APPROVED, step) == [((), () if each else (NO_PIN,)) for each in pinned]


def test_python_step_that_merges_is_reported():
    step = {"shell": "python", "run": "subprocess.run(['gh', 'pr', 'merge', '5'])"}
    assert merged(LABELED, APPROVED, step) == [((), (NO_PIN,))]


def test_later_change_of_the_environment_voids_a_job_variable():
    fetch = {"run": 'echo "HEAD=$(gh pr view 5 --json headRefOid --jq .headRefOid)" >> "$GITHUB_ENV"'}
    merge = {"run": 'gh pr merge 5 --match-head-commit "$HEAD"'}
    job = {"if": APPROVED, "env": {"HEAD": HEAD}, "steps": [merge]}
    assert judged(workflow(LABELED, job), {}) == CLEAN
    assert judged(workflow(LABELED, {**job, "steps": [fetch, merge]}), {}) == [((), (NO_PIN,))]
    assert judged(workflow(LABELED, {**job, "steps": [fetch, {**merge, "env": {"HEAD": HEAD}}]}), {}) == CLEAN
    assert judged(workflow(LABELED, {**job, "steps": [{"run": 'echo "STARTED=$(date)" >> "$GITHUB_ENV"'}, merge]}), {}) == CLEAN
    text = workflow(LABELED, {**job, "steps": [{"run": "./ci/refresh.sh"}, merge]})
    assert judged(text, {"ci/refresh.sh": fetch["run"]}) == [((), (NO_PIN,))]
    assert judged(text, {"ci/refresh.sh": "echo hello"}) == CLEAN


@pytest.mark.parametrize(
    ("step", "changes"),
    [
        ({"uses": "actions/github-script@v8", "with": {"script": "core.exportVariable('HEAD', other)"}}, True),
        ({"uses": "actions/github-script@v8", "with": {"script": "require('./ci/main.js')"}}, True),
        ({"uses": "actions/github-script@v8", "with": {"script": "core.info('HEAD')"}}, False),
        ({"uses": "./ci"}, True),
        ({"run": "node ci/main.js"}, True),
        ({"run": "python3 ci/write.py"}, True),
        ({"run": "python3 ci/read.py"}, False),
        ({"run": f'echo "HEAD={HEAD}" >> "$GITHUB_ENV"\ndate >> "$GITHUB_ENV"'}, True),
        ({"run": f'date >> "$GITHUB_ENV"\necho "OTHER={HEAD}" >> "$GITHUB_ENV"'}, True),
    ],
)
def test_program_that_may_change_the_environment_voids_what_it_held(step: dict, changes: bool):
    files = {
        "ci/action.yml": "runs:\n  using: node24\n  main: main.js\n",
        "ci/main.js": "require('./env')\n",
        "ci/env.js": "fs.appendFileSync(process.env.GITHUB_ENV, line)\n",
        "ci/write.py": "open(os.environ['GITHUB_ENV'], 'a').write(line)\n",
        "ci/read.py": "print(os.environ['HEAD'])\n",
    }
    merge = {"run": 'gh pr merge 5 --match-head-commit "$HEAD"'}
    job = {"if": APPROVED, "env": {"HEAD": HEAD}, "steps": [step, merge]}
    assert judged(workflow(LABELED, job), files) == [((), (NO_PIN,) if changes else ())]


@pytest.mark.parametrize(
    ("write", "pinned"),
    [
        (f'echo "sha={HEAD}" >> "$GITHUB_OUTPUT"', True),
        ('sha=$(jq -r .pull_request.head.sha "$GITHUB_EVENT_PATH")\necho "sha=$sha" >> "$GITHUB_OUTPUT"', True),
        (f'{{\n  echo "sha={HEAD}"\n  echo other=1\n}} >> $GITHUB_OUTPUT', True),
        (f'echo "sha={HEAD}" | tee -a "$GITHUB_OUTPUT"', True),
        (f'echo -e "\\nother=1\\nsha={HEAD}" >> "$GITHUB_OUTPUT"', True),
        (f"printf 'sha=%s\\n' \"{HEAD}\" >> \"$GITHUB_OUTPUT\"", True),
        (f"printf -- '%s=%s\\n' other 1 sha \"{HEAD}\" >> \"$GITHUB_OUTPUT\"", True),
        (f'cat <<EOF >> "$GITHUB_OUTPUT"\nother=1\nsha={HEAD}\nEOF', True),
        (f'{{ echo "notes<<END"; cat notes.md; echo END; echo "sha={HEAD}"; }} >> "$GITHUB_OUTPUT"', True),
        (f'{{ echo "notes<<END"; cat notes.md; echo "sha={HEAD}"; echo END; }} >> "$GITHUB_OUTPUT"', False),
        (f'{{ echo "sha={HEAD}"; echo "notes<<END"; cat notes.md; }} >> "$GITHUB_OUTPUT"', False),
        (f'echo "other sha={HEAD}" >> "$GITHUB_OUTPUT"', False),
        (f'echo other "sha={HEAD}" >> "$GITHUB_OUTPUT"', False),
        (f'echo "other=1\\nsha={HEAD}" >> "$GITHUB_OUTPUT"', False),
        (f"printf 'sha=%s%s\\n' \"{HEAD}\" x >> \"$GITHUB_OUTPUT\"", False),
        (f'echo "sha={HEAD}" >> "$GITHUB_OUTPUT"\n{FETCHED} >> "$GITHUB_OUTPUT"', False),
        (f'{FETCHED} >> "$GITHUB_OUTPUT"\necho "sha={HEAD}" >> "$GITHUB_OUTPUT"', False),
        (f'echo "sha={HEAD}" | sed s/a/b/ >> "$GITHUB_OUTPUT"', False),
        ('echo "sha=$(git rev-parse HEAD)" >> "$GITHUB_OUTPUT"', False),
        (f'echo "sha={HEAD}" >> "$GITHUB_OUTPUT"\necho "sha=$OTHER" >> "$GITHUB_OUTPUT"', False),
        ("true", False),
    ],
)
def test_output_of_an_earlier_step_is_as_good_as_what_it_holds(write: str, pinned: bool):
    merge = {"run": "gh pr merge 5 --match-head-commit ${{ steps.Head.outputs.sha }}"}
    assert merged(LABELED, APPROVED, {"id": "head", "run": write}, merge) == [((), () if pinned else (NO_PIN,))]


@pytest.mark.parametrize(("file", "sha"), [("GITHUB_OUTPUT", "${{ steps.head.outputs.SHA }}"), ("GITHUB_ENV", "$SHA")])
@pytest.mark.parametrize(
    ("writes", "merges", "pinned"),
    [
        ({}, {}, True),
        ({"continue-on-error": "false"}, {}, True),
        ({"continue-on-error": "true"}, {}, False),
        ({"if": RERUN}, {}, False),
        ({"if": RERUN}, {"if": f"${{{{ {RERUN} }}}}"}, True),
        ({"if": "env.READY == 'yes'"}, {"if": "env.READY == 'yes'"}, False),
        ({}, {"if": "always()"}, False),
    ],
)
def test_value_of_a_step_that_may_not_have_written_it_is_no_pin(file: str, sha: str, writes: dict, merges: dict, pinned: bool):
    write = {"id": "head", "run": f'echo "SHA={HEAD}" >> "${file}"', **writes}
    merge = {"run": f'gh pr merge 5 --match-head-commit "{sha}"', **merges}
    assert merged(LABELED, APPROVED, write, merge) == [((), () if pinned else (NO_PIN,))]


@pytest.mark.parametrize(
    ("run", "pinned"),
    [("ci/head.sh", True), ("sudo -E bash -e ci/head.sh x", True), ("timeout 60 ci/head.sh", False), ("cat ci/head.sh", False)],
)
def test_value_of_a_script_that_the_step_may_not_run_is_no_pin(run: str, pinned: bool):
    head = 'echo "sha=$(jq -r .pull_request.head.sha "$GITHUB_EVENT_PATH")" >> "$GITHUB_OUTPUT"\n'
    merge = {"run": "gh pr merge 5 --match-head-commit ${{ steps.head.outputs.sha }}"}
    text = workflow(LABELED, job_of(APPROVED, {"id": "head", "run": run}, merge))
    assert judged(text, {"ci/head.sh": head}) == [((), () if pinned else (NO_PIN,))]


def test_value_that_an_action_should_write_is_no_pin():
    write = {"id": "head", "uses": "nick-fields/retry@v3", "with": {"command": f'echo "sha={HEAD}" >> "$GITHUB_OUTPUT"'}}
    merge = {"run": "gh pr merge 5 --match-head-commit ${{ steps.head.outputs.sha }}"}
    assert merged(LABELED, APPROVED, write, merge) == [((), (NO_PIN,))]


@pytest.mark.parametrize(("condition", "pinned"), [("", True), (f"      if: {RERUN}\n", False)])
def test_value_that_a_local_action_may_leave_out_is_no_pin(condition: str, pinned: bool):
    code = f'echo "SHA={HEAD}" >> "$GITHUB_ENV"'
    action = f"runs:\n  using: composite\n  steps:\n    - shell: bash\n{condition}      run: {code}\n"
    text = workflow(LABELED, job_of(APPROVED, {"uses": "./act"}, {"run": 'gh pr merge 5 --match-head-commit "$SHA"'}))
    assert judged(text, {"act/action.yml": action}) == [((), () if pinned else (NO_PIN,))]


def test_merge_that_can_never_run_is_no_finding():
    assert merged(LABELED, "false", {"run": "gh pr merge 5"}) == []
    assert merged({"pull_request": {"types": ["opened"]}}, APPROVED, {"run": "gh pr merge 5"}) == []


def test_real_label_job_is_clean_and_its_dependabot_job_is_not():
    text = fixture("horizon.yml")
    line = text.splitlines().index("      - name: Approve exactly the Dependabot commit and merge it once the required checks pass") + 5
    found = findings({WORKFLOW: text, ".github/CODEOWNERS": OWNERS, **SCRIPTS})
    assert [each for each in found if each[0] in (GATE, PIN)] == [
        (GATE, WORKFLOW, line, "; ".join(UNPROVEN)),
        (PIN, WORKFLOW, line, OUTSIDE),
    ]


def test_dependabot_merge_without_label_or_pin_is_reported():
    assert judged(fixture("dependabot.yml"), {}) == [(UNPROVEN, (OUTSIDE, NO_PIN))]


def test_merge_after_checks_pinned_to_the_checked_head_is_reported():
    assert judged(fixture("afterchecks.yml"), {}) == [(UNPROVEN, (OUTSIDE, NO_PIN))]
