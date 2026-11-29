import importlib.util
import os
from pathlib import Path

import pytest

SCOPE = Path(__file__).resolve().parents[3] / "skills" / "kvb-quality-audit" / "scripts" / "scope.py"


@pytest.fixture
def scope():
    spec = importlib.util.spec_from_file_location("audit_scope", SCOPE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("uid_map", "mapped"),
    [("0 0 4294967295\n", True), ("1000 1000 1\n", False), ("0 1000 1\n", True), ("1 100000 65536\n", False)],
)
def test_only_a_namespace_without_root_has_an_unmapped_owner(scope, uid_map, mapped):
    assert scope.maps_root(uid_map) is mapped


@pytest.mark.parametrize(
    ("owner", "mode", "unmapped", "changeable"),
    [
        (65534, 0o41777, 65534, True),
        (65534, 0o40775, 65534, True),
        (65534, 0o40755, 65534, False),
        (65534, 0o40555, 65534, False),
        (65534, 0o40755, None, True),
        (0, 0o41777, None, False),
        (0, 0o40777, None, True),
        ("self", 0o40755, 65534, False),
    ],
)
def test_an_unmapped_owner_counts_only_for_a_directory_nobody_else_can_write(scope, owner, mode, unmapped, changeable):
    uid = os.getuid() if owner == "self" else owner
    status = os.stat_result((mode, 0, 0, 2, uid, 0, 0, 0, 0, 0))
    assert scope.foreign(status, unmapped) is changeable


def test_a_write_refuses_an_out_dir_swapped_for_a_link(scope, tmp_path):
    folder = scope.output_dir(tmp_path / "repo", str(tmp_path / "out"))
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir(mode=0o700)
    folder.rmdir()
    folder.symlink_to(elsewhere)
    with pytest.raises(scope.Usage, match="changed since it was checked"):
        scope.put(folder, "plan.json", "{}")
    assert list(elsewhere.iterdir()) == []


def test_a_write_lands_private_in_the_checked_out_dir(scope, tmp_path):
    folder = scope.output_dir(tmp_path / "repo", str(tmp_path / "out"))
    scope.put(folder, "plan.json", "{}")
    assert ((folder / "plan.json").read_text(encoding="utf-8"), (folder / "plan.json").stat().st_mode & 0o777) == ("{}", 0o600)


@pytest.mark.parametrize(
    "name",
    [
        "constraints/prod.txt",
        ".github/copilot-instructions.md",
        ".github/instructions/python.instructions.md",
        ".cursor/rules/a.md",
        "docs/agents/a.md",
        "AGENT.md",
        "CLAUDE.local.md",
    ],
)
def test_manifests_and_agent_instructions_are_no_documentation(scope, name):
    assert scope.documentation(name) is False


@pytest.mark.parametrize("name", ["docs/requirements/scan/013-results.md", "README.md", "docs/guide.txt"])
def test_plain_documents_stay_documentation(scope, name):
    assert scope.documentation(name) is True
