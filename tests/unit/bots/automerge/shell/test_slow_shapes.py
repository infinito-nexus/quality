import json
import random
import re
import sys
from functools import partial, reduce

import pytest

from quality.bots.automerge.calls import INVERTED
from quality.bots.automerge.files import composed
from quality.bots.automerge.jobs import steps as steps_module
from quality.bots.automerge.jobs.order import Behind, Outcome, written_by
from quality.bots.automerge.offline import workflows_of
from quality.bots.automerge.shell.commands.builtins import IN_VARIABLE
from quality.bots.automerge.shell.commands.programs import (
    LINKS,
    RUNS_TEXT,
    STRICT,
)
from quality.bots.automerge.shell.outputs import TEE_APPENDS
from quality.bots.automerge.shell.scope import Scope
from quality.bots.automerge.shell.signature.question import (
    commit_of_query,
)
from quality.bots.automerge.shell.signature.results import ZERO
from quality.bots.automerge.shell.signature.streams.files import (
    filed,
    keep,
    linked,
    scattered,
)
from quality.bots.automerge.shell.signature.streams.log import GREP_QUIET
from quality.bots.automerge.shell.texts import ENV_FILE, OUTPUT_FILE, UNSURE
from quality.embedded.workflow import mapping_value, sequence_items
from tests.unit.bots.automerge.shell.test_signature_linear import (
    CHECK,
    MERGE,
    numbered,
    side_of,
)
from tests.unit.bots.automerge.support import LABEL as CONDITION
from tests.unit.bots.automerge.support import WORKFLOW, Side
from tests.unit.bots.automerge.test_signature import ASK, VERIFIED, clean
from tests.unit.bots.automerge.test_signature import MERGE as PLAIN_MERGE
from tests.unit.bots.support import catalogue
from tests.unit.timing import SLOWDOWN_LIMIT, slowdowns

STEPS = 60
DEFINITIONS = 12
LEVELS = 6
WORDS = 100
INNER = 100
COMMIT = "d" * 40
CONDITIONS = ["", "always()", "inputs.a == 'x'", "steps.s1.outcome == 'success'", "steps.s4.outputs.a == 'x'", "env.A == 'x'"]
TRAPPED = {"shell": "bash", "run": f"trap 'exit 0' EXIT\n{CHECK['run']}"}
OUTPUT = 'echo "a=x" >> "$GITHUB_OUTPUT"'
VARIABLE = 'echo "A%d=x" >> "$GITHUB_ENV"'


def calls(side: Side, signed: bool) -> int:
    """
    Args:
        side: The files of a repository.
        signed: As in merging_steps().

    Returns:
        How many functions run to judge them, which is the same on every
        machine.
    """
    rules, found = catalogue().auto_merge, []
    sys.setprofile(lambda _frame, event, _given: found.append(event))
    try:
        workflows_of(rules, side, signed)
    finally:
        sys.setprofile(None)
    return found.count("call")


def path_of(level: int) -> str:
    return f".github/actions/a{level}/action.yml"


def nested(levels: int, own: list, uses: int) -> Side:
    """
    Args:
        levels: How many local actions there are.
        own: The steps each of them has besides.
        uses: How often each uses the next one.

    Returns:
        The files of a repository whose job uses the first of them.
    """

    def using(level: int) -> dict:
        return {"uses": f"./{path_of(level).rpartition('/')[0]}"}

    actions = {level: [*own, *([using(level + 1)] * uses if level + 1 < levels else [])] for level in range(levels)}
    files = {path_of(level): json.dumps({"runs": {"using": "composite", "steps": steps}}) for level, steps in actions.items()}
    return Side({**side_of([using(0)]).files, **files})


def defined_again(size: int) -> Side:
    lines = [f'if [ "$A" = {place} ]; then go() {{ echo {place}; go; }}; fi' for place in range(size)]
    return side_of([{"run": "\n".join([*lines, "go"])}])


SHAPES = {
    "steps of one condition that set a variable": (STEPS, lambda size: side_of(numbered({"if": "inputs.a == 'x'", "run": VARIABLE}, size))),
    "steps of many conditions that set a variable": (STEPS, lambda size: side_of(numbered({"if": "inputs.a%d == 'x'", "run": VARIABLE}, size))),
    "steps of conditions that come twice": (STEPS, lambda size: side_of(numbered({"if": "inputs.a%d == 'x'", "run": VARIABLE}, size) * 2)),
    "steps that always write an output": (STEPS, lambda size: side_of(numbered({"id": "s%d", "if": "always()", "run": OUTPUT}, size))),
    "variables in front of programs nobody follows": (STEPS, lambda size: side_of([*numbered({"run": VARIABLE}, size), *numbered({"uses": "some/action@v%d"}, size)])),
    "a function defined again that calls itself": (DEFINITIONS, defined_again),
    "actions in one another with a trap": (LEVELS, lambda size: nested(size, [TRAPPED], 1)),
}


