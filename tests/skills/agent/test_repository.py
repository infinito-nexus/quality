import json
import os
import subprocess
from pathlib import Path

import pytest

from quality.agent import ledger
from quality.agent.repository import identity, place, shallow
from tests.skills.gitcase import committed

HOME = "https://example.org/team/app.git"
FORK = "https://example.org/someone/app.git"
RULE = "clean.function-length"
LATER = "2100-01-01T00:00:00+00:00"
EARLIER = "2000-01-01T00:00:00+00:00"
AUTHOR = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@e", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@e"}


def git(folder: str, *args: str) -> None:
    subprocess.run(["git", *args], cwd=folder, check=True, capture_output=True, env={**os.environ, **AUTHOR})


def cloned(source: str, target: Path, origin: str | None) -> str:
    """
    Args:
        source: The repository to clone.
        target: The clone's folder.
        origin: The address its origin gets, None to keep source's path.

    Returns:
        target as a string.
    """
    git(source, "clone", "-q", source, str(target))
    if origin is not None:
        git(str(target), "remote", "set-url", "origin", origin)
    return str(target)


def row(path: str, fields: dict) -> dict:
    return {"rule": RULE, "path": path, "sha1": "1" * 40, **fields}


def recorded(repo: str) -> dict:
    """
    Args:
        repo: The repository a row is recorded in.

    Returns:
        The fields that name it in a row of today.
    """
    here = identity(repo, "HEAD")
    return {"repo": repo, "repo_id": here.roots, "origin": here.origin}


def held(rows: list[dict], repo: str) -> list[str]:
    """
    Args:
        rows: Ledger rows, oldest first.
        repo: The scanned repository's root.

    Returns:
        The paths of the rows that hold for it.
    """
    entries = ledger.parse("\n".join(json.dumps(item) for item in rows), "l")
    return [item["path"] for _key, item in ledger.divided(entries, identity(repo, "HEAD"))[0]]


@pytest.fixture
def home(tmp_path) -> str:
    repo = committed(tmp_path / "home", "one")
    git(repo, "remote", "add", "origin", HOME)
    return repo


def test_a_fork_with_the_same_roots_inherits_no_row_and_a_clone_does(home, tmp_path):
    fork = cloned(home, tmp_path / "fork", FORK)
    clone = cloned(home, tmp_path / "clone", "git@example.org:team/app.git")
    rows = [row("today.py", recorded(home)), row("before.py", {"repo": home, "repo_id": identity(home, "HEAD").roots})]
    assert held(rows, home) == held(rows, clone) == ["today.py", "before.py"]
    assert held(rows, fork) == []


def test_a_clone_of_a_clone_on_this_machine_belongs_to_the_first_repository(home, tmp_path):
    second = cloned(cloned(home, tmp_path / "first", None), tmp_path / "second", None)
    assert held([row("a.py", recorded(home))], second) == ["a.py"]


def test_a_repository_without_a_remote_is_its_folder_in_every_work_tree_and_clone(tmp_path):
    alone = committed(tmp_path / "alone", "one")
    tree = tmp_path / "tree"
    git(alone, "worktree", "add", "-q", "--detach", str(tree))
    clone = cloned(alone, tmp_path / "clone", None)
    fork = cloned(alone, tmp_path / "fork", FORK)
    rows = [row("a.py", recorded(alone))]
    assert held(rows, str(tree)) == held(rows, clone) == ["a.py"]
    assert held(rows, fork) == []


def test_an_old_row_whose_folder_is_gone_keeps_holding_by_its_roots(home, tmp_path):
    rows = [row("a.py", {"repo": str(tmp_path / "gone"), "repo_id": identity(home, "HEAD").roots})]
    assert held(rows, home) == ["a.py"]
    assert held(rows, committed(tmp_path / "other", "two")) == []


def test_a_reused_folder_hands_the_newcomer_no_old_row(home, tmp_path):
    folder = tmp_path / "reused"
    named = row("later.py", {**recorded(home), "repo": str(folder)})
    old = row("old.py", {"repo": str(folder), "date": LATER})
    newcomer = committed(folder, "two")
    assert held([old, named], newcomer) == []
    assert held([old, named], home) == ["old.py", "later.py"]


@pytest.mark.parametrize(("date", "expected"), [(EARLIER, []), (LATER, ["old.py"]), ("unknown", ["old.py"])])
def test_a_folder_nothing_names_holds_unless_its_repository_began_after_the_row(tmp_path, date, expected):
    repo = committed(tmp_path / "repo", "one")
    assert held([row("old.py", {"repo": repo, "date": date})], repo) == expected


def test_a_merge_of_a_second_history_keeps_the_rows(home, tmp_path):
    other = committed(tmp_path / "other", "two")
    rows = [row("a.py", recorded(home)), row("b.py", recorded(other))]
    git(home, "fetch", "-q", other, "HEAD")
    git(home, "merge", "-q", "--allow-unrelated-histories", "-X", "ours", "-m", "both", "FETCH_HEAD")
    assert "," in identity(home, "HEAD").roots
    assert held(rows, home) == ["a.py"]


@pytest.mark.parametrize(
    "url",
    [
        "https://example.org/team/app",
        "https://user:hunter2@Example.org:8443/team/app.git/",
        "ssh://git@example.org:2201/team/app.git",
        "git@example.org:team/app.git",
        "example.org:/team/app",
    ],
)
def test_every_way_to_reach_one_repository_names_one_place(url):
    assert place(url) == "example.org/team/app"


def test_a_malformed_remote_leaves_the_repository_unidentified(home):
    git(home, "remote", "set-url", "origin", "https://[broken/team/app.git")
    assert identity(home, "HEAD") is None


def test_a_file_url_names_the_repository_on_this_machine(home, tmp_path):
    spaced = cloned(home, tmp_path / "with space", HOME)
    clone = cloned(home, tmp_path / "clone", f"file://{spaced.replace(' ', '%20')}")
    assert identity(clone, "HEAD") == identity(home, "HEAD")


def test_only_a_cut_history_is_shallow(home, tmp_path):
    git(home, "commit", "-q", "--allow-empty", "-m", "second")
    cut = tmp_path / "cut"
    git(home, "clone", "-q", "--depth", "1", f"file://{home}", str(cut))
    assert shallow(cut)
    assert not shallow(Path(home))
