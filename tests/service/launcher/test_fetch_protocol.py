import os
import subprocess

import pytest

PLAIN = {"PATH": os.environ["PATH"], "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}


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
