import json
import re
from types import SimpleNamespace

import pytest

from quality.adapters import shellcheck
from tests.unit.timing import SLOWDOWN_LIMIT, slowdowns

RULE = SimpleNamespace(id="fixture", file_level=False)
COMMAND = SimpleNamespace(bound=[SimpleNamespace(binding=SimpleNamespace(rule=RULE))])


class Files:
    def __init__(self, contents: dict):
        self.files = contents
        self.split = {path: text.split("\n") for path, text in contents.items()}

    def data(self, path: str) -> bytes:
        return self.files[path].encode()

    def lines(self, path: str) -> list:
        return self.split[path]

    def source_key(self, path: str, row: int) -> str:
        return re.sub(r"\s+", "", self.split[path][row - 1])


def comment(code: int, line: int, message: str) -> dict:
    return {"file": "run.sh", "line": line, "column": 1, "code": code, "message": message}


def sourcing(size: int) -> tuple:
    """
    Args:
        size: Number of functions the script defines and of lines the sourced
            library holds.

    Returns:
        The output of shellcheck and the files, every second function used by
        the library.
    """
    contents = {
        "run.sh": ". ./lib.sh\n" + "".join(f"fake_{row}() {{ :; }}\n" for row in range(size)),
        "lib.sh": "".join(f"  fake_{row * 2} \"$@\"   \n" for row in range(size)),
    }
    found = [comment(1091, 1, "Not following: ./lib.sh was not specified as input (see shellcheck -x).")]
    found += [comment(2329, row + 2, "This function is never invoked.") for row in range(size)]
    return json.dumps({"comments": found}).encode(), Files(contents)


def quoting(texts: list) -> tuple:
    """
    Args:
        texts: Single-quoted texts, one per line of a script.

    Returns:
        The output of shellcheck and the script, whose last line holds its
        only `$(`.
    """
    found = [
        comment(2016, row, "Expressions don't expand in single quotes.") | {"endLine": row, "endColumn": len(text) + 1}
        for row, text in enumerate(texts, 1)
    ]
    return json.dumps({"comments": found}).encode(), Files({"run.sh": "\n".join([*texts, "$(id)"])})


def test_unused_names_beside_a_sourced_script_are_judged_in_linear_time():
    assert len(shellcheck.parse(sourcing(10)[0], COMMAND, sourcing(10)[1])) == 5
    assert min(slowdowns(lambda built: shellcheck.parse(built[0], COMMAND, built[1]), 1500, sourcing)) < SLOWDOWN_LIMIT


@pytest.mark.parametrize(
    ("size", "texts"),
    [
        (1500, lambda size: ["'a `name`'", "'to $name'"] * size),
        (20000, lambda size: ["'$name" + "[" + " " * size + "x'"]),
        (20000, lambda size: ["'$name" + "[ ! " * size + "x'"]),
    ],
    ids=["many", "blanks", "brackets"],
)
def test_single_quoted_texts_are_judged_in_linear_time(size, texts):
    assert len(shellcheck.parse(quoting(texts(1))[0], COMMAND, quoting(texts(1))[1])) == 1
    slower = slowdowns(lambda built: shellcheck.parse(built[0], COMMAND, built[1]), size, lambda length: quoting(texts(length)))
    assert min(slower) < SLOWDOWN_LIMIT
