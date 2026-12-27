import itertools
import random

import pytest

from quality.bots.automerge.conditions import (
    NESTING_LIMIT,
    Facts,
    may_hold,
    pair,
    quoted,
    reference,
)

LABEL = "github.event.label.name"
ATOMS = ("github.a", "github.b", "github.c")
SIGNS = {"&&": lambda one, other: one and other, "||": lambda one, other: one or other}


def known(**values: str) -> Facts:
    return Facts({f"github.{name}": quoted(value) for name, value in values.items()}, frozenset())


@pytest.mark.parametrize(
    ("condition", "holds"),
    [
        ("", True),
        ("github.a == 'x'", True),
        ("GitHub.A == 'X'", True),
        ("github['a'] == 'x'", True),
        ("github.a != 'x'", False),
        ("!(github.a == 'x')", False),
        ("!!(github.a == 'x')", True),
        ("github.a == 'x' && github.b == 'y'", False),
        ("github.a == 'x' || github.b == 'y'", True),
        ("github.b == 'y' && github.b == 'y' || github.a == 'x'", True),
        ("github.b == 'y' && (github.b == 'y' || github.a == 'x')", False),
        ("${{ github.b == 'y' }}", False),
        ("  github.b == 'y'\n", False),
        ("github.empty", False),
        ("github.empty == null", True),
        ("null || github.b == 'y'", False),
        ("true && 'text' && github.a", True),
        ("false || ''", False),
        ("always() && github.b == 'y'", False),
        ("!always()", False),
        ("success() && !cancelled()", True),
        ("github.unknown", True),
        ("!github.unknown", True),
        ("github.unknown == github.unknown", True),
        ("github.unknown != github.unknown", False),
        ("contains(github.a, 'nothing')", True),
        ("fromJSON(github.a).name == 'it''s'", True),
        ("github.list.*.name == 'x'", True),
        ("github[format('{0}', 'a')] == 'y'", True),
        ("1 < 2 && github.b == 'y'", False),
    ],
)
def test_condition_holds_only_when_the_facts_leave_it_open(condition: str, holds: bool):
    assert may_hold(condition, known(a="x", b="z", empty="")) is holds


@pytest.mark.parametrize(
    "condition",
    [
        "${{ github.b == 'y' }} && ${{ github.b == 'y' }}",
        "${{ github.b == 'y' }} text",
        "${{ github.b == 'y' }}\n",
        " ${{ github.b == 'y' }}",
        "github.b == 'y",
        "github.b == \"y\"",
        "github.b == 'y' &&",
        "(github.b == 'y'",
        "github.b == 'y')",
        "github.b = 'y'",
        "false false",
        "(" * (NESTING_LIMIT + 1) + "false" + ")" * (NESTING_LIMIT + 1),
    ],
)
def test_text_that_is_no_readable_expression_counts_as_open(condition: str):
    assert may_hold(condition, known(b="z"))


def test_pair_that_differs_closes_only_its_own_comparison():
    facts = Facts({}, frozenset({pair(LABEL, quoted("operator-approved"))}))
    assert not may_hold(f"{LABEL} == 'Operator-Approved'", facts)
    assert not may_hold(f"'operator-approved' == {LABEL}", facts)
    assert may_hold(f"{LABEL} == 'other'", facts)
    assert may_hold(f"{LABEL} != 'operator-approved'", facts)


def test_base_branch_has_two_spellings():
    facts = Facts({}, frozenset({pair("github.event.pull_request.base.ref", "github.event.repository.default_branch")}))
    assert not may_hold("github.base_ref == github.event.repository.default_branch", facts)
    assert not may_hold("github.base_ref == github.event.pull_request.base.repo.default_branch", facts)


def random_condition(source: random.Random, depth: int) -> tuple:
    """
    Args:
        source: Source of random numbers.
        depth: How deep the expression may still nest.

    Returns:
        (text, function from the values of ATOMS to its truth).
    """
    if not depth or source.random() < 0.2:
        place, value, equal = source.randrange(len(ATOMS)), source.choice("xy"), source.random() < 0.5
        return f"{ATOMS[place]} {'==' if equal else '!='} '{value}'", lambda values: (values[place] == value) == equal
    left, first = random_condition(source, depth - 1)
    if source.random() < 0.2:
        return f"!({left})", lambda values: not first(values)
    right, second = random_condition(source, depth - 1)
    sign = source.choice(list(SIGNS))
    return f"({left}) {sign} ({right})", lambda values: bool(SIGNS[sign](first(values), second(values)))


def test_random_conditions_agree_with_every_value_of_their_atoms():
    source = random.Random(14)
    for _ in range(400):
        text, truth = random_condition(source, 4)
        possible = False
        for values in itertools.product("xy", repeat=len(ATOMS)):
            facts = Facts({name: quoted(value) for name, value in zip(ATOMS, values, strict=True)}, frozenset())
            assert may_hold(text, facts) is truth(values), (text, values)
            possible = possible or truth(values)
        assert may_hold(text, Facts({}, frozenset())) >= possible, text


@pytest.mark.parametrize(
    ("text", "path"),
    [
        ("${{ github.event.pull_request.head.sha }}", "github.event.pull_request.head.sha"),
        (" ${{github.event['pull_request'].Head.SHA}} ", "github.event.pull_request.head.sha"),
        ("${{ github.base_ref }}", "github.event.pull_request.base.ref"),
        ("${{ github.sha || github.ref }}", None),
        ("${{ 'github.sha' }}", None),
        ("x${{ github.sha }}", None),
        ("${{ github.sha }}${{ github.sha }}", None),
        ("${{ github. }}", None),
        ("github.sha", None),
    ],
)
def test_reference_is_one_expression_that_names_one_path(text: str, path: str | None):
    assert reference(text) == path
