import os
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from quality.bots.automerge.offline import OFFLINE_CHECKS
from quality.bots.catalogue import (
    CONFIG_DRIFT,
    MISSING_CONFIG,
    NOT_ON_GITHUB,
    PUBLIC,
)
from quality.bots.github import github_url, hosted
from quality.bots.offline import off_github, snapshot_hits, unjudged_ids
from quality.gate import baseline_of, new_hits
from quality.repo import Repo, hardened_env
from quality.ruledata import load
from tests.unit.bots.support import RULES, synthetic_rules, uncovered

MISSING = "repo.bots.missing-config"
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
    return SimpleNamespace(files=files, data=files.__getitem__, irregular=set(), unchecked=[], unjudged=set())


def side(files: dict, head_side: bool, rules) -> list:
    return snapshot_hits(load(rules), rules.resolve(), snapshot(files), None, head_side)[0]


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


def test_without_github_remote_every_offline_rule_is_not_covered():
    assert off_github(load(RULES)) == uncovered((MISSING_CONFIG, CONFIG_DRIFT, *OFFLINE_CHECKS), NOT_ON_GITHUB)


@pytest.mark.parametrize(("url", "judged"), [(GITHUB_REMOTES[0], True), (OTHER_REMOTES[0], False)], ids=["github", "elsewhere"])
def test_the_offline_rules_judge_only_a_repository_on_github(tmp_path, url, judged):
    unjudged = unjudged_ids(load(RULES), repository(tmp_path, url))
    assert (MISSING in unjudged, len(unjudged)) == ((False, 0) if judged else (True, len(off_github(load(RULES)))))


def test_a_rule_the_selection_leaves_out_judges_nothing_on_github_either(tmp_path):
    chosen = load(RULES).select([MISSING])
    every = unjudged_ids(chosen, repository(tmp_path / "elsewhere", OTHER_REMOTES[0]))
    assert every > {MISSING}
    assert unjudged_ids(chosen, repository(tmp_path / "github", GITHUB_REMOTES[0])) == every - {MISSING}


@pytest.mark.parametrize(("visibility", "unjudged"), [(None, {MISSING}), (PUBLIC, set())], ids=["unread", "public"])
def test_a_bot_only_public_repositories_need_leaves_its_rule_open_until_that_is_read(visibility, unjudged):
    taken = snapshot({"app.py": b"x = 1\n"})
    snapshot_hits(load(RULES), RULES.resolve(), taken, visibility, True)
    assert taken.unjudged & {MISSING} == unjudged


def test_github_remote_reports_the_missing_files_of_bots_required_everywhere(tmp_path):
    rules = synthetic_rules(tmp_path)
    hits = side({"app.py": b"x = 1\n"}, True, rules)
    assert findings(hits) == [(MISSING, ".github/CODEOWNERS"), (MISSING, ".github/dependabot.yml")]
    hits = side({"app.py": b"x = 1\n", "CODEOWNERS": OWNERS}, True, rules)
    assert findings(hits) == [(MISSING, ".github/dependabot.yml")]


def test_file_missing_on_both_sides_is_not_new():
    files = {"app.py": b"x = 1\n"}
    head = side(files, True, RULES)
    assert new_hits(head, baseline_of(side(files, False, RULES), {}), {}) == []


def test_file_the_change_removes_is_new():
    head = side({"app.py": b"x = 1\n"}, True, RULES)
    base = side({"app.py": b"x = 1\n", ".github/CODEOWNERS": OWNERS}, False, RULES)
    assert findings(new_hits(head, baseline_of(base, {}), {})) == [(MISSING, ".github/CODEOWNERS")]
