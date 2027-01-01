import os
import re
import shlex
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PAGES = sorted((ROOT / "skills").glob("*/SKILL.md"))
SKILL = re.compile(r"\bkvb-[a-z]+(?:-[a-z]+)+\b")
LAUNCHER = "kvb-quality-python"
CALL = re.compile(r"`((?:env\s[^`]*\s)?git\s[^`]*)`")
OWN = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.org", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.org"}
IDS = {"<path>": "a.txt", "<a>": "HEAD~1", "<b>": "HEAD", "<symbol>": "two"}


def compared() -> list:
    """
    Returns:
        The words of each git call a skill tells an agent to read a change
        or a commit with, a revision in the place of each id.
    """
    calls = [found[1] for page in sorted((ROOT / "skills").glob("*/*.md")) for found in CALL.finditer(page.read_text(encoding="utf-8"))]
    for name, real in IDS.items():
        calls = [call.replace(name, real) for call in calls]
    return [words for words in map(shlex.split, calls) if {"diff", "blob", "grep"} & set(words)]


def ran(repo: Path, *words: str) -> subprocess.CompletedProcess:
    env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    return subprocess.run(words, cwd=repo, env={**env, **OWN}, capture_output=True, text=True, check=False)


def commit(folder: Path, text: str) -> None:
    (folder / "a.txt").write_text(text, encoding="utf-8")
    ran(folder, "git", "add", "-A").check_returncode()
    ran(folder, "git", "commit", "--quiet", "--message", text).check_returncode()


@pytest.fixture
def repo(tmp_path) -> Path:
    """
    Returns:
        A repository of two commits whose a.txt is changed and staged.
    """
    folder = tmp_path / "repo"
    folder.mkdir()
    ran(folder, "git", "init", "--quiet").check_returncode()
    (folder / ".gitattributes").write_text("*.txt diff=own\n", encoding="utf-8")
    for text in ("one\n", "two\n"):
        commit(folder, text)
    (folder / "a.txt").write_text("three\n", encoding="utf-8")
    ran(folder, "git", "add", "-A").check_returncode()
    return folder


@pytest.mark.parametrize("call", compared(), ids=" ".join)
def test_a_call_a_skill_names_starts_no_program_of_the_repository(call, repo, tmp_path):
    mark = tmp_path / "ran"
    for key in ("diff.external", "diff.own.textconv", "diff.own.command", "core.pager"):
        ran(repo, "git", "config", key, f"touch '{mark}'; cat").check_returncode()
    ran(repo, "git", "config", "core.fsmonitor", f": >'{mark}'; false").check_returncode()
    done = ran(repo, *call)
    assert (done.returncode, mark.exists()) == (0, False), done.stderr
    assert done.stdout


@pytest.mark.parametrize("call", [["git", "cat-file", "blob", "HEAD:a.txt"], *compared()], ids=" ".join)
def test_a_missing_object_starts_no_program_of_the_repository(call, repo, tmp_path):
    mark = tmp_path / "ran"
    blob = ran(repo, "git", "rev-parse", "HEAD:a.txt").stdout.strip()
    (repo / ".git/objects" / blob[:2] / blob[2:]).unlink()
    settings = {
        "core.repositoryFormatVersion": "1",
        "extensions.partialClone": "origin",
        "remote.origin.promisor": "true",
        "remote.origin.url": "nowhere.invalid:x",
        "core.sshCommand": f"touch '{mark}'; false",
    }
    for key, value in settings.items():
        ran(repo, "git", "config", key, value).check_returncode()
    ran(repo, *call)
    assert mark.exists() is (call[0] == "git")


def test_no_call_is_missed_for_the_way_its_line_breaks():
    pages = "".join(page.read_text(encoding="utf-8") for page in (ROOT / "skills").glob("*/*.md"))
    assert pages.count("GIT_NO_LAZY_FETCH=1") == sum("GIT_NO_LAZY_FETCH=1" in call for call in compared())


PLAIN = [["git", "diff", "--no-ext-diff", "HEAD~1", "HEAD"], ["git", "diff", "--no-ext-diff", "--cached"], ["git", "grep", "two", "HEAD"]]


@pytest.mark.parametrize("call", [*PLAIN, *compared()], ids=" ".join)
def test_a_changed_submodule_starts_no_program_of_its_own(call, repo, tmp_path):
    mark, inner = tmp_path / "ran", repo / "sub"
    inner.mkdir()
    ran(inner, "git", "init", "--quiet").check_returncode()
    (repo / ".gitmodules").write_text('[submodule "sub"]\n\tpath = sub\n\turl = ./sub\n', encoding="utf-8")
    for text in ("one\n", "two\n"):
        commit(inner, text)
        commit(repo, text)
    commit(inner, "three\n")
    ran(repo, "git", "add", "-A").check_returncode()
    ran(inner, "git", "config", "diff.external", f"touch '{mark}'; true").check_returncode()
    ran(inner, "git", "config", "core.fsmonitor", f": >'{mark}'; false").check_returncode()
    for key, value in {"diff.submodule": "diff", "submodule.recurse": "true", "submodule.sub.active": "true"}.items():
        ran(repo, "git", "config", key, value).check_returncode()
    done = ran(repo, *call)
    assert (done.returncode, mark.exists()) == (0, call[0] == "git"), done.stderr


def test_no_skill_and_no_module_names_a_skill_of_another_repository():
    known = {LAUNCHER, *(page.parent.name for page in PAGES)}
    files = [path for top in ("skills", "src") for path in (ROOT / top).rglob("*") if path.is_file() and path.suffix != ".pyc"]
    strange = {(str(path.relative_to(ROOT)), name) for path in files for name in SKILL.findall(path.read_text(encoding="utf-8", errors="replace"))}
    assert {place for place in strange if place[1] not in known} == set()
