import subprocess
from pathlib import Path

import pytest

from quality.cli import build_parser
from quality.online.network import Network
from quality.online.outcome import opened
from tests.service.support import TEXT_JOB, Harness, step_of
from tests.unit.stubs import install_stub

URL = "https://git.example.org/owner/repo"
WISHES = {"online": True, "args": ["--online"], "threads": "2 --online"}
JOBS = [{"kind": "url", "url": URL}, TEXT_JOB]


def scan_of(harness: Harness, job: dict) -> list:
    """
    Args:
        harness: The launcher on a fake container runtime.
        job: A submitted job.

    Returns:
        The arguments of the container that scans it.
    """
    harness.submit(1, job)
    harness.run()
    return next(call["argv"] for call in harness.runs() if step_of(call) == "scan")


def quality_arguments(folder: Path, scan: list) -> list:
    """
    Args:
        folder: Temporary directory.
        scan: See scan_of().

    Returns:
        What the command of that container hands to `quality`, read by
        running it with a `quality` that writes its arguments down.
    """
    log = folder / "quality.log"
    install_stub(folder, "quality", "shell/tool.sh", {"log": log, "log_format": "pwd"})
    command = [str(folder) if part == "/src/repo" else part for part in scan[scan.index("sh") :]]
    subprocess.run(command, env={"PATH": f"{folder}:/usr/bin:/bin"}, check=True)
    return log.read_text(encoding="utf-8").splitlines()[1:]


@pytest.mark.parametrize("wishes", [{}, WISHES])
@pytest.mark.parametrize("job", JOBS, ids=["url", "text"])
def test_hosted_scan_never_sends_a_request(tmp_path, job: dict, wishes: dict):
    scan = scan_of(Harness(tmp_path), {**job, **wishes})
    args = build_parser().parse_args(quality_arguments(tmp_path, scan))
    assert args.command == "check"
    assert not isinstance(opened(args.online, {}), Network)
    assert "--network=none" in scan
