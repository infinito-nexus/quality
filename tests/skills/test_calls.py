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
CALL = re.compile(r"`(git [^`]*)`")
OWN = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.org", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.org"}
IDS = {"<path>": "a.txt", "<a>": "HEAD~1", "<b>": "HEAD"}


def compared() -> list:
    """
    Returns:
        The words of each git call a skill tells an agent to read a change
        with, a revision in the place of each id.
    """
    calls = [found[1] for page in PAGES for found in CALL.finditer(page.read_text(encoding="utf-8"))]
    for name, real in IDS.items():
        calls = [call.replace(name, real) for call in calls]
    return [words for words in map(shlex.split, calls) if {"diff", "blob"} & set(words)]


@pytest.mark.parametrize("call", compared(), ids=" ".join)
def test_a_call_a_skill_names_starts_no_program_of_the_repository(call, tmp_path):
    env, mark = {**os.environ, **OWN}, tmp_path / "ran"
    repo = tmp_path / "repo"

    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=repo, env=env, capture_output=True, check=True)

    repo.mkdir()
    git("init", "--quiet")
    for text in ("one\n", "two\n"):
        (repo / "a.txt").write_text(text, encoding="utf-8")
        (repo / ".gitattributes").write_text("*.txt diff=own\n", encoding="utf-8")
        git("add", "-A")
        git("commit", "--quiet", "--message", text)
    (repo / "a.txt").write_text("three\n", encoding="utf-8")
    git("add", "-A")
    for key in ("diff.external", "diff.own.textconv", "diff.own.command", "core.pager"):
        git("config", key, f"touch '{mark}'; cat")
    git("config", "core.fsmonitor", f": >'{mark}'; false")
    done = subprocess.run(call, cwd=repo, env=env, capture_output=True, text=True, check=False)
    assert (done.returncode, mark.exists()) == (0, False), done.stderr
    assert done.stdout


def test_no_skill_and_no_module_names_a_skill_of_another_repository():
    known = {LAUNCHER, *(page.parent.name for page in PAGES)}
    files = [path for top in ("skills", "src") for path in (ROOT / top).rglob("*") if path.is_file() and path.suffix != ".pyc"]
    strange = {(str(path.relative_to(ROOT)), name) for path in files for name in SKILL.findall(path.read_text(encoding="utf-8", errors="replace"))}
    assert {place for place in strange if place[1] not in known} == set()
