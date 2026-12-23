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
