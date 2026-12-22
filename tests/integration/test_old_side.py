import re
from collections import Counter

import pytest

from tests.integration.support import Target, rule_for, rule_ids

STARTED = re.compile(r"^quality: tool (\S+): exit", re.MULTILINE)
F821 = rule_for("F821")


def started(target, mode: str, before: str, after: str) -> Counter:
    """
    Args:
        target: An empty repository.
        mode: staged or base.
        before: Content of the one file on the old side.
        after: Its content in the change.

    Returns:
        How often the check of that change, which finds nothing new, started
        each tool.
    """
    target.write("a.py", before)
    target.start_feature(mode)
    target.write("a.py", after)
    target.advance(mode)
    result = target.judge(mode, "--json", "--verbose")
    assert rule_ids(result) == []
    return Counter(STARTED.findall(result.stderr))


@pytest.fixture
def new_side(tmp_path, mode):
    """
    Returns:
        The tool starts of a change without any finding, which the check
        compares with no old side.
    """
    return started(Target.create(tmp_path / "clean"), mode, "x = 1\n", "x = 2\n")


def test_only_the_tool_of_a_finding_runs_on_the_old_side(target, mode, new_side):
    assert new_side["ruff"] == 1
    assert started(target, mode, "foo(1)\n", "foo( 1)\n") - new_side == Counter(ruff=1)


def test_every_tool_runs_on_the_old_side_of_an_unused_nocheck(target, mode, new_side):
    waived = f"x = 1  # nocheck: {F821} -- an old reason\n"
    assert set(started(target, mode, waived, "y = 2\n" + waived) - new_side) == set(new_side)
