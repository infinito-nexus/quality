import os
import shutil
import subprocess
import tomllib

from tests.unit.stubs import install_stub
from tests.workflows.support import ROOT, load

SCRIPT = ROOT / ".github" / "macos" / "limit.sh"
FOLDERS = ["tests/unit/limit", "tests/integration/hardening/limit"]
FIRST_WITH_WAITID = (3, 13)


def release(version: str) -> tuple:
    return tuple(int(part) for part in version.split("."))


def test_a_mac_runs_every_python_that_lacks_a_function_there():
    [job] = [job for job in load("tests.yml")["jobs"].values() if job["runs-on"].startswith("macos")]
    oldest = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["requires-python"].removeprefix(">=")
    major, minor = release(oldest)
    assert sorted(map(release, job["strategy"]["matrix"]["python"])) == [(major, number) for number in range(minor, FIRST_WITH_WAITID[1])]


def test_the_script_runs_the_tests_of_the_limit_and_passes_their_failure_on(tmp_path):
    machine = os.uname().machine
    python = install_stub(tmp_path / "cache" / "Python" / "3.11.9" / machine / "bin", "python3", "shell/tool.sh", {"log": tmp_path / "asked", "log_format": "args"})
    tested = install_stub(tmp_path / "limit-venv" / "bin", "python", "shell/tool.sh", {"log": tmp_path / "asked", "log_format": "args"})
    env = {"PATH": os.environ["PATH"], "RUNNER_TEMP": str(tmp_path), "RUNNER_TOOL_CACHE": str(tmp_path / "cache"), "PYTHON_VERSION": "3.11"}
    assert subprocess.run(["bash", SCRIPT], cwd=ROOT, env=env, check=False).returncode == 0
    asked = (tmp_path / "asked").read_text(encoding="utf-8")
    assert "--missing-need fail" in asked
    assert asked.split()[-len(FOLDERS):] == FOLDERS
    (tested.parent / "python.stub" / "exit").write_text("1", encoding="utf-8")
    assert subprocess.run(["bash", SCRIPT], cwd=ROOT, env=env, check=False).returncode != 0
    shutil.rmtree(python.parent)
    assert subprocess.run(["bash", SCRIPT], cwd=ROOT, env=env, check=False).returncode != 0
