import os
import signal
import subprocess
from pathlib import Path

import pytest

from quality import QualityError, process
from quality.agent import diff
from quality.environment import open_repository
from tests.skills.gitcase import submodule
from tests.unit.needs import CONFIG_HOOKS
from tests.unit.stubs import install_stub

PAST_A_PIPE = 100_000
GIT_ENV = {
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_AUTHOR_NAME": "Agent Diff",
    "GIT_AUTHOR_EMAIL": "agent-diff@example.invalid",
    "GIT_COMMITTER_NAME": "Agent Diff",
    "GIT_COMMITTER_EMAIL": "agent-diff@example.invalid",
}


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True)
    return result.stdout.strip()


def write(repo: Path, name: str, text: str) -> None:
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def commit(repo: Path, files: dict) -> str:
    """
    Args:
        repo: The fixture repository.
        files: Path to the whole new text of each file the commit writes.

    Returns:
        The commit id.
    """
    for name, text in files.items():
        write(repo, name, text)
    git(repo, "add", "--all")
    git(repo, "commit", "--quiet", "--message", "fixture")
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    for name, value in GIT_ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("HOME", str(tmp_path))
    folder = tmp_path / "repo"
    folder.mkdir()
    git(folder, "init", "--quiet")
    return folder


@pytest.fixture
def planted(repo, tmp_path) -> Path:
    """
    Returns:
        The file the git at the top of the repository creates once it runs.
    """
    mark = tmp_path / "ran"
    install_stub(repo, "git", "shell/tool.sh", {"touch": mark})
    return mark


def test_the_working_tree_against_head_counts_replaced_and_appended_lines(repo):
    commit(repo, {"a.py": "one\ntwo\nthree\n"})
    write(repo, "a.py", "one\nTWO\nthree\nfour\n")
    assert diff.added_lines(repo, staged=False, base=None) == {"a.py": {2, 4}}
    assert diff.added_lines(repo, staged=True, base=None) == {}


def test_staged_reads_the_index_and_the_working_tree_reads_both(repo):
    commit(repo, {"a.py": "one\n", "b.py": "x\n"})
    write(repo, "a.py", "one\nstaged\n")
    git(repo, "add", "a.py")
    write(repo, "b.py", "x\nunstaged\n")
    assert diff.added_lines(repo, staged=True, base=None) == {"a.py": {2}}
    assert diff.added_lines(repo, staged=False, base=None) == {"a.py": {2}, "b.py": {2}}


def test_a_base_replaces_head_as_the_side_the_diff_starts_from(repo):
    base = commit(repo, {"a.py": "one\n"})
    commit(repo, {"a.py": "one\ntwo\n"})
    write(repo, "a.py", "one\ntwo\nthree\n")
    assert diff.added_lines(repo, staged=False, base=base) == {"a.py": {2, 3}}
    assert diff.added_lines(repo, staged=True, base=base) == {"a.py": {2}}
    assert diff.added_lines(repo, staged=False, base=None) == {"a.py": {3}}


def test_an_unborn_branch_diffs_its_index_against_the_empty_tree(repo):
    write(repo, "a.py", "one\ntwo\n")
    git(repo, "add", "a.py")
    assert diff.added_lines(repo, staged=True, base=None) == {"a.py": {1, 2}}
    with pytest.raises(diff.DiffError):
        diff.added_lines(repo, staged=False, base=None)


def test_a_rename_reports_only_the_lines_it_changes_under_the_new_name(repo):
    commit(repo, {"old.py": "".join(f"line {number}\n" for number in range(1, 21))})
    git(repo, "mv", "old.py", "new.py")
    write(repo, "new.py", "".join(f"line {number}\n" for number in range(1, 20)) + "changed\n")
    git(repo, "add", "new.py")
    assert diff.added_lines(repo, staged=True, base=None) == {"new.py": {20}}


