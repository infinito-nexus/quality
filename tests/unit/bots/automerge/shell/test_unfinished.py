import pytest
import yaml

from tests.unit.bots.automerge.test_signature import ASK, CALL, FIELD, MERGE, VERIFIED, clean

GO_ON = {"continue-on-error": True}
ANSWER = f'echo "ok={ASK[1:-1]}" >> "$GITHUB_OUTPUT"'
FIRST_TRUE = f'echo "ok=true" >> "$GITHUB_OUTPUT"\nnpm ci\n{ANSWER}'
COMPARED = f'[ "$OK" = true ]\n{MERGE}'
GIVEN = {"OK": "${{ steps.ask.outputs.ok }}"}
ACTION = ".github/actions/ask/action.yml"


def action(script: str) -> dict:
    """
    Args:
        script: What the only step of the action runs.

    Returns:
        The file of a local action that gives on the output of that step.
    """
    inner = {"id": "inner", "shell": "bash", "run": script}
    given = {"ok": {"value": "${{ steps.inner.outputs.ok }}"}}
    return {ACTION: yaml.safe_dump({"outputs": given, "runs": {"using": "composite", "steps": [inner]}})}


@pytest.mark.parametrize(
    ("script", "asking", "merging", "holds"),
    [
        (ANSWER, {}, {}, True),
        (ANSWER, GO_ON, {}, True),
        (ANSWER, {}, {"if": "always()"}, True),
        (FIRST_TRUE, {}, {}, True),
        (FIRST_TRUE, GO_ON, {}, False),
        (FIRST_TRUE, {}, {"if": "always()"}, False),
    ],
)
def test_what_a_step_wrote_before_it_failed_counts_where_the_job_goes_on(script: str, asking: dict, merging: dict, holds: bool):
    merge = {**merging, "run": COMPARED, "env": GIVEN}
    assert clean({"id": "ask", **asking, "run": script}, merge, files={}) is holds
    assert clean({"id": "ask", **asking, "uses": "./.github/actions/ask"}, merge, files=action(script)) is holds


@pytest.mark.parametrize(
    ("body", "holds"),
    [
        (f"check() {{ {VERIFIED}; }}\ncheck", True),
        (f"check() {{ trap 'return \"$?\"' ERR; {VERIFIED}; }}\ncheck", True),
        (f"check() {{ trap 'return 0' ERR; {VERIFIED}; }}\ncheck", False),
        (f"check() {{ trap 'return 0' EXIT; {VERIFIED}; }}\ncheck", False),
        (f"set -$-\n{VERIFIED}", True),
        (f"set +$-\n{VERIFIED}", False),
    ],
)
def test_check_counts_only_while_its_failure_still_ends_the_script(body: str, holds: bool):
    assert clean({"run": f"{body}\n{MERGE}"}, files={}) is holds


@pytest.mark.parametrize(
    ("shell", "holds"),
    [
        ("bash", True),
        ("bash -e {0}", True),
        ("bash --noprofile --norc -euo pipefail {0}", True),
        ("bash -euf -o pipefail -O inherit_errexit {0}", True),
        ("bash -n {0}", False),
        ("bash -et {0}", False),
        ("bash -e -o onecmd {0}", False),
        ("bash -e -O expand_aliases {0}", False),
        ("bash -e --posix {0}", False),
        ("bash -e /dev/null {0}", False),
    ],
)
def test_check_counts_only_in_a_shell_that_runs_the_step(shell: str, holds: bool):
    assert clean({"shell": shell, "run": VERIFIED}, {"run": MERGE}, files={}) is holds


@pytest.mark.parametrize(
    ("line", "holds"),
    [
        ("set -eu", True),
        ("set -n", False),
        ("set -et", False),
        ("set -k", False),
        ("set -o keyword", False),
        ("set -o noexec", False),
        ("set -o onecmd", False),
        ("shopt -so noexec", False),
        ("alias exit=true", False),
    ],
)
def test_check_counts_only_while_the_shell_runs_what_stands_behind_it(line: str, holds: bool):
    assert clean({"run": f"{line}\n{VERIFIED}"}, {"run": MERGE}, files={}) is holds


@pytest.mark.parametrize(
    ("start", "first", "holds"),
    [
        ("bash -e check.sh", "", True),
        ("bash -e check.sh", "#!/bin/bash -n\n", True),
        ("./check.sh", "#!/usr/bin/env -S bash -e\n", True),
        ("./check.sh", "#!/usr/bin/env -S bash -Eeuo pipefail\n", True),
        ("./check.sh", "set -euo pipefail\n", True),
        ("bash -euo pipefail check.sh", "", True),
        ("bash -e -o noexec check.sh", "", False),
        ("./check.sh", "#!/usr/bin/env -S bash -eo noexec\n", False),
        ("./check.sh", "#!/bin/bash -n\n", False),
        ("bash -c ./check.sh", "#!/bin/bash -n\n", False),
        ("bash -ce ./check.sh", "#!/bin/bash -n\n", False),
        ("bash -es check.sh", "", False),
        ("./check.sh", "#!/bin/bash -s\n", False),
        ("bash -n check.sh", "", False),
        ("bash -et check.sh", "", False),
        ("SHELLOPTS=noexec bash -e check.sh", "", False),
    ],
)
def test_check_in_a_file_counts_only_where_its_shell_runs_all_of_it(start: str, first: str, holds: bool):
    assert clean({"run": start}, {"run": MERGE}, files={"check.sh": f"{first}{VERIFIED}\n"}) is holds


def test_check_counts_only_where_no_other_file_is_read_before_it():
    write = {"run": 'echo "exit 0" > first'}
    assert clean(write, {"run": VERIFIED}, {"run": MERGE}, files={})
    assert not clean(write, {"run": VERIFIED, "env": {"BASH_ENV": "first"}}, {"run": MERGE}, files={})
    assert not clean({"run": VERIFIED, "env": {"SHELLOPTS": "noexec"}}, {"run": MERGE}, files={})
    named = {"run": 'echo BASH_ENV=first >> "$GITHUB_ENV"'}
    asked = {"id": "ask", "run": ANSWER}
    assert not clean(write, named, asked, {"run": COMPARED, "env": GIVEN}, files={})


@pytest.mark.parametrize(
    ("before", "after", "holds"),
    [
        ("", "", True),
        ("", "echo true > other", True),
        ("ln -s answer other", "echo true > other", False),
        ("ln -s . folder", "echo true > folder/answer", False),
        ("cp -l answer other", "echo true > other", False),
        ("cp --symbolic-link answer other", "echo true > other", False),
        ("link answer other", "echo true > other", False),
    ],
)
def test_answer_in_a_file_counts_only_while_no_other_name_can_write_it(before: str, after: str, holds: bool):
    script = f'{before}\n{CALL} --jq {FIELD} > answer\n{after}\n[ "$(cat answer)" = true ]\n{MERGE}'
    assert clean({"run": script}, files={}) is holds
