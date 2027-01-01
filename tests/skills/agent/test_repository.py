import json
import os
import subprocess
from pathlib import Path

import pytest

from quality.agent import ledger
from quality.agent.repository import (
    Repository,
    holds,
    identity,
    linked_trees,
    place,
    shallow,
)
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


@pytest.mark.parametrize(
    ("roots", "named", "asked"),
    [("c", {}, []), ("a,c", {}, []), (None, {"/f": "c"}, []), ("a", {}, ["/f"]), (None, {"/f": "a"}, ["/f"]), (None, {}, ["/f"])],
)
def test_the_folder_of_an_old_row_is_asked_only_where_its_history_may_be_here(roots, named, asked):
    folders = []
    old = {"repo": "/f", "date": LATER} | ({"repo_id": roots} if roots else {})
    assert not holds(old, Repository("a,b", "example.org/app", 0), named, folders.append)
    assert folders == asked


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


def test_a_clone_of_a_bare_mirror_on_this_machine_belongs_to_the_mirrored_repository(home, tmp_path):
    mirror = tmp_path / "mirror.git"
    git(home, "clone", "-q", "--mirror", home, str(mirror))
    clone = cloned(str(mirror), tmp_path / "clone", None)
    rows = [row("a.py", recorded(home))]
    assert held(rows, clone) == ["a.py"]
    git(str(mirror), "remote", "remove", "origin")
    assert identity(clone, "HEAD").origin == str(mirror)


def test_a_repository_without_a_remote_is_its_folder_in_every_work_tree_and_clone(tmp_path):
    alone = committed(tmp_path / "alone", "one")
    tree = tmp_path / "tree"
    git(alone, "worktree", "add", "-q", "--detach", str(tree))
    clone = cloned(alone, tmp_path / "clone", None)
    fork = cloned(alone, tmp_path / "fork", FORK)
    rows = [row("a.py", recorded(alone))]
    assert held(rows, str(tree)) == held(rows, clone) == ["a.py"]
    assert held(rows, fork) == []


@pytest.mark.parametrize("link", [None, "gitdir: /nowhere\n", "gitdir: \0\n", "\udcff"])
def test_a_folder_the_repository_only_names_is_none_of_its_work_trees(tmp_path, link):
    alone = committed(tmp_path / "alone", "one")
    tree, tools = tmp_path / "tree", tmp_path / "tools"
    git(alone, "worktree", "add", "-q", "--detach", str(tree))
    tools.mkdir()
    if link is not None:
        (tools / ".git").write_text(link, encoding="utf-8", errors="surrogateescape")
    assert linked_trees(Path(alone)) == [tree]
    git(alone, "worktree", "add", "-q", "--detach", str(tmp_path / "planted"))
    (Path(alone) / ".git/worktrees/planted/gitdir").write_text(f"{tools / '.git'}\n", encoding="utf-8")
    assert linked_trees(Path(alone)) == [tree]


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


def test_a_newcomer_that_accepts_a_hit_of_its_own_still_gets_no_older_row(tmp_path):
    newcomer = committed(tmp_path / "reused", "one")
    old = row("old.py", {"repo": newcomer, "date": EARLIER})
    assert held([old, row("own.py", recorded(newcomer))], newcomer) == ["own.py"]


def test_a_repository_keeps_its_rows_when_it_gets_its_first_remote(tmp_path):
    alone = committed(tmp_path / "alone", "one")
    rows = [row("a.py", recorded(alone))]
    git(alone, "remote", "add", "origin", HOME)
    assert held(rows, alone) == held(rows, cloned(alone, tmp_path / "clone", HOME)) == ["a.py"]
    assert held(rows, cloned(alone, tmp_path / "fork", FORK)) == []


def test_an_old_row_stays_with_its_owner_after_a_merge_and_leaves_a_fork_out(home, tmp_path):
    fork = cloned(home, tmp_path / "fork", FORK)
    roots = identity(home, "HEAD").roots
    rows = [row("folder.py", {"repo": home}), row("roots.py", {"repo": home, "repo_id": roots})]
    git(home, "fetch", "-q", committed(tmp_path / "other", "two"), "HEAD")
    git(home, "merge", "-q", "--allow-unrelated-histories", "-X", "ours", "-m", "both", "FETCH_HEAD")
    assert held(rows, home) == ["folder.py", "roots.py"]
    assert held(rows, fork) == []


def test_the_kept_ledger_names_a_folder_before_the_one_a_newcomer_started(home, tmp_path, monkeypatch):
    council, state = tmp_path / "council", tmp_path / "state"
    kept = state / "agents-council"
    monkeypatch.setenv("AGENTS_COUNCIL_ROOT", str(council))
    monkeypatch.setenv("XDG_STATE_HOME", str(state))
    folder = committed(tmp_path / "reused", "two")
    old, first = row("old.py", {"repo": folder, "date": LATER}), row("first.py", {**recorded(home), "repo": folder})
    for place_of, rows in ((kept, [old, first]), (council, [first, row("own.py", recorded(folder))])):
        place_of.mkdir(parents=True)
        (place_of / "security-accepted.jsonl").write_text("".join(json.dumps(item) + "\n" for item in rows), encoding="utf-8")
    entries = ledger.recorded()
    assert [item["path"] for _key, item in entries] == ["old.py", "first.py", "own.py"]
    assert [item["path"] for _key, item in ledger.divided(entries, identity(folder, "HEAD"))[0]] == ["own.py"]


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


@pytest.mark.parametrize(
    ("url", "named"),
    [
        ("git@[2001:db8::1]:team/app.git", "2001:db8::1/team/app"),
        ("gcrypt::https://user:value@example.org/team/app.git", "example.org/team/app"),
    ],
)
def test_a_bracketed_host_and_a_remote_helper_name_their_place_without_a_credential(url, named):
    assert place(url) == named


@pytest.mark.parametrize("url", ["ext::tool -u user:value host", "https:///team/app.git"])
def test_a_remote_without_a_host_names_no_place(url):
    with pytest.raises(ValueError, match="without a host"):
        place(url)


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
