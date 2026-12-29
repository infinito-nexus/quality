import os
import subprocess
from pathlib import Path

import pytest

from tests.skills.gitcase import left_out
from tests.skills.review.support import EXCEPTIONS, run
from tests.unit.stubs import install_stub

COMMENT = "# Exception: the tool reads x"
ENV = {
    **os.environ,
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.org",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.org",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
}


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, env=ENV, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    git(tmp_path, "init", "-q")
    (tmp_path / "a.py").write_text(f"{COMMENT}\nx = 1\n", encoding="utf-8")
    git(tmp_path, "add", "a.py")
    git(tmp_path, "commit", "-q", "-m", "base")
    return tmp_path


def change(repo: Path, text: str) -> None:
    (repo / "a.py").write_text(f"{COMMENT}\nx = 1\n{text}\n", encoding="utf-8")
    git(repo, "add", "a.py")


def test_an_added_exception_comment_asks_for_confirmation(repo):
    change(repo, f"y = 2  {COMMENT}")
    result = run(EXCEPTIONS, repo, "--repo", str(repo), "--staged")
    assert result.returncode == 1
    assert result.stdout.splitlines()[0] == f"a.py:3: y = 2  {COMMENT}"
    assert "--confirm <path>:<line>" in result.stdout


def test_a_work_tree_beside_the_folder_asked_for_is_never_read(repo):
    change(repo, f"y = 2  {COMMENT}")
    (repo / "clean").mkdir()
    git(repo, "config", "core.worktree", "../clean")
    result = run(EXCEPTIONS, repo, "--repo", str(repo), "--staged")
    assert (result.returncode, result.stdout) == (2, "")
    assert "unset core.worktree" in result.stderr


def test_a_confirmed_comment_passes(repo):
    change(repo, COMMENT)
    result = run(EXCEPTIONS, repo, "--repo", str(repo), "--staged", "--confirm", "a.py:3")
    assert (result.returncode, result.stdout) == (0, "")


def test_code_and_an_old_comment_are_not_listed(repo):
    change(repo, 'raise Exception("x")')
    assert run(EXCEPTIONS, repo, "--repo", str(repo), "--staged").returncode == 0


def test_no_program_the_repository_names_runs_while_its_index_is_read(repo, tmp_path_factory):
    mark = tmp_path_factory.mktemp("mark") / "ran"
    change(repo, f"y = 2  {COMMENT}")
    git(repo, "config", "core.fsmonitor", f"touch '{mark}'; false")
    assert run(EXCEPTIONS, repo, "--repo", str(repo), "--staged").returncode == 1
    assert not mark.exists()
    git(repo, "ls-files", "--stage")
    assert mark.exists()


def test_a_git_in_the_repository_never_reads_its_index(repo, tmp_path_factory, monkeypatch):
    mark = tmp_path_factory.mktemp("mark") / "ran"
    change(repo, f"y = 2  {COMMENT}")
    install_stub(repo, "git", "shell/tool.sh", {"touch": mark})
    monkeypatch.setenv("PATH", f":.:{os.environ['PATH']}")
    result = run(EXCEPTIONS, repo, "--repo", str(repo), "--staged")
    assert (result.returncode, mark.exists()) == (1, False), result.stderr


def test_a_commit_in_the_index_is_never_shown_through_a_program_of_the_repository(repo, tmp_path_factory):
    mark = tmp_path_factory.mktemp("mark") / "ran"
    git(repo, "config", "diff.own.textconv", f"touch '{mark}'; cat")
    (repo / ".gitattributes").write_text("*.py diff=own\n", encoding="utf-8")
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, check=True).stdout.strip()
    git(repo, "update-index", "--add", "--cacheinfo", f"160000,{head},sub")
    assert run(EXCEPTIONS, repo, "--repo", str(repo), "--staged").returncode == 0
    assert not mark.exists()
    git(repo, "show", ":sub")
    assert mark.exists()


def test_a_file_a_partial_clone_left_out_is_never_fetched(repo, tmp_path_factory):
    mark = tmp_path_factory.mktemp("mark") / "ran"
    change(repo, COMMENT)
    blob = left_out(repo, ENV, "a.py", mark)
    assert run(EXCEPTIONS, repo, "--repo", str(repo), "--staged").returncode == 2
    assert not mark.exists()
    subprocess.run(["git", "cat-file", "blob", blob], cwd=repo, env=ENV, capture_output=True, check=False)
    assert mark.exists()


def test_the_working_tree_against_a_base_is_read(repo):
    (repo / "a.py").write_text(f"{COMMENT}\nx = 1\n// Exception: y\n", encoding="utf-8")
    result = run(EXCEPTIONS, repo, "--repo", str(repo), "--base", "HEAD")
    assert (result.returncode, result.stdout.splitlines()[0]) == (1, "a.py:3: // Exception: y")


def test_a_link_of_the_working_tree_is_never_followed(repo, tmp_path_factory):
    outside = tmp_path_factory.mktemp("outside") / "b.py"
    outside.write_text(f"{COMMENT}\n", encoding="utf-8")
    (repo / "a.py").unlink()
    (repo / "a.py").symlink_to(outside)
    result = run(EXCEPTIONS, repo, "--repo", str(repo), "--base", "HEAD")
    assert (result.returncode, result.stdout) == (0, "")


@pytest.mark.parametrize("argv", [["--staged", "--base", "HEAD"], []], ids=["two-modes", "no-mode"])
def test_a_usage_error_exits_2(repo, argv):
    assert run(EXCEPTIONS, repo, "--repo", str(repo), *argv).returncode == 2


@pytest.mark.parametrize("quoted", ["true", "false"])
def test_a_changed_name_that_is_no_utf8_exits_2_and_is_told(repo, quoted):
    git(repo, "config", "core.quotepath", quoted)
    (repo / os.fsdecode(b"evil\xff.py")).write_text(f"{COMMENT}\n", encoding="utf-8")
    git(repo, "add", "-A")
    result = run(EXCEPTIONS, repo, "--repo", str(repo), "--staged")
    assert (result.returncode, result.stdout) == (2, "")
    assert "'evil\\xff.py' is no UTF-8" in result.stderr
