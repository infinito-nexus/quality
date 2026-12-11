import os
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

import quality

SCRIPT = textwrap.dedent(
    """
    import shutil, sys, tempfile
    from concurrent.futures import ThreadPoolExecutor
    from pathlib import Path
    from quality import cli, process

    TOOL = (["sh", "-c", 'echo $$ > "$1"; exec sleep 60', "sh", sys.argv[2]], sys.argv[1], {"PATH": "/usr/bin:/bin"}, 60)

    def body(args):
        scratch = Path(tempfile.mkdtemp(prefix="quality-", dir=sys.argv[1]))
        try:
            if sys.argv[3] == "worker":
                with ThreadPoolExecutor(1) as pool:
                    pool.submit(process.run, *TOOL).result()
            else:
                process.run(*TOOL)
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        return 0

    cli.execute = body
    sys.exit(cli.main(["check", "--staged"]))
    """
)


def tool_pid(pidfile: Path) -> int:
    deadline = time.monotonic() + 30
    while True:
        text = pidfile.read_text(encoding="utf-8") if pidfile.exists() else ""
        if text.strip():
            return int(text)
        assert time.monotonic() < deadline, "the tool never started"
        time.sleep(0.05)


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@pytest.mark.parametrize("thread", ["main", "worker"])
def test_a_terminated_check_removes_its_temp_dir_and_kills_its_tool(tmp_path, thread):
    work, pidfile = tmp_path / "work", tmp_path / "with space" / "tool.pid"
    work.mkdir()
    pidfile.parent.mkdir()
    env = {"PATH": "/usr/bin:/bin", "PYTHONPATH": str(Path(quality.__file__).parents[1])}
    check = subprocess.Popen([sys.executable, "-c", SCRIPT, str(work), str(pidfile), thread], env=env)
    pid = tool_pid(pidfile)
    try:
        check.send_signal(signal.SIGTERM)
        assert check.wait(timeout=30) == 128 + signal.SIGTERM
        assert list(work.iterdir()) == []
        assert not alive(pid)
    finally:
        if alive(pid):
            os.kill(pid, signal.SIGKILL)
        if check.poll() is None:
            check.kill()
