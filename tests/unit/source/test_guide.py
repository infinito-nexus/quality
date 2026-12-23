import pytest

from quality.generic.source.make.calls import Calls
from quality.generic.source.make.guide import guide_gaps
from quality.generic.source.make.tree import Tree
from tests.unit.source import support


def gaps(text: str) -> list:
    tree = Tree(support.Tree({"Makefile": "build deploy-all:\n", "web/Makefile": "bundle:\n"}, set()))
    return guide_gaps(Calls(tree, "", tree.above("")), text)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Run `make build`, then `make gone`.\n", [1]),
        ("# Guide\n\nRun ``make gone`` or `make\ngone`.\n", [3, 3]),
        ("Run make gone.\n", []),
        ("It's `it's` here, `make gone` there.\n", [1]),
        ("`make <target>`, `make deploy-*`, `make`, `make -C web bundle`\n", []),
        ("`make test-<name>`, `make gone-{unit,e2e}`, `make <what to run>`, `make -C <the folder> gone`\n", []),
        ("`make build <in >out`, `make gone <in >out`, `make gone <name>`\n", [1, 1]),
        ("`make gone ${a,b}`, `make gone-{a,b}`\n", [1]),
        ("```sh\nssh host bash <<EOF 2>&1\nmake gone\nEOF\n```\n", []),
        ("```sh\ncat <<EOF>notes.txt\nmake gone\nEOF\nmake gone\n```\n", [5]),
        ("```bash\nmake build\nmake gone\n```\n", [3]),
        ("```console\n$ make gone\n```\n", [2]),
        ("1. Do:\n\n   ```sh\n   make gone\n   ```\n", [4]),
        ("> ```\n> make gone\n", [2]),
        ("```\nmake build\n```\n```yaml\nmake gone\n```\n`make gone`\n", [7]),
        ("```python\nmake gone\n```\n\n~~~\nmake gone\n~~~\n", [6]),
        ("```bash\ncd web\nmake bundle\nmake build\n```\n\nThen `make build`.\n", [4]),
    ],
    ids=["span", "long-and-wrapped", "prose", "apostrophe", "placeholder", "name-to-fill-in", "redirection", "shell-variable", "heredoc-and-errors", "heredoc-into-a-file", "block", "prompt", "list", "quote", "adjacent", "language", "folder"],
)
def test_the_make_calls_a_guide_shows(text, expected):
    assert gaps(text) == expected


def test_a_guide_without_a_makefile_misses_no_target():
    tree = Tree(support.Tree({"AGENTS.md": ""}, set()))
    assert guide_gaps(Calls(tree, "", tree.above("")), "`make gone`\n") == []
