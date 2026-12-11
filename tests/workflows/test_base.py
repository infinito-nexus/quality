import os
import subprocess
from pathlib import Path

import pytest

from tests.workflows.support import FETCHED, ROOT, load

ZERO = "0" * 40
IDENTITY = ["-c", "user.name=Test", "-c", "user.email=test@example.org", "-c", "commit.gpgsign=false"]
ISOLATED = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


def base_step() -> dict:
    return next(step for step in load("quality.yml")["jobs"]["check"]["steps"] if step.get("id") == "base")


def git(repo: Path, *args: str) -> str:
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")} | ISOLATED
    return subprocess.run(["git", *IDENTITY, *args], cwd=repo, env=env, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "commit", "-q", "--allow-empty", "-m", "fork point")
    git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(root, "switch", "-q", "-c", "feature")
    git(root, "commit", "-q", "--allow-empty", "-m", "new branch")
    return root


def resolve(repo: Path, tmp_path: Path, **inputs: str) -> tuple:
    step = base_step()
    output = tmp_path / "output"
    output.write_text("", encoding="utf-8")
    runner = tmp_path / "runner"
    fetched = runner / FETCHED.removeprefix("$RUNNER_TEMP/")
    fetched.parent.mkdir(parents=True)
    fetched.symlink_to(ROOT, target_is_directory=True)
    env = {key: os.environ[key] for key in ("PATH", "HOME")} | ISOLATED
    env.update({"GITHUB_OUTPUT": str(output), "RUNNER_TEMP": str(runner)} | dict.fromkeys(step["env"], ""))
    env.update(inputs)
    result = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]], cwd=repo, env=env, capture_output=True, text=True)
    return result.returncode, output.read_text(encoding="utf-8"), result.stderr


def test_the_first_push_of_a_branch_compares_against_its_merge_base_with_the_default_branch(repo, tmp_path):
    fork = git(repo, "rev-parse", "origin/main")
    assert resolve(repo, tmp_path, PUSH_BEFORE=ZERO, DEFAULT_BRANCH="main")[:2] == (0, f"sha={fork}\n")


def test_a_dispatched_run_compares_against_its_merge_base_with_the_default_branch(repo, tmp_path):
    fork = git(repo, "rev-parse", "origin/main")
    assert resolve(repo, tmp_path, DEFAULT_BRANCH="main")[:2] == (0, f"sha={fork}\n")


def test_a_dispatched_run_on_the_default_branch_checks_an_empty_range(repo, tmp_path):
    git(repo, "switch", "-q", "main")
    head = git(repo, "rev-parse", "HEAD")
    assert resolve(repo, tmp_path, DEFAULT_BRANCH="main")[:2] == (0, f"sha={head}\n")


def test_a_push_whose_before_object_is_missing_from_the_clone_compares_against_the_merge_base(repo, tmp_path):
    fork = git(repo, "rev-parse", "origin/main")
    assert resolve(repo, tmp_path, PUSH_BEFORE="1" * 40, DEFAULT_BRANCH="main")[:2] == (0, f"sha={fork}\n")


def test_a_push_whose_before_object_is_missing_from_the_clone_without_a_default_branch_fails(repo, tmp_path):
    code, _, stderr = resolve(repo, tmp_path, PUSH_BEFORE="1" * 40)
    assert (code, "no base for the differential gate" in stderr) == (2, True)


def test_a_run_without_any_base_or_default_branch_fails(repo, tmp_path):
    code, _, stderr = resolve(repo, tmp_path)
    assert (code, "no base for the differential gate" in stderr) == (2, True)


def test_a_push_without_a_before_commit_or_default_branch_fails(repo, tmp_path):
    code, _, stderr = resolve(repo, tmp_path, PUSH_BEFORE=ZERO)
    assert (code, "no base for the differential gate" in stderr) == (2, True)


@pytest.mark.parametrize("source", ["PUSH_BEFORE", "BASE_INPUT"])
def test_a_given_base_wins_over_the_default_branch(repo, tmp_path, source):
    head = git(repo, "rev-parse", "HEAD")
    assert resolve(repo, tmp_path, DEFAULT_BRANCH="main", **{source: head})[:2] == (0, f"sha={head}\n")
