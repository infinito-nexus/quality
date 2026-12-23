import pytest

from tests.integration.hardening.decisions.support import judged, places

COMMENT = "clean.comment"


def module(name: str, *notes: str) -> str:
    return f"{name} = 0\n" + "".join(f"# {note} note\n{name}_{index} = {index}\n" for index, note in enumerate(notes))


@pytest.mark.parametrize(
    ("before", "after", "found"),
    [
        (
            {"z.py": module("z", "old"), "w.py": module("w", "shared"), "a.py": module("a")},
            {"z.py": module("z", "fresh", "shared"), "w.py": module("w"), "a.py": module("a", "shared")},
            [("a.py", 2), ("z.py", 2)],
        ),
        (
            {"z.py": module("z", "old"), "m.py": module("m", "older"), "w.py": module("w", "shared", "other"), "a.py": module("a")},
            {"z.py": module("z", "fresh", "shared"), "m.py": module("m", "shared", "other"), "w.py": module("w"), "a.py": module("a", "other")},
            [("a.py", 2), ("m.py", 2), ("z.py", 2)],
        ),
    ],
    ids=["one step", "two steps"],
)
def test_a_moved_comment_hides_no_new_one_that_another_place_could_explain(target, mode, before, after, found):
    assert places(judged(target, mode, before, after), COMMENT) == found


@pytest.mark.parametrize(
    ("before", "after", "found"),
    [
        (
            {"a.py": "call = print\ncall(1)\n", "b.py": "def run(call):\n    call(2)\n\n\ncall(0)\n"},
            {"a.py": "call(1)\n", "b.py": "def run(other):\n    call(2)\n\n\ncall(1)\ncall(2)\n"},
            [("a.py", 1), ("b.py", 5), ("b.py", 6)],
        ),
        (
            {"a.py": "call(9)\n", "b.py": "def run(call):\n    call(2)\n\n\ncall(0)\nif True:\n    call(3)\n"},
            {"a.py": "call(3)\n", "b.py": "call(1)\ndef run(other):\n    call(2)\n\n\ncall(2)\ncall(3)\ncall(3)\n"},
            [("b.py", 1), ("b.py", 6), ("b.py", 8)],
        ),
    ],
    ids=["another file could take one", "an old line is written again"],
)
def test_a_finding_on_a_new_line_is_named_before_one_on_an_old_line(target, mode, before, after, found):
    assert places(judged(target, mode, before, after), "coding.undefined-name") == found
