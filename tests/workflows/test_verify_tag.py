import os
import re
import subprocess
from pathlib import Path

import pytest

from tests.unit.needs import gpg_home
from tests.workflows.support import load, verifier_of

SCRIPT = Path(__file__).resolve().parents[2] / ".github" / "release" / "verify-tag.sh"
EXPRESSION = re.compile(r"\$\{\{[^}]*\}\}")
pytestmark = pytest.mark.needs("gpg")


def run(argv: list, cwd: Path, env: dict) -> subprocess.CompletedProcess:
    return subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, check=False)


def make_key(home: Path, name: str, base: dict) -> str:
    home.mkdir(mode=0o700)
    env = {**base, "GNUPGHOME": str(home)}
    run(["gpg", "--batch", "--passphrase", "", "--quick-gen-key", f"{name} <{name}@example.org>", "ed25519", "sign", "never"], home, env)
    fingerprint = run(["gpg", "--batch", "--with-colons", "--list-keys", name], home, env).stdout
    return next(line.split(":")[9] for line in fingerprint.splitlines() if line.startswith("fpr:"))


@pytest.fixture
def homes():
    with gpg_home() as folder:
        yield folder


@pytest.fixture
def repo(tmp_path: Path, homes: Path) -> dict:
    base = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "GIT_CONFIG_NOSYSTEM": "1"}
    trusted = make_key(homes / "trusted", "trusted", base)
    other = make_key(homes / "other", "other", base)
    work = tmp_path / "work"
    work.mkdir()
    for argv in (
        ["git", "init", "-q", "-b", "main"],
        ["git", "config", "user.name", "t"],
        ["git", "config", "user.email", "t@example.org"],
    ):
        run(argv, work, base)
    public = run(["gpg", "--batch", "--armor", "--export", trusted], work, {**base, "GNUPGHOME": str(homes / "trusted")}).stdout
    (work / "release-signers.asc").write_text(public)
    run(["git", "add", "release-signers.asc"], work, base)
    run(["git", "commit", "-q", "-m", "signers"], work, base)
    return {"work": work, "base": base, "homes": homes, "trusted": trusted, "other": other}


def gate(repo: dict, tag: str) -> subprocess.CompletedProcess:
    work = repo["work"]
    sha = run(["git", "rev-parse", "HEAD"], work, repo["base"]).stdout.strip()
    env = {
        **repo["base"],
        "TAG": tag,
        "BUILT_SHA": sha,
        "SIGNERS": "main:release-signers.asc",
        "GNUPGHOME": str(repo["homes"] / "verifier"),
    }
    return run(["bash", str(SCRIPT)], work, env)


def tag(repo: dict, name: str, key: str, home: str, signed: bool) -> None:
    env = {**repo["base"], "GNUPGHOME": str(repo["homes"] / home)}
    argv = ["git", "tag", "-s", "-u", key, "-m", name, name] if signed else ["git", "tag", "-a", "-m", name, name]
    assert run(argv, repo["work"], env).returncode == 0


def test_a_tag_signed_by_a_listed_signer_passes(repo: dict):
    tag(repo, "v1.0.0", repo["trusted"], "trusted", True)
    assert gate(repo, "v1.0.0").returncode == 0


def test_an_unsigned_tag_is_refused(repo: dict):
    tag(repo, "v1.0.1", repo["trusted"], "trusted", False)
    assert gate(repo, "v1.0.1").returncode != 0


def test_a_lightweight_tag_is_refused(repo: dict):
    run(["git", "tag", "v1.0.2"], repo["work"], repo["base"])
    assert gate(repo, "v1.0.2").returncode != 0


def test_a_tag_signed_by_an_unlisted_key_is_refused(repo: dict):
    tag(repo, "v1.0.3", repo["other"], "other", True)
    assert gate(repo, "v1.0.3").returncode != 0


def test_a_signed_tag_object_pushed_under_another_tag_name_is_refused(repo: dict):
    tag(repo, "v1.0.5", repo["trusted"], "trusted", True)
    signed = run(["git", "rev-parse", "refs/tags/v1.0.5"], repo["work"], repo["base"]).stdout.strip()
    assert run(["git", "update-ref", "refs/tags/v1.0.6", signed], repo["work"], repo["base"]).returncode == 0
    assert gate(repo, "v1.0.5").returncode == 0
    assert gate(repo, "v1.0.6").returncode != 0


def test_a_listed_signers_tag_on_another_commit_than_the_build_is_refused(repo: dict):
    tag(repo, "v1.0.4", repo["trusted"], "trusted", True)
    run(["git", "commit", "-q", "--allow-empty", "-m", "after the tag"], repo["work"], repo["base"])
    assert gate(repo, "v1.0.4").returncode != 0


def test_a_tag_named_like_the_default_branch_never_supplies_the_gate_or_signers(repo: dict):
    work, base = repo["work"], repo["base"]
    branch = run(["git", "rev-parse", "HEAD"], work, base).stdout.strip()
    run(["git", "update-ref", "refs/remotes/origin/main", branch], work, base)
    run(["git", "commit", "-q", "--allow-empty", "-m", "shadow"], work, base)
    run(["git", "tag", "origin/main"], work, base)
    jobs = load("release.yml")["jobs"]
    *_, fetch, step = jobs[verifier_of(jobs)]["steps"]
    for value in (fetch["env"]["GATE"], step["env"]["SIGNERS"]):
        ref = EXPRESSION.sub("main", value).rsplit(":", 1)[0]
        assert run(["git", "rev-parse", "--verify", f"{ref}^{{commit}}"], work, base).stdout.strip() == branch