def test_deleted_and_binary_files_add_no_lines(repo):
    commit(repo, {"gone.py": "one\n", "kept.py": "one\n"})
    (repo / "gone.py").unlink()
    (repo / "blob.bin").write_bytes(b"\x00\x01\x02")
    git(repo, "add", "--all")
    assert diff.added_lines(repo, staged=True, base=None) == {}


def test_a_missing_final_newline_does_not_shift_the_numbers(repo):
    commit(repo, {"a.txt": "a"})
    write(repo, "a.txt", "a\nb")
    assert diff.added_lines(repo, staged=False, base=None) == {"a.txt": {1, 2}}


def test_a_quoted_path_is_reported_decoded(repo):
    commit(repo, {"ä b.py": "one\n"})
    write(repo, "ä b.py", "one\ntwo\n")
    for quoted in ("true", "false"):
        git(repo, "config", "core.quotepath", quoted)
        assert diff.added_lines(repo, staged=False, base=None) == {"ä b.py": {2}}


@pytest.mark.parametrize("beside", [(), ("evil\ufffd.py",)])
@pytest.mark.parametrize("quoted", ["true", "false"])
def test_a_changed_name_that_is_no_utf8_is_told_and_never_becomes_another(repo, beside, quoted):
    commit(repo, {"a.py": "one\n"})
    git(repo, "config", "core.quotepath", quoted)
    (repo / os.fsdecode(b"evil\xff.py")).write_text("one\n", encoding="utf-8")
    for name in beside:
        write(repo, name, "one\n")
    git(repo, "add", "--all")
    told = r"'evil\\xff\.py' is no UTF-8"
    with pytest.raises(diff.DiffError, match=told):
        diff.isolated_git(repo, "diff", "-z", "--name-only", "HEAD", "--")
    for staged in (True, False):
        with pytest.raises(diff.DiffError, match=told):
            diff.added_lines(repo, staged=staged, base=None)


@pytest.mark.usefixtures("repo")
def test_a_repository_below_a_folder_that_is_no_utf8_is_never_taken_for_another(tmp_path):
    folder = tmp_path / os.fsdecode(b"re\xff")
    folder.mkdir()
    git(folder, "init", "--quiet")
    with pytest.raises(diff.DiffError, match="is no UTF-8"):
        diff.isolated_git(folder, "rev-parse", "--show-toplevel")


def test_text_that_is_no_utf8_is_still_counted_line_by_line(repo):
    commit(repo, {"a.py": "one\n"})
    (repo / "a.py").write_bytes(b"one\n\xff\xfe\nthree\n")
    assert diff.added_lines(repo, staged=False, base=None) == {"a.py": {2, 3}}


def test_paths_stay_relative_to_the_work_tree_root_from_a_subfolder(repo):
    commit(repo, {"sub/c.py": "one\n", "top.py": "one\n"})
    write(repo, "sub/c.py", "one\ntwo\n")
    write(repo, "top.py", "zero\none\n")
    assert diff.added_lines(repo / "sub", staged=False, base=None) == {"sub/c.py": {2}, "top.py": {1}}


def test_a_base_that_looks_like_an_option_is_refused_before_git_runs(repo, tmp_path):
    commit(repo, {"a.py": "one\n"})
    written = tmp_path / "written"
    with pytest.raises(diff.DiffError):
        diff.added_lines(repo, staged=False, base=f"--output={written}")
    assert not written.exists()


def test_an_unknown_base_is_a_diff_error(repo):
    commit(repo, {"a.py": "one\n"})
    with pytest.raises(diff.DiffError):
        diff.added_lines(repo, staged=False, base="no-such-ref")


def test_a_hunk_header_git_never_prints_drops_its_file():
    text = "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ broken @@\n+x\n"
    assert diff.parse(text) == {}


