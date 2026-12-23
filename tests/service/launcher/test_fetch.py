import os
import subprocess

import pytest

from tests.service.support import load_launcher, step_of
from tests.unit.stubs import install_stub

launcher = load_launcher()
URL = "https://example.org/a/b"
SHA = "0123456789abcdef0123456789abcdef01234567"
PLAIN = {"PATH": os.environ["PATH"], "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}


def run_fetch(tmp_path, stderr: str, agent: str) -> subprocess.CompletedProcess:
    """
    Args:
        tmp_path: Folder for the fake git, its call log `calls` and the fetch log.
        stderr: What the fake `git clone` prints before it fails; empty for a clone that works.
        agent: The user agent the fetch step passes as `$2`.

    Returns:
        The finished FETCH_SCRIPT run against the fake git.
    """
    install_stub(tmp_path, "git", "shell/fetch-git.sh", {})
    script = launcher.FETCH_SCRIPT.replace("/tmp/fetch.log", str(tmp_path / "fetch.log"))  # nocheck: security.temp-path -- the fetch step's log path inside its container, swapped for tmp_path here
    environment = {"PATH": f"{tmp_path}:/usr/bin:/bin", "STDERR": stderr, "SHA": SHA, "CALLS": str(tmp_path / "calls")}
    return subprocess.run(["sh", "-c", script, "sh", URL, agent], env=environment, capture_output=True, text=True, check=False)


def test_fetch_argv(harness):
    harness.submit(1, {"kind": "url", "url": URL})
    harness.run()
    fetch = harness.runs()[0]["argv"]
    assert step_of(harness.runs()[0]) == "fetch"
    settings = harness.config["fetch"]
    assert {f"--env=https_proxy={settings['proxy']}", f"--network={settings['network']}"} <= set(fetch)
    assert set(launcher.FETCH_ENVIRONMENT) <= set(fetch)
    assert not any(proxy in arg.lower() for arg in fetch for proxy in ("no_proxy", "all_proxy", "http_proxy="))
    assert fetch[fetch.index("-c") + 1] == launcher.FETCH_SCRIPT
    assert fetch[-2:] == [URL, harness.config["fetch"]["user_agent"]]
    report = harness.report(1)
    assert (report["status"], report["commit"], report["history"]) == ("done", "0123abc", "HEAD only: history not scanned")


def test_fetch_tries_dot_git(harness):
    harness.step(fetch=(128, ""))
    harness.submit(1, {"kind": "url", "url": URL})
    harness.run()
    tried = [call["argv"][-2] for call in harness.runs()]
    assert tried == [URL, URL + ".git"]
    assert harness.report(1)["reason"] == "not reachable"


def test_fetch_too_large(harness):
    harness.step(fetch=(launcher.TOO_LARGE_EXIT, ""))
    harness.submit(1, {"kind": "url", "url": URL})
    harness.run()
    assert [step_of(call) for call in harness.runs()] == ["fetch"]
    assert harness.report(1)["reason"] == "too large"


@pytest.mark.parametrize(
    ("stderr", "code", "stdout"),
    [
        ("", 0, SHA),
        ("fatal: write error: No space left on device", launcher.TOO_LARGE_EXIT, ""),
        ("fatal: repository not found", 1, ""),
        ("remote: fatal: No space left on device", 1, ""),
        ("fatal: remote error: No space left on device", 1, ""),
    ],
)
def test_fetch_script_exit(tmp_path, stderr, code, stdout):
    done = run_fetch(tmp_path, stderr, "agent")
    assert (done.returncode, done.stdout.strip()) == (code, stdout)


def test_fetch_script_hardens_the_clone(tmp_path):
    assert run_fetch(tmp_path, "", "agent/1").returncode == 0
    clone = (tmp_path / "calls").read_text(encoding="utf-8").splitlines()[0]
    assert clone == (
        "-c http.followRedirects=false -c transfer.fsckObjects=true -c http.userAgent=agent/1 "
        f"clone --quiet --depth 1 --no-checkout --single-branch -- {URL} /src/repo"
    )


@pytest.fixture
def source(tmp_path):
    repo = tmp_path / "source"
    git = ["git", "-C", str(repo), "-c", "user.name=canary", "-c", "user.email=canary@example.invalid"]
    subprocess.run(["git", "init", "-q", str(repo)], env=PLAIN, check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "canary"], env=PLAIN, check=True)
    return repo


def test_the_fetch_step_clones_over_https_only(harness, source, tmp_path):
    harness.submit(1, {"kind": "url", "url": "https://example.org/a/b"})
    harness.run()
    flags = [arg.removeprefix("--env=") for arg in harness.runs()[0]["argv"] if arg.startswith("--env=GIT_")]
    step = {**PLAIN, **dict(flag.split("=", 1) for flag in flags)}

    def clone(name, environment):
        return subprocess.run(["git", "clone", "-q", source.as_uri(), str(tmp_path / name)], env=environment, capture_output=True, text=True, check=False)

    assert clone("control", PLAIN).returncode == 0
    refused = clone("refused", step)
    assert (refused.returncode, "transport 'file' not allowed" in refused.stderr) == (128, True)
