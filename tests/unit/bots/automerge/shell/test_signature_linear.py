import sys

import pytest

from quality.bots.automerge.jobs.workflows import Job
from quality.bots.automerge.offline import workflows_of
from quality.bots.automerge.shell import run
from tests.unit.bots.automerge.support import (
    APPROVED,
    HEAD,
    LABELED,
    OWNERS,
    WORKFLOW,
    Side,
    job_of,
    workflow,
)
from tests.unit.bots.support import catalogue
from tests.unit.timing import GROWTH, SLOWDOWN_LIMIT, slowdowns

STEPS, LINES = 100, 140
COMMANDS = 1000
CHECK = {"id": "check", "run": '[ "$(gh api "repos/$GITHUB_REPOSITORY/commits/$SHA" --jq .commit.verification.verified)" = true ]'}
MERGE = {"run": 'gh pr merge --merge --match-head-commit "$SHA" 5'}
USUAL = (
    'x="$(date)"',
    'echo "$x" | grep -q a || echo no',
    'if [ "$x" = 1 ]; then y=2; fi',
    'gh api "repos/$GITHUB_REPOSITORY/commits/$SHA" > answer.json',
    'verified="$(jq -r .commit.verification.verified answer.json || echo unknown)"',
    "sleep 1",
    'echo "a=$x" >> "$GITHUB_OUTPUT"',
)


def numbered(step: dict, count: int) -> list:
    """
    Args:
        step: A step in which `%d` stands for a number.
        count: How many of them.

    Returns:
        The steps, each with its own number.
    """
    return [{key: text.replace("%d", str(place)) for key, text in step.items()} for place in range(count)]


def side_of(steps: list) -> Side:
    job = {**job_of(APPROVED, CHECK, *steps, MERGE), "env": {"SHA": HEAD}}
    return Side({"CODEOWNERS": OWNERS, WORKFLOW: workflow(LABELED, job)})


def calls(steps: list) -> int:
    """
    Args:
        steps: The steps between the check and the merge of a job.

    Returns:
        How many functions run to judge it, which is the same on every
        machine.
    """
    rules, side, found = catalogue().auto_merge, side_of(steps), []
    sys.setprofile(lambda _frame, event, _given: found.append(event))
    try:
        workflows_of(rules, side, True)
    finally:
        sys.setprofile(None)
    return found.count("call")


def without_rule(_job, _outcomes, _starts, places: list) -> dict:
    return dict.fromkeys(places, ())


SHAPES = {
    "plain steps": lambda size: numbered({"run": "echo %d"}, size),
    "steps with an id": lambda size: numbered({"id": "step%d", "run": "echo %d"}, size),
    "steps that ask for an outcome": lambda size: numbered({"id": "step%d", "if": "steps.check.outcome == 'success'", "run": "echo %d"}, size),
    "steps that merge": lambda size: numbered(MERGE, size),
    "steps that merge behind a trap": lambda size: [{"run": f"trap 'exit 0' EXIT\n{CHECK['run']}"}, *numbered(MERGE, size)],
    "steps of others": lambda size: numbered({"uses": "some/action@v%d"}, size),
}


def script(size: int) -> list:
    return [{"run": "\n".join(USUAL[line % len(USUAL)] for line in range(size))}]


@pytest.mark.parametrize(("build", "size"), [*((build, STEPS) for build in SHAPES.values()), (script, LINES)], ids=[*SHAPES, "a script"])
def test_twice_the_steps_or_lines_are_at_most_twice_the_work_of_the_rule(build, size: int, monkeypatch):
    whole = [calls(build(length)) for length in (size, 2 * size)]
    monkeypatch.setattr(Job, "signatures", without_rule)
    small, large = (count - calls(build(length)) for count, length in zip(whole, (size, 2 * size), strict=True))
    assert 0 < small
    assert large <= 2 * small


@pytest.mark.parametrize(
    "build",
    [
        lambda size: {"run": "date" + " | tee log" * size},
        lambda size: {"run": "\n".join(f"v{place}=$(gh api x)" for place in range(size))},
        lambda size: {"if": " || ".join(["steps.check.outputs.a == 'x'"] * size), "run": "echo"},
        lambda size: {"run": "\n".join(f"trap 'v{place}=1' ERR" for place in range(size))},
        lambda size: {"run": f"env {'A=1 ' * size}ci/check.sh"},
        lambda size: {"run": "\n".join(f"echo a > f{place}.json" for place in range(size))},
        lambda size: {"run": "\n".join(f"date > f{place}.json; check f{place}.json" for place in range(size))},
        lambda size: {"run": "\n".join(f'echo a > "$A{place}"' for place in range(size))},
        lambda size: {"env": {f"A{place}": "x" for place in range(size)}, "if": " || ".join(f"env.A{place} == 'x{place}'" for place in range(size)), "run": "echo"},
    ],
)
def test_work_for_one_long_step_grows_with_its_length(build):
    alone = calls([{"run": "echo"}])
    small, large = (calls([build(size)]) - alone for size in (40, 40 * GROWTH))
    assert large < SLOWDOWN_LIMIT * GROWTH * small


@pytest.mark.parametrize("body", ["f%d | f%d", "v=$(f%d); w=$(f%d)", "f%d || f%d"])
def test_functions_that_call_the_one_before_twice_are_followed_only_so_far(body: str, monkeypatch):
    monkeypatch.setattr(run, "COMMAND_LIMIT", COMMANDS)

    def build(size: int) -> dict:
        return {"run": "\n".join(["f0() { echo a; }", *(f"f{place}() {{ {body.replace('%d', str(place - 1))}; }}" for place in range(1, size + 1)), f"f{size} | cat"])}

    assert calls([build(15)]) < SLOWDOWN_LIMIT * calls([build(9)])


def test_functions_that_all_call_each_other_are_followed_only_so_far(monkeypatch):
    monkeypatch.setattr(run, "COMMAND_LIMIT", COMMANDS)

    def build(size: int) -> dict:
        others = " || ".join(f"f{place}" for place in range(size))
        return {"run": "\n".join([*(f"f{place}() {{ v{place}=1; {others}; }}" for place in range(size)), "f0"])}

    assert calls([build(20)]) < SLOWDOWN_LIMIT * calls([build(6)])


@pytest.mark.parametrize("line", ["echo $(( %s ))", "let %s", "[[ %s -gt 1 ]]"])
def test_long_word_is_read_once(line: str):
    assert slowdowns(lambda text: workflows_of(catalogue().auto_merge, side_of([{"run": text}]), True), 5000, lambda size: line % ("a" * size))[-1] < SLOWDOWN_LIMIT


@pytest.mark.parametrize("part", ["\n", "[ "])
def test_part_that_stands_again_and_again_is_read_once(part: str):
    def build(size: int) -> list:
        return [{"run": f": {part * (size // len(part))}\n{MERGE['run']}"}]

    assert slowdowns(lambda steps: workflows_of(catalogue().auto_merge, side_of(steps), True), 3000, build)[-1] < SLOWDOWN_LIMIT
