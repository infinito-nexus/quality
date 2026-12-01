import os
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from quality.bots.catalogue import NOT_ON_GITHUB
from quality.bots.github import github_url, hosted
from quality.bots.offline import off_github, snapshot_hits
from quality.gate import baseline_of, new_hits
from quality.repo import Repo, hardened_env
from quality.ruledata import load
from tests.unit.bots.support import RULES, synthetic_rules

MISSING = "repo.bots.missing-config"
DRIFT = "repo.bots.config-drift"
OWNERS = b"* @infinito-nexus/maintainers\n"
GITHUB_REMOTES = (
    "https://github.com/infinito-nexus/quality.git",
    "https://token@GitHub.com:443/infinito-nexus/quality",
    "ssh://git@github.com/infinito-nexus/quality.git",
    "git@github.com:infinito-nexus/quality.git",
    "github.com:infinito-nexus/quality",
)
OTHER_REMOTES = (
    "https://git.example.org/infinito-nexus/quality.git",
    "git@gitlab.com:infinito-nexus/quality.git",
    "https://github.com.example.org/quality.git",
    "file:///srv/git/quality.git",
    "/srv/git/github.com:quality.git",
    "../quality",
    "https://[broken/quality.git",
)


def snapshot(files: dict) -> SimpleNamespace:
    return SimpleNamespace(files=files, data=files.__getitem__, irregular=set(), unchecked=[])


def side(files: dict, head_side: bool, on_github: bool, rules) -> tuple:
    if not on_github:
        return [], off_github(load(rules))
    return snapshot_hits(load(rules), rules.resolve(), snapshot(files), None, head_side)


def findings(hits: list) -> list:
    return sorted((hit.rule.id, hit.path) for hit in hits)


def repository(path, *urls: str) -> Repo:
    env = {"PATH": os.environ["PATH"], "HOME": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
    subprocess.run(["git", "init", "-q", str(path)], env=env, check=True, capture_output=True)
    for index, url in enumerate(urls):
        subprocess.run(["git", "remote", "add", f"r{index}", url], cwd=path, env=env, check=True, capture_output=True)
    return Repo(str(path), hardened_env(os.environ["PATH"], {}, None), 30.0, shutil.which("git"))


@pytest.mark.parametrize("url", GITHUB_REMOTES)
def test_https_ssh_and_scp_like_github_remotes_are_github(url: str):
    assert github_url(url)


@pytest.mark.parametrize("url", OTHER_REMOTES)
def test_other_hosts_and_local_paths_are_not_github(url: str):
    assert not github_url(url)


def test_repository_without_remote_is_not_hosted(tmp_path):
    repo = repository(tmp_path)
    assert repo.remote_urls() == []
    assert not hosted(repo)


def test_any_github_remote_makes_the_repository_hosted(tmp_path):
    repo = repository(tmp_path, OTHER_REMOTES[0], GITHUB_REMOTES[3])
    assert repo.remote_urls() == [OTHER_REMOTES[0], GITHUB_REMOTES[3]]
    assert hosted(repo)


def test_only_non_github_remotes_are_not_hosted(tmp_path):
    assert not hosted(repository(tmp_path, OTHER_REMOTES[0], OTHER_REMOTES[1]))


def test_without_github_remote_no_finding_and_one_note_per_rule():
    hits, notes = side({"app.py": b"x = 1\n"}, True, False, RULES)
    assert hits == []
    assert notes == [f"not_covered: {MISSING}: {NOT_ON_GITHUB}", f"not_covered: {DRIFT}: {NOT_ON_GITHUB}"]


def test_github_remote_reports_the_missing_files_of_bots_required_everywhere(tmp_path):
    rules = synthetic_rules(tmp_path)
    hits = side({"app.py": b"x = 1\n"}, True, True, rules)[0]
    assert findings(hits) == [(MISSING, ".github/CODEOWNERS"), (MISSING, ".github/dependabot.yml")]
    hits = side({"app.py": b"x = 1\n", "CODEOWNERS": OWNERS}, True, True, rules)[0]
    assert findings(hits) == [(MISSING, ".github/dependabot.yml")]


def test_file_missing_on_both_sides_is_not_new():
    files = {"app.py": b"x = 1\n"}
    head = side(files, True, True, RULES)[0]
    assert new_hits(head, baseline_of(side(files, False, True, RULES)[0], {}), {}) == []


def test_file_the_change_removes_is_new():
    head = side({"app.py": b"x = 1\n"}, True, True, RULES)[0]
    base = side({"app.py": b"x = 1\n", ".github/CODEOWNERS": OWNERS}, False, True, RULES)[0]
    assert findings(new_hits(head, baseline_of(base, {}), {})) == [(MISSING, ".github/CODEOWNERS")]