def changed_past_the_driver(repo: Path, driver: bytes, mark: Path) -> None:
    """
    Args:
        repo: The fixture repository, whose config names the driver.
        driver: The filter driver every file of it gets.
        mark: The file the driver creates once it runs, as it does under a
            plain git, but not under diff.isolated_git.
    """
    commit(repo, {"a.txt": "one\n"})
    (repo / ".git" / "info").mkdir(exist_ok=True)
    (repo / ".git" / "info" / "attributes").write_bytes(b"* filter=" + driver + b"\n")
    write(repo, "a.txt", "two\n")
    os.utime(repo / "a.txt", (1, 1))
    assert diff.isolated_git(repo, "diff", "--no-renames", "-z", "--name-only", "HEAD", "--") == "a.txt\0"
    assert not mark.exists()
    assert diff.added_lines(repo, staged=False, base=None) == {"a.txt": {1}}
    assert not mark.exists()
    subprocess.run(["git", "diff", "--name-only", "HEAD", "--"], cwd=repo, capture_output=True, check=False)
    assert mark.exists()


def test_reading_the_work_tree_runs_no_filter_driver_of_the_repository(repo, tmp_path):
    mark = tmp_path / "ran"
    git(repo, "config", "filter.ev.il.clean", f"touch {mark}; cat")
    git(repo, "config", "filter.ev.il.process", f"touch {mark}")
    git(repo, "config", "filter.ev.il.required", "true")
    changed_past_the_driver(repo, b"ev.il", mark)


def test_a_filter_driver_whose_name_is_no_utf8_runs_no_command_either(repo, tmp_path):
    mark = tmp_path / "ran"
    with (repo / ".git" / "config").open("ab") as config:
        config.write(b'[filter "\xff"]\n\tclean = "touch ' + os.fsencode(mark) + b'; cat"\n\trequired = true\n')
    changed_past_the_driver(repo, b"\xff", mark)


def test_no_variable_of_the_caller_hides_a_filter_driver_of_the_repository(repo, tmp_path, monkeypatch):
    mark = tmp_path / "ran"
    git(repo, "config", "filter.x.clean", f"touch {mark}; cat")
    monkeypatch.setenv("GIT_CONFIG", os.devnull)
    changed_past_the_driver(repo, b"x", mark)


def quiet_past_the_hook(repo: Path, mark: Path) -> None:
    """
    Args:
        repo: The fixture repository, which bears a hook for post-index-change.
        mark: The file the hook creates once it runs, as it does under a
            plain git that meets a stale index, but under no reader of
            quality.
    """
    commit(repo, {"a.txt": "one\n"})
    mark.unlink(missing_ok=True)
    opened = open_repository(str(repo), 60, os.environ["PATH"], {})
    changed = ("diff", "--name-only", "HEAD", "--")
    readers = (
        lambda: diff.isolated_git(repo, *changed) == "",
        lambda: diff.added_lines(repo, staged=False, base=None) == {},
        lambda: subprocess.run([opened.git, *changed], cwd=repo, env=opened.env, capture_output=True, check=True).stdout == b"",
    )
    for second, reader in enumerate(readers, 1):
        os.utime(repo / "a.txt", (second, second))
        assert reader()
        assert not mark.exists()
    os.utime(repo / "a.txt", (0, 0))
    git(repo, *changed)
    assert mark.exists()


@pytest.mark.needs(CONFIG_HOOKS)
@pytest.mark.parametrize("name", [b"x", b"a.B=c", b"", b"\xff"])
def test_no_hook_the_config_names_runs_when_a_diff_meets_a_stale_index(repo, tmp_path, name):
    mark = tmp_path / "ran"
    with (repo / ".git" / "config").open("ab") as config:
        config.write(b'[hook "' + name + b'"]\n\tcommand = "touch ' + os.fsencode(mark) + b' #"\n\tevent = post-index-change\n')
    quiet_past_the_hook(repo, mark)


def test_no_hook_file_runs_when_a_diff_meets_a_stale_index(repo, tmp_path):
    mark = tmp_path / "ran"
    install_stub(repo / ".git" / "hooks", "post-index-change", "shell/tool.sh", {"touch": mark})
    quiet_past_the_hook(repo, mark)


