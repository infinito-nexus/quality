import pytest

from quality.adapters import Collector
from quality.baseside import comparing
from quality.gate import Hit
from quality.modes import ALL_TIERS, Session
from quality.ruledata import BUILTIN, UNUSED_NOCHECK
from tests.unit.deep.support import DATA

WHOLE = {tool: [binding.rule for binding in bindings] for tool, bindings in DATA.bindings().items()}


def soft_rule_of(tool: str):
    """
    Args:
        tool: A tool of the catalogue.

    Returns:
        A rule the gate compares that only this tool enforces.
    """
    others = {rule.id for other, rules in WHOLE.items() if other != tool for rule in rules}
    return next(rule for rule in WHOLE[tool] if not rule.hard and rule.id not in others)


RUFF_RULE = soft_rule_of("ruff")
BUILTIN_RULE = soft_rule_of(BUILTIN)


@pytest.fixture
def session(tmp_path):
    return Session(DATA, None, Collector(DATA, None), tmp_path, ALL_TIERS, None, [], [], False)


def soft_hit(rule) -> Hit:
    return Hit(rule, "a.py", 1, "m", "x", None, "", None, False, frozenset(), ())


def bound_rules(session) -> dict:
    return {tool: [binding.rule.id for binding in bindings] for tool, bindings in session.collector.data.bindings().items()}


def test_a_parent_runs_the_whole_tool_of_a_compared_rule_and_no_other(session):
    compared = comparing(session, [soft_hit(RUFF_RULE), soft_hit(RUFF_RULE)])
    assert bound_rules(compared) == {"ruff": [rule.id for rule in WHOLE["ruff"]]}


def test_a_parent_runs_only_the_compared_builtin_rules(session):
    assert set(bound_rules(session)[BUILTIN]) == {rule.id for rule in WHOLE[BUILTIN]}
    compared = bound_rules(comparing(session, [soft_hit(BUILTIN_RULE)]))
    assert {tool: set(rules) for tool, rules in compared.items()} == {BUILTIN: {BUILTIN_RULE.id}}


def test_a_parent_runs_every_rule_to_judge_an_unused_nocheck(session):
    unused = soft_hit(DATA.runner_rule(UNUSED_NOCHECK))
    assert comparing(session, [soft_hit(BUILTIN_RULE), unused]) is session


def test_the_runner_judges_only_the_compared_rules_there(session):
    compared = comparing(session, [soft_hit(BUILTIN_RULE)])
    assert [rule.id for rule in DATA.rules if compared.data.runs(rule)] == [BUILTIN_RULE.id]
