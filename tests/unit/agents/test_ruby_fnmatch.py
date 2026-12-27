import json
from pathlib import Path

import pytest

from quality.bots.agents.locks import selected

RECORDED = json.loads((Path(__file__).resolve().parents[1] / "fixtures" / "agents" / "ruby-fnmatch.json").read_bytes())
BRANCH = "refs/heads/"


@pytest.mark.parametrize("pattern", RECORDED["selected"])
def test_a_pattern_selects_the_refs_ruby_selects(pattern):
    found = [name for name in RECORDED["names"] if selected([BRANCH + pattern], BRANCH + name)]
    assert found == RECORDED["selected"][pattern]


@pytest.mark.parametrize("pattern", ["main", "*", "**/*", "/refs/heads/main", "heads/main"])
def test_a_pattern_that_starts_no_full_ref_selects_nothing(pattern):
    assert not selected([pattern], BRANCH + "main")