def test_a_streamed_git_answers_what_it_is_asked_and_a_failed_one_is_named(repo, tmp_path):
    head = commit(repo, {"a.txt": "one\n"})
    asked = tmp_path / "asked"
    asked.write_text(f"{head}\n", encoding="utf-8")
    with asked.open("rb") as names, diff.streamed(repo, ("cat-file", "--batch-check=%(objecttype)"), diff.own_env(), names) as printed:
        assert [running.stdout for running in process.RUNNING] == [printed]
        assert printed.read() == b"commit\n"
    assert not process.RUNNING
    with asked.open("rb") as names, pytest.raises(diff.DiffError, match="git cat-file: error: unknown option"), diff.streamed(repo, ("cat-file", "--unknown"), diff.own_env(), names) as printed:
        assert printed.read() == b""


def test_a_streamed_git_that_complains_at_length_never_blocks(repo, tmp_path, monkeypatch):
    def blocked(*_args) -> None:
        raise AssertionError("blocked on what git complains of")

    stub = install_stub(tmp_path / "stubs", "git", "shell/tool.sh", {"stdout": "one", "stderr": "x" * PAST_A_PIPE, "exit": 1})
    monkeypatch.setenv("PATH", f"{stub.parent}{os.pathsep}{os.environ['PATH']}")
    previous = signal.signal(signal.SIGALRM, blocked)
    signal.alarm(20)
    try:
        with open(os.devnull, "rb") as names, pytest.raises(diff.DiffError, match="^git cat-file: x+$"), diff.streamed(repo, ("cat-file", "--batch"), diff.own_env(), names) as printed:
            assert printed.read() == b"one\n"
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


@pytest.mark.parametrize("read", [
    lambda folder: diff.isolated_git(folder, "rev-parse", "--git-dir"),
    lambda folder: diff.git(folder, "rev-parse", "--git-dir"),
    lambda folder: diff.added_lines(folder, staged=False, base=None),
], ids=["isolated", "plain", "added-lines"])
def test_the_files_of_a_tree_are_never_taken_for_a_git_directory(repo, read):
    commit(repo, {"a.txt": "one\n"})
    git(repo, "clone", "--quiet", "--bare", ".", "carried")
    carried = repo / "carried"
    git(carried, "config", "core.bare", "false")
    git(carried, "config", "core.worktree", str(carried))
    assert git(carried, "diff", "--name-only", "HEAD", "--") == "a.txt"
    with pytest.raises(diff.DiffError):
        read(carried)


def root_of(folder: Path, inherited: dict) -> str:
    return open_repository(str(folder), 60, os.environ["PATH"], inherited).root


@pytest.mark.parametrize("named", [(), ("GIT_DIR",)], ids=["found", "git-dir"])
def test_a_repository_whose_config_names_another_work_tree_is_refused(repo, named):
    commit(repo, {"a.txt": "one\n", "inner/b.txt": "two\n"})
    inherited = dict.fromkeys(named, str(repo / ".git"))
    assert root_of(repo, inherited) == str(repo)
    git(repo, "config", "core.worktree", str(repo / "inner"))
    with pytest.raises(QualityError, match=f"git takes {repo / 'inner'} for the work tree of {repo}: unset core.worktree"):
        root_of(repo, inherited)


def test_every_honest_way_into_a_work_tree_is_taken(repo, tmp_path):
    commit(repo, {"a.txt": "one\n", "inner/b.txt": "two\n"})
    linked, link = tmp_path / "linked", tmp_path / "link"
    git(repo, "worktree", "add", "--quiet", str(linked))
    link.symlink_to(repo)
    nested = submodule(repo, "sub", tmp_path / "ran")
    ways = {repo / "inner": repo, linked / "inner": linked, link: repo, nested: nested}
    assert {folder: root_of(folder, {}) for folder in ways} == {folder: str(root) for folder, root in ways.items()}


