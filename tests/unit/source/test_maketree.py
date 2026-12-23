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
        ("OBJS = prog.o util.o\nprog: $(OBJS)\n", []),
        ("prog: deps\n\tcc -o ${@} x.c\n", []),
        ("prog: deps\n\tcc -o $(@F) x.c\n", []),
        ("NAME = prog\nprog: deps\n\tcc -o $(NAME) x.c\n", []),
        ("NAMES = b c\na: $(NAMES)\n\techo\n", [2]),
        ("FORCE:\ntags: deps\n\tctags -R .\n", []),
    ],
    ids=["declared", "bare", "several", "automatic", "path-needs", "implicit", "named", "path", "variable", "computed", "target-variable", "variable-needs", "braced-automatic", "automatic-part", "named-by-variable", "variable-goals", "conventional"],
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


@pytest.mark.parametrize(
    ("script", "expected"),
    [
        ('make -C "$project" gone\n', []),
        ("for p in a b; do make -C projects/$p gone; done\n", []),
        ('cd "$repo_dir" && make gone\n', []),
        ('make -C "$ROOTFS" gone\n', []),
        ('make -C "$REPO_ROOT" gone\n', [1]),
        ("cd ${PROJECT_ROOT} && make gone\n", [1]),
        ("cd $(git rev-parse --show-toplevel) && make gone\n", [1]),
        ('cd "$(dirname "$0")/.." && make gone\n', [1]),
        ("cd .. && make gone\n", [1]),
        ("cd ../.. && make gone\n", []),
        ("kubectl exec pod -- make gone\n", []),
        ("docker compose run --rm app bash run.sh make gone\n", []),
        ("bash run.sh make gone\n", [1]),
    ],
    ids=["variable", "loop", "clone", "other-name", "root", "braced-root", "toplevel", "own-place", "up", "outside", "cluster", "container", "script"],
)
def test_a_goal_is_judged_only_where_its_makefile_is_known(script, expected):
    tree = tree_of({"Makefile": "build:\n", "scripts/run.sh": ""})
    assert Calls(tree, "scripts", tree.above("scripts")).gaps(script) == expected


@pytest.mark.parametrize(
    ("script", "expected"),
    [
        ("pushd web\nmake build\npopd\nmake deploy\nmake build\n", [5]),
        ("pushd web >/dev/null\npushd /srv\nmake gone\npopd\nmake deploy\npopd\nmake build\n", [5, 7]),
        ('pushd "$dir"\nmake gone\npopd\nmake build\n', [4]),
        ("pushd web\n(popd; make gone)\nmake deploy\n", [3]),
        ("popd\nmake gone\n", []),
        ("pushd web\npopd +1\nmake gone\n", []),
        ("make -sC web build\nmake -kC web deploy\n", [2]),
        ("make -kf other.mk gone\nmake -kj 4 build\n", [2]),
        ("command -v make git\ncommand -pV make git\ncommand make gone\n", [3]),
        ('make deploy <<< yes\nmake deploy <<<"a"b\nmake deploy <<< $(make gone)\n', [3]),
        ('make deploy >"$dir"log\nmake deploy > log gone\n', [2]),
        ("diff <(make gone) <(make deploy)\n", [1]),
    ],
    ids=["back", "nested", "unknown-folder", "subshell", "alone", "numbered", "joined-folder", "joined-options", "lookup", "here-string", "redirection", "process"],
)
def test_the_words_around_a_goal_are_no_goals(script, expected):
    tree = tree_of({"Makefile": "deploy:\n", "web/Makefile": "build:\n"})
    assert Calls(tree, "", tree.above("")).gaps(script) == expected


def test_a_folder_above_without_a_makefile_is_not_judged():
    tree = tree_of({"ext/Makefile": "build:\n", "ext/build.sh": ""})
    assert Calls(tree, "ext", tree.above("ext")).gaps("cd ..\nmake check\n") == []


def test_an_include_is_looked_up_near_the_file_and_in_the_root():
    deep = "/".join(["d"] * 1000)
    words = " ".join(f"x{number}" for number in range(20_000))
    tree = tree_of({f"{deep}/Makefile": f".PHONY: a gone\ninclude {words} a.mk\n", "a.mk": "a:\n"})
    assert tree.group("a.mk") == tree.group(f"{deep}/Makefile")


def test_a_long_variable_is_spelled_out_once():
    words = " ".join(f"w{number}" for number in range(20_000))
    rules = "".join(f"a{number}: $(NAMES)\n\techo $(NAMES)\n" for number in range(20_000))
    tree = tree_of({"Makefile": f"NAMES = {words}\n{rules}"})
    assert len(undeclared(tree.files["Makefile"], tree.known[tree.group("Makefile")])) == 20_000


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