@pytest.mark.parametrize(("size", "build"), SHAPES.values(), ids=SHAPES)
def test_twice_the_size_is_about_twice_the_work(size: int, build):
    assert calls(build(2 * size), True) <= 2.1 * calls(build(size), True)


def test_long_query_is_read_once():
    def build(size: int) -> list:
        words = "isValid " * size
        return [f'query={{ repository(name: "r") {{ object(oid: "{COMMIT}") {{ ... on Commit {{ signature {{ {words}x: y }} }} }} }} }}']

    assert slowdowns(commit_of_query, WORDS, build)[-1] < SLOWDOWN_LIMIT
    assert commit_of_query([build(2)[0].replace("x: y ", "")]) == COMMIT


def test_job_is_not_followed_for_a_commit_when_no_rule_or_no_step_asks_for_it():
    lines = side_of([{"run": "\n".join(['x="$(date)"', 'if [ "$x" = 1 ]; then y=2; fi'] * STEPS)}])
    closed = Side({**lines.files, WORKFLOW: lines.files[WORKFLOW].replace(CONDITION, f"{CONDITION} && false")})
    assert calls(lines, True) > 1.6 * calls(lines, False)
    assert calls(closed, True) == calls(closed, False)


def test_actions_that_use_the_next_one_twice_are_followed_only_so_far(monkeypatch):
    monkeypatch.setattr(steps_module, "INNER_LIMIT", INNER)
    echo = {"shell": "bash", "run": "echo a"}
    assert calls(nested(14, [echo], 2), True) < SLOWDOWN_LIMIT * calls(nested(7, [echo], 2), True)


@pytest.mark.parametrize("merges", [True, False])
def test_action_past_the_limit_counts_as_one_that_may_merge_when_it_names_a_merge(merges: bool, monkeypatch):
    files = nested(3, [{"shell": "bash", "run": MERGE["run"] if merges else "echo a"}], 1).files
    actions = {path: text for path, text in files.items() if path.startswith(".github/actions/")}
    used = {"uses": "./.github/actions/a0"}
    assert clean(CHECK, used, files=actions)
    monkeypatch.setattr(steps_module, "INNER_LIMIT", 2)
    assert clean(CHECK, used, files=actions) is not merges


@pytest.mark.parametrize(
    ("last", "files", "holds"),
    [
        ({"shell": "bash", "run": "echo a"}, {}, True),
        ({"shell": "bash", "run": "act=merge\ngh pr \"$act\" 1"}, {}, False),
        ({"uses": "pascalgn/automerge-action@v0"}, {}, False),
        ({"uses": "./node"}, {"node/action.yml": "runs: {using: node24, main: index.js}\n", "node/index.js": "github.rest.pulls.merge({owner, repo})\n"}, False),
        ({"uses": "./node"}, {"node/action.yml": "runs: {using: node24, main: index.js}\n", "node/index.js": "github.rest.pulls.get({owner, repo})\n"}, True),
    ],
)
def test_action_past_the_limit_shows_every_kind_of_merge_behind_it(last: dict, files: dict, holds: bool, monkeypatch):
    monkeypatch.setattr(steps_module, "INNER_LIMIT", 2)
    tree = nested(3, [{"shell": "bash", "run": "echo a"}], 1).files
    actions = {path: text for path, text in tree.items() if path.startswith(".github/actions/")}
    actions[path_of(2)] = json.dumps({"runs": {"using": "composite", "steps": [last]}})
    assert clean(CHECK, {"uses": "./.github/actions/a0"}, files={**actions, **files}) is holds


@pytest.mark.parametrize(("script", "holds"), [("echo a", True), ("gh pr merge 1", False)])
def test_action_past_the_limit_may_run_the_script_it_is_given(script: str, holds: bool, monkeypatch):
    monkeypatch.setattr(steps_module, "INNER_LIMIT", 2)
    runs = {"using": "composite", "steps": [{"shell": "bash", "run": "${{ inputs.script }}"}]}
    files = {path_of(0): json.dumps({"inputs": {"script": {}}, "runs": runs})}
    used = {"uses": "./.github/actions/a0"}
    assert clean(CHECK, used, used, {**used, "with": {"script": script}}, files=files) is holds