def test_the_work_tree_the_caller_names_is_taken(repo, tmp_path):
    commit(repo, {"a.txt": "one\n"})
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    git_dir = {"GIT_DIR": str(repo / ".git")}
    assert root_of(elsewhere, git_dir) == str(elsewhere)
    assert root_of(repo, {**git_dir, "GIT_WORK_TREE": str(elsewhere)}) == str(elsewhere)


def test_the_added_lines_never_enter_the_work_tree_of_a_submodule(repo, tmp_path):
    commit(repo, {"a.txt": "one\n"})
    mark = tmp_path / "ran"
    inner = submodule(repo, "sub", mark)
    write(repo, "a.txt", "one\ntwo\n")
    assert diff.added_lines(repo, staged=False, base=None) == {"a.txt": {2}}
    assert not mark.exists()
    subprocess.run(["git", "status", "--porcelain"], cwd=inner, capture_output=True, check=False)
    assert mark.exists()


def test_no_setting_of_the_repository_moves_an_added_line_or_runs_a_command(repo, tmp_path):
    lines = [f"{number}\n" for number in range(8)]
    commit(repo, {"a.py": "".join(lines)})
    for key, value in (("diff.interHunkContext", "100"), ("diff.submodule", "diff"), ("core.fsmonitor", f"touch {tmp_path / 'ran'}; false")):
        git(repo, "config", key, value)
    write(repo, "a.py", "".join(["new\n", *lines[1:7], "new\n"]))
    assert diff.added_lines(repo, staged=False, base=None) == {"a.py": {1, 8}}
    assert not (tmp_path / "ran").exists()


def test_the_added_lines_keep_the_settings_of_the_caller(repo, tmp_path, monkeypatch):
    (repo / "a.txt").write_bytes(b"one\r\ntwo\r\n")
    settings = tmp_path / "settings"
    settings.write_text("[core]\n\tautocrlf = true\n", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(settings))
    git(repo, "add", "a.txt")
    git(repo, "commit", "-qm", "both")
    (repo / "a.txt").write_bytes(b"one\r\ntwo\r\nthree\r\n")
    assert diff.added_lines(repo, staged=False, base=None) == {"a.txt": {3}}


@pytest.mark.parametrize("variables", [
    {"GIT_CONFIG_COUNT": ""}, {"GIT_DIFF_OPTS": "-u3"}, {"GIT_CONFIG_PARAMETERS": "'core.quotepath'='false'"},
])
def test_no_variable_of_the_caller_moves_an_added_line_or_a_name(repo, monkeypatch, variables):
    commit(repo, {"\u00fc.txt": "1\n2\n3\n4\n"})
    write(repo, "\u00fc.txt", "1\n2\n3\n4\n5\n")
    for name, value in variables.items():
        monkeypatch.setenv(name, value)
    assert diff.added_lines(repo, staged=False, base=None) == {"\u00fc.txt": {5}}
    write(repo, os.fsdecode(b"a\xff"), "x\n")
    git(repo, "add", "-A")
    with pytest.raises(diff.DiffError, match=r"the name 'a\\xff' is no UTF-8"):
        diff.added_lines(repo, staged=True, base=None)


def test_the_added_lines_read_the_index_a_hook_names(repo, tmp_path, monkeypatch):
    commit(repo, {"a.txt": "one\n"})
    write(repo, "a.txt", "one\ntwo\n")
    monkeypatch.setenv("GIT_INDEX_FILE", str(tmp_path / "index"))
    git(repo, "read-tree", "HEAD")
    git(repo, "add", "a.txt")
    monkeypatch.delenv("GIT_INDEX_FILE")
    assert diff.added_lines(repo, staged=True, base=None) == {}
    monkeypatch.setenv("GIT_INDEX_FILE", str(tmp_path / "index"))
    assert diff.added_lines(repo, staged=True, base=None) == {"a.txt": {2}}


