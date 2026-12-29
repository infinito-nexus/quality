from pathlib import Path

import pytest

from tests.e2e.test_host_vs_image import (
    BINARY_VARIABLE,
    built,
    git,
    host_quality,
    outcome,
)
from tests.integration.repository.test_bots import (
    CHECK,
    HEAD,
    MERGE,
    SIGNATURE,
)
from tests.unit.needs import demand_variable

REPOSITORIES = {"core": "QUALITY_E2E_CORE", "quality": "QUALITY_E2E_QUALITY"}
PUBLIC = "https://github.com/infinito-nexus/{}.git"
WORKFLOWS = ".github/workflows/"
CHECKED, UNCHECKED = (f"{WORKFLOWS}quality-e2e-{name}.yml" for name in ("checked", "unchecked"))


def reported(clone: Path, home: Path) -> set:
    """
    Args:
        clone: The clone to check.
        home: An empty folder for the home of this run.

    Returns:
        The path of every workflow the rule reports there.
    """
    home.mkdir()
    result = host_quality(built(BINARY_VARIABLE), clone, "check", "--all", "--rule", SIGNATURE, "--json", home=home)
    return {finding["path"] for finding in outcome(result, "host")["findings"]}


@pytest.mark.parametrize("name", sorted(REPOSITORIES))
def test_rule_tells_an_unchecked_merge_from_a_checked_one_in_a_public_repository(tmp_path: Path, name: str):
    source = demand_variable(REPOSITORIES[name], f"it is the path or URL of the {name} repository that `make test-e2e-signature` clones")
    clone = tmp_path / name
    git(tmp_path, "clone", "--quiet", "--no-local", "--depth", "1", "--", source, str(clone))
    git(clone, "remote", "set-url", "origin", PUBLIC.format(name))
    before = reported(clone, tmp_path / "before")
    assert before <= {str(path.relative_to(clone)) for path in (clone / WORKFLOWS).iterdir()}
    assert name != "quality" or before == set()
    for path, check in ((CHECKED, CHECK), (UNCHECKED, f"{CHECK} || true")):
        (clone / path).write_text(MERGE.format(condition="github.event.action == 'labeled'", check=check, pin=HEAD), encoding="utf-8")
    git(clone, "add", "--", CHECKED, UNCHECKED)
    git(clone, "commit", "--quiet", "--no-verify", "--message", "quality e2e probe")
    assert reported(clone, tmp_path / "after") == before | {UNCHECKED}
