import tomllib

import pytest
import yaml

from quality import QualityError
from quality.export.render import operator_steps, render
from tests.unit.export.support import (
    ARGS_RETURNS,
    DATA,
    SETTINGS,
    with_limits,
)

SENTINELS = {"clean.complexity": 71, "clean.function-length": 72, "clean.parameters": 73}


def loaded(name: str, text: str):
    if name == "ruff":
        return tomllib.loads(text)
    if name == "lizard":
        return dict(line.split("=", 1) for line in text.splitlines())
    return yaml.safe_load(text)


def scalars(value) -> list:
    if isinstance(value, dict):
        return [leaf for item in value.values() for leaf in scalars(item)]
    if isinstance(value, list):
        return [leaf for item in value for leaf in scalars(item)]
    return [value]


def numbers(value) -> list:
    leaves = [leaf for leaf in scalars(value) if not isinstance(leaf, bool)]
    return [leaf for leaf in leaves if isinstance(leaf, int)] + [
        int(leaf) for leaf in leaves if isinstance(leaf, str) and leaf.isdigit()
    ]


def at(document: dict, dotted: str):
    for part in dotted.split("."):
        document = document[part]
    return document


@pytest.mark.parametrize("name", ["ruff", "prospector", "lizard"])
def test_each_limit_lands_at_the_key_the_rules_name(name):
    limits = SETTINGS["exports"][name]["limits"]
    document = loaded(name, render(name, SETTINGS, with_limits(SENTINELS), None))
    assert limits
    for key, rule_id in limits.items():
        assert int(at(document, key)) == SENTINELS[rule_id]


@pytest.mark.parametrize("name", ["prospector", "bandit"])
def test_tests_are_exempt_where_the_rules_name_the_key(name):
    document = yaml.safe_load(render(name, SETTINGS, DATA, None))
    assert document[SETTINGS["exports"][name]["tests_key"]] == SETTINGS["test_dirs"]


def test_ruff_selects_the_codes_the_rules_name():
    document = tomllib.loads(render("ruff", SETTINGS, DATA, None))
    assert document["lint"]["extend-select"] == SETTINGS["exports"]["ruff"]["select"]


def test_export_does_not_depend_on_the_order_of_the_limit_keys():
    lizard = SETTINGS["exports"]["lizard"]
    reordered = {**lizard, "limits": dict(reversed(list(lizard["limits"].items())))}
    settings = {**SETTINGS, "exports": {**SETTINGS["exports"], "lizard": reordered}}
    assert render("lizard", settings, DATA, None) == render("lizard", SETTINGS, DATA, None)


@pytest.mark.parametrize("name", ["ruff", "prospector", "bandit", "lizard"])
def test_every_number_traces_to_a_catalogue_limit(name):
    data = with_limits(SENTINELS)
    found = numbers(loaded(name, render(name, SETTINGS, data, ARGS_RETURNS)))
    assert set(found) <= set(SENTINELS.values())


@pytest.mark.parametrize("name", ["ruff", "prospector", "lizard"])
def test_export_follows_the_complexity_limit(name):
    before = numbers(loaded(name, render(name, SETTINGS, with_limits({"clean.complexity": 71}), None)))
    after = numbers(loaded(name, render(name, SETTINGS, with_limits({"clean.complexity": 81}), None)))
    assert 71 in before
    assert 81 in after
    assert 71 not in after


def test_codacy_steps_follow_the_limits():
    steps = operator_steps("codacy", SETTINGS, with_limits(SENTINELS))
    assert [step for step in steps if step.endswith(" 71")]
    assert [step for step in steps if step.endswith(" 72")]
    assert [step for step in steps if step.endswith(" 73")]


def test_codacy_switches_off_every_covered_engine():
    engines = yaml.safe_load(render("codacy", SETTINGS, DATA, None))["engines"]
    covered = SETTINGS["exports"]["codacy"]["covered_engines"]
    assert covered
    for engine, tool in covered.items():
        assert engines[engine] == {"enabled": False}
        assert tool in DATA.tools
    codacy = SETTINGS["exports"]["codacy"]
    expected = [codacy["test_pattern"].format(folder=folder) for folder in SETTINGS["test_dirs"]]
    for engine in codacy["test_engines"]:
        assert engines[engine] == {"exclude_paths": expected}


def test_codacy_refuses_an_engine_of_a_tool_quality_lacks():
    settings = {**SETTINGS, "exports": {**SETTINGS["exports"]}}
    codacy = dict(settings["exports"]["codacy"])
    codacy["covered_engines"] = {"pmd": "pmd"}
    settings["exports"]["codacy"] = codacy
    with pytest.raises(QualityError, match="pmd"):
        render("codacy", settings, DATA, None)


def test_other_exports_print_no_operator_steps():
    assert operator_steps("ruff", SETTINGS, DATA) == []


def test_declared_style_ignores_exactly_the_codes_its_rules_list():
    ignored = SETTINGS["docstring_styles"][ARGS_RETURNS]["ignore"]
    document = tomllib.loads(render("ruff", SETTINGS, DATA, ARGS_RETURNS))
    assert sorted(document["lint"]["ignore"]) == sorted(ignored)
    assert "D" in document["lint"]["extend-select"]
    prospector = yaml.safe_load(render("prospector", SETTINGS, DATA, ARGS_RETURNS))
    assert sorted(prospector["pydocstyle"]["disable"]) == sorted(ignored)


def test_without_style_no_docstring_code_is_selected_or_ignored():
    document = tomllib.loads(render("ruff", SETTINGS, DATA, None))
    assert "ignore" not in document["lint"]
    assert "D" not in document["lint"]["extend-select"]


def test_unknown_style_is_refused():
    with pytest.raises(QualityError, match=ARGS_RETURNS):
        render("ruff", SETTINGS, DATA, "numpy")


def test_unknown_export_names_the_choices():
    with pytest.raises(QualityError, match=f"choose from {', '.join(sorted(SETTINGS['exports']))}$"):
        render("eslint", SETTINGS, DATA, None)