@pytest.mark.parametrize("seed", range(40))
def test_step_finds_what_every_step_before_it_wrote(seed: int):
    chosen = random.Random(seed)
    nodes = [
        {"id": f"s{place}", "if": chosen.choice(CONDITIONS), "continue-on-error": chosen.choice(["", "", "true"]), "run": "x"} for place in range(12)
    ]
    steps = sequence_items(mapping_value(composed(json.dumps({"steps": nodes}).encode()), "steps"))
    outcomes = [
        Outcome([], True, chosen.choice([{}, {ENV_FILE: {"A": [f"a{place}"]}}, {OUTPUT_FILE: {"a": [f"b{place}"]}}]), due=chosen.random() < 0.3)
        for place in range(12)
    ]
    first = Scope(re.compile("operator"), unsigned=chosen.choice(["", "commit"]))
    behind = Behind(steps, first)
    for place in range(12):
        assert behind.scope(outcomes[:place], place) == reduce(lambda held, given: held.after(*given), written_by(steps, outcomes[:place], place), first)


@pytest.mark.parametrize("bodies", [1, 2])
def test_what_a_call_of_itself_leaves_in_a_variable_counts_behind_it(bodies: int):
    body = f"""go() {{
  verified={ASK}
  if [ "$1" = 0 ]; then verified=true; return 0; fi
  go "$(($1 - 1))"
  [ "$verified" = true ] || exit 1
  if [ "$1" = 1 ]; then {PLAIN_MERGE}; fi
}}"""
    script = body if bodies == 1 else f'if [ "$A" = 1 ]; then\n{body}\nelse\n{body}\nfi'
    assert not clean({"run": f"{script}\ngo 2"}, files={})


def test_function_of_several_bodies_that_calls_itself_is_followed_through_each_of_them():
    def script(first: str, second: str) -> dict:
        return {"run": f'if [ "$A" = 1 ]; then go() {{ {first}; }}; else go() {{ {second}; }}; fi\ngo'}

    assert clean(script(f"{VERIFIED} && {PLAIN_MERGE}", f"{VERIFIED} || go"), files={})
    assert not clean(script(f"{VERIFIED} && {PLAIN_MERGE}", f"{VERIFIED} || true; {PLAIN_MERGE}; go"), files={})
    assert not clean(script("[ -n \"$done\" ] && " + PLAIN_MERGE, "done=1; go"), files={})


@pytest.mark.parametrize(
    ("read", "build"),
    [
        (LINKS.fullmatch, lambda size: f"-{'l' * size}1"),
        (partial(IN_VARIABLE.sub, ""), lambda size: f"-{'${' * size}"),
        (STRICT.fullmatch, lambda size: f"-{'e' * size}!"),
        (RUNS_TEXT.fullmatch, lambda size: f"-{'c' * size}1"),
        (ZERO.fullmatch, lambda size: f"{' ' * size}}}"),
        (INVERTED.fullmatch, lambda size: f"-{'v' * size}!"),
        (GREP_QUIET.fullmatch, lambda size: f"-{'q' * size}!"),
        (TEE_APPENDS.fullmatch, lambda size: f"-{'a' * size}!"),
    ],
    ids=["copy", "set", "strict", "text", "zero", "inverted", "quiet", "tee"],
)
def test_a_long_option_is_read_in_linear_time(read, build):
    found = slowdowns(read, 1000, build)
    assert found[-1] < SLOWDOWN_LIMIT, found


def test_a_program_behind_a_link_doubts_the_written_files_in_linear_time():
    def build(size: int) -> Scope:
        scope = Scope(re.compile("operator"), unsigned="commit")
        for place in range(size):
            keep(scope, f"f{place}", ("a",))
        linked(scope)
        return scope

    found = slowdowns(scattered, 1000, build)
    assert found[-1] < SLOWDOWN_LIMIT, found


@pytest.mark.parametrize("link", [False, True])
def test_a_program_nobody_knows_may_have_written_every_file(link: bool):
    scope = Scope(re.compile("operator"), unsigned="commit")
    for name in ("one", "two"):
        keep(scope, name, ("a",))
    before = dict(scope.writes)
    if link:
        linked(scope)
    scattered(scope)
    assert [filed(scope, name) for name in ("one", "two", "three")] == [(UNSURE,), (UNSURE,), ()]
    assert all(scope.writes[place] > count for place, count in before.items())
