import pytest

from quality.generic.source.make.calls import Calls, makefile_gaps, workflow_gaps
from quality.generic.source.make.tree import Tree, orphaned, undeclared
from tests.unit.source import support

ROOT = "all: web/x\nbuild deploy deploy-all:\n"


def tree_of(files: dict) -> Tree:
    return Tree(support.Tree(files, set()))


def phony_rows(files: dict) -> tuple:
    tree = tree_of(files)
    known = tree.known[tree.group("Makefile")]
    return undeclared(tree.files["Makefile"], known), orphaned(tree.files["Makefile"], known)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (".PHONY: a\na:\n\techo\n", []),
        ("a:\n\techo\n", [1]),
        ("a: b\nb:\n\techo\na: c\n", [1, 2]),
        ("prog: main.o\n\tcc -o $@ main.o\n", []),
        ("prog: main.c\n\tcc main.c\n", []),
        ("prog: main.o\n", []),
        ("prog: deps\n\tcc -o prog main.c\n", []),
        ("build/prog: main.c\n\tcc\n", []),
        (".PHONY: $(ALL)\nALL = a b\na b:\n\techo\n", []),
        (".PHONY: $(shell list)\na:\n\techo\n", []),
        ("a: CFLAGS = -g\n", []),
    ],
    ids=["declared", "bare", "several", "automatic", "path-needs", "implicit", "named", "path", "variable", "computed", "target-variable"],
)
def test_undeclared_targets(text, expected):
    assert phony_rows({"Makefile": text})[0] == expected


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        ({"Makefile": ".PHONY: a \\\n  gone\na:\n"}, [2]),
        ({"Makefile": ".PHONY: FORCE a\na: FORCE\n"}, []),
        ({"Makefile": ".PHONY: gone\ntest-%:\n\techo\n"}, []),
        ({"Makefile": ".PHONY: gone\n$(DIR)/%.o:\n\techo\n"}, [1]),
        ({"Makefile": ".PHONY: gone\n$(eval $(call rules,a))\n"}, []),
        ({"Makefile": ".PHONY: a\ninclude mk/a.mk\n", "mk/a.mk": "a:\n"}, []),
        ({"Makefile": ".PHONY: a\ninclude mk/*.mk\n", "mk/a.mk": "a:\n", "mk/b.mk": "b:\n"}, []),
        ({"Makefile": ".PHONY: a\ninclude $(TOP)/a.mk\n", "a.mk": "b:\n"}, [1]),
        ({"Makefile": ".PHONY: a\ninclude $(RULES)\n"}, []),
        ({"Makefile": ".PHONY: a\n-include .env.local\n"}, [1]),
        ({"Makefile": ".PHONY: $(NAMES)\nNAMES = a \\\n b\na:\n"}, [1]),
    ],
    ids=["gone", "needed", "pattern", "path-pattern", "eval", "include", "wildcard", "expanded-include", "unknown-include", "env-include", "variable"],
)
def test_orphaned_phony_names(files, expected):
    assert phony_rows(files)[1] == expected


def test_a_script_is_followed_through_the_folders_it_enters():
    files = {"Makefile": ROOT, "web/Makefile": "build:\n", "scripts/calls.txt": ""}
    tree = tree_of(files)
    script = (support.FIXTURES / "calls.txt").read_text(encoding="utf-8")
    assert Calls(tree, "scripts", tree.above("scripts")).gaps(script) == [2, 4, 7, 8, 9, 10, 16, 17, 19, 24]


def test_a_script_below_another_makefile_reaches_both():
    tree = tree_of({"Makefile": "build:\n", "web/Makefile": "bundle:\n", "web/run.sh": ""})
    calls = Calls(tree, "web", tree.above("web"))
    assert calls.gaps("make build\nmake bundle\nmake gone\n") == [3]


def test_a_repository_without_a_makefile_misses_no_target():
    tree = tree_of({"run.sh": ""})
    assert Calls(tree, "", tree.above("")).gaps("make gone\n") == []


def test_a_variable_with_a_dash_is_no_target():
    tree = tree_of({"Makefile": "run:\n\techo $(dry-run)\n"})
    assert Calls(tree, "", tree.above("")).gaps("make run dry-run=1\nmake run wet-run=1\n") == [2]


def test_a_linked_makefile_is_not_judged():
    tree = Tree(support.Tree({"Makefile": "shared/Makefile"}, {"Makefile"}))
    assert Calls(tree, "", tree.above("")).gaps("make gone\n") == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("a:\n\t@$(MAKE) a gone\n", [2]),
        ('a:\n\t"$(MAKE)" $(GOAL) a\n', []),
        ("a:\n\t@$(if $(x),$(MAKE) gone)\n", [2]),
        ("a:\n\tcd /tmp/x && $(MAKE) gone\n\t$(MAKE) gone\n", [3]),
        (".ONESHELL:\na:\n\tcd /tmp/x\n\t$(MAKE) gone\nb:\n\t$(MAKE) gone\n", [6]),
        ("a:\n\techo don't \\\n\t  worry\n\t-make gone\n", [4]),
        ("# $(MAKE) gone\nX = $(MAKE) gone\n", []),
    ],
    ids=["recursive", "variable", "function", "own-shell", "one-shell", "open-quote", "outside"],
)
def test_the_goals_of_recipes(text, expected):
    assert makefile_gaps(tree_of({"Makefile": text}), "Makefile", text) == expected


def test_a_fragment_calls_the_targets_of_what_includes_it():
    text = "part:\n\t$(MAKE) whole gone\n"
    tree = tree_of({"Makefile": "include mk/a.mk\nwhole:\n", "mk/a.mk": text})
    assert makefile_gaps(tree, "mk/a.mk", text) == [2]


def test_the_steps_of_a_workflow():
    tree = tree_of({"Makefile": ROOT, "web/Makefile": "bundle:\n", "docs/a.md": ""})
    assert workflow_gaps(tree, (support.FIXTURES / "calls.yml").read_bytes()) == [5, 8, 9, 12, 18]


@pytest.mark.parametrize("data", [b"jobs: [", b"[" * 5000, b"jobs: 1", b"", b"jobs: {a: {steps: [1, {run: [x]}]}}"], ids=["broken", "deep", "scalar", "empty", "shapes"])
def test_a_workflow_no_parser_reads_has_no_goals(data):
    assert workflow_gaps(tree_of({"Makefile": ROOT}), data) == []