def test_the_added_lines_of_a_partial_clone_fetch_what_it_left_out(repo, tmp_path):
    for text in ("one\n", "one\ntwo\n"):
        commit(repo, {"a.txt": text})
    git(repo, "config", "uploadpack.allowFilter", "true")
    git(repo, "config", "uploadpack.allowAnySHA1InWant", "true")
    git(tmp_path, "clone", "-q", "--filter=blob:none", repo.as_uri(), "partial")
    assert diff.added_lines(tmp_path / "partial", staged=False, base="HEAD~1") == {"a.txt": {2}}


def test_a_name_that_is_no_utf8_is_told_of_a_remote_too(repo):
    git(repo, "remote", "add", "origin", os.fsdecode(b"/srv/up\xff"))
    with pytest.raises(diff.DiffError, match=r"the name '/srv/up\\xff' is no UTF-8"):
        diff.isolated_git(repo, "remote", "get-url", "origin")


def test_filter_overrides_past_the_environment_limit_fail_as_a_diff_error(repo):
    commit(repo, {"a.txt": "one\n"})
    with (repo / ".git" / "config").open("a", encoding="utf-8") as config:
        config.writelines(f'[filter "driver{index:05d}"]\n\tclean = cat\n' for index in range(60000))
    with pytest.raises(diff.DiffError, match="git diff") as failure:
        diff.isolated_git(repo, "diff", "--name-only", "HEAD", "--")
    assert isinstance(failure.value.__cause__, OSError)


def test_a_git_in_the_repository_never_runs_behind_an_empty_path_entry(repo, planted, monkeypatch):
    head = commit(repo, {"a.py": "one\n"})
    write(repo, "a.py", "one\ntwo\n")
    git(repo, "config", "filter.mark.clean", "false")
    monkeypatch.setenv("PATH", f":.:{os.environ['PATH']}")
    assert diff.isolated_git(repo, "rev-parse", "HEAD") == f"{head}\n"
    assert diff.git(repo, "rev-parse", "HEAD") == f"{head}\n"
    assert diff.added_lines(repo, staged=False, base=None) == {"a.py": {2}}
    assert not planted.exists()


def test_a_git_that_lies_in_the_repository_is_refused(repo, planted, monkeypatch, tmp_path):
    commit(repo, {"sub/a.py": "one\n"})
    linked = tmp_path / "linked"
    linked.mkdir()
    (linked / "git").symlink_to(repo / "git")
    before = os.environ["PATH"]
    for folder in (repo, linked):
        monkeypatch.setenv("PATH", f"{folder}:{before}")
        for start in (repo, repo / "sub"):
            with pytest.raises(diff.DiffError, match="^tool git resolves inside the target repository$"):
                diff.isolated_git(start, "rev-parse", "HEAD")
            with pytest.raises(diff.DiffError, match="^tool git resolves inside the target repository$"):
                diff.added_lines(start, staged=False, base=None)
    assert not planted.exists()


def test_a_git_gets_no_folder_of_the_repository_on_its_path(repo, monkeypatch):
    commit(repo, {"bin/env.sh": "one\n"})
    before = os.environ["PATH"]
    monkeypatch.setenv("PATH", f"{before}:{repo / 'bin'}:{repo}")
    for start in (repo, repo / "bin"):
        assert diff.resolved(start)[0] == before


@pytest.mark.parametrize("path, said", [("", "missing tool: git"), (None, "environment is missing key 'PATH'")])
def test_a_path_without_a_git_is_told(repo, monkeypatch, path, said):
    if path is None:
        monkeypatch.delenv("PATH")
    else:
        monkeypatch.setenv("PATH", path)
    for start in (diff.git, diff.isolated_git):
        with pytest.raises(diff.DiffError, match=f"^{said}$"):
            start(repo, "rev-parse", "HEAD")
