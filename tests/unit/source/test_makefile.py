import pytest

from quality.generic.source.make.reader import (
    TARGET,
    Makefile,
    comment_schema,
    unsorted_targets,
)


@pytest.mark.parametrize("line", ["all:", "build: deps", "clean::"])
def test_a_rule_is_a_target(line):
    assert TARGET.match(line)
    assert Makefile(line).targets == [(line.split(":")[0], 1)]


def test_a_variable_of_a_target_defines_no_target():
    assert Makefile("b: MODE = fast\nb: private X := 1\nb:\na:\n").targets == [("b", 3), ("a", 4)]


@pytest.mark.parametrize(
    "line",
    [
        "SHELL := /bin/bash",
        "ENV_SH := $(CURDIR)/scripts/env/load.sh",
        "override ENV_SH := $(CURDIR)/scripts/env/load.sh",
        "X ::= y",
        "X :::= y",
        "X ?= y",
        "X = y",
        ".PHONY: all",
        "$(error Missing env file: $(ENV_SH))",
        "# note: a comment",
        "vpath %.c src:lib",
    ],
)
def test_an_assignment_is_no_target(line):
    assert TARGET.match(line) is None
    assert Makefile(line).targets == []


def test_the_reader_joins_continued_lines_and_skips_definitions():
    makefile = Makefile("X = a \\\n fake: b\n# c \\\nfake: d\ndefine BODY\nfake: e\nendef\n.PHONY: one \\\n  two # three\none two: need \\\n  other ; run\n\tstep\n")
    assert makefile.targets == []
    assert makefile.phony == [("one", 8), ("two", 9)]
    (rule,) = makefile.rules
    assert (rule.line, rule.names, rule.needs) == (10, [("one", 10), ("two", 10)], ["need", "other"])
    assert [line.strip() for line in rule.recipe] == ["run", "step"]


def test_the_reader_follows_a_recipe_prefix():
    assert Makefile(".RECIPEPREFIX = >\na:\n>echo b: c\n").targets == [("a", 2)]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (".DEFAULT_GOAL := b\na:\nb:\nc:\n", []),
        (".DEFAULT_GOAL := b\na:\nc:\nb:\nd:\n", [4]),
        (".DEFAULT_GOAL := b\nb:\na:\n", [3]),
        ("help:\na:\nb:\n", []),
        ("help:\nb:\na:\n", [3]),
        ("a:\r\nc:\r\nb:\r\n", [3]),
        ("", []),
    ],
    ids=["sorted", "one-behind", "first-with-default-goal", "first-is-the-default", "after-the-default", "crlf", "empty"],
)
def test_unsorted_targets(text, expected):
    assert unsorted_targets(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (".PHONY: a\n# Does a.\n# Usage: make a\n# Param who: name\n# Note: slow\n# Example: make a\na:\n", []),
        ("a:\n", []),
        ("# Usage: make a\n# Does a.\na:\n", [1]),
        ("# Does a.\n# And more.\na:\n", [2]),
        ("# Does a.\n# nocheck: some-rule\n# Usage: make a\na:\n", []),
        ("# Does a.\n# Param: who\na:\n", [2]),
        ("# Does a.\n# Param: who - a name\n# Param: size (required) - a number\na:\n", []),
        ("# About the file.\n\n# Does a.\na:\n", []),
        (".PHONY: a b\n\n# Does a.\na:\nb:\n", []),
        (".PHONY: a\n\n# Does a.\na:\n", [4]),
        ("a:\n.PHONY: a\n", [1]),
        ("# Does a.\n.PHONY: a\na:\n", []),
        (".PHONY: \\\n\ta \\\n\tb\n\na:\nb:\n", []),
        (".PHONY: \\\n\ta\n\na:\n", [4]),
        (".PHONY: a\na: MODE = fast \\\n  safe\na:\n", []),
        (".PHONY: a\nMODE = fast\na:\n", [3]),
    ],
    ids=["whole", "none", "no-description", "second-line", "waiver", "nameless-param", "dashed-param", "blank-line", "list", "apart", "behind", "between", "continued-list", "continued-apart", "own-variable-between", "other-variable-between"],
)
def test_comment_schema(text, expected):
    assert comment_schema(text) == expected
