import os
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import quality

SCRIPT = textwrap.dedent(
    """
    import shutil, sys, tempfile
    from pathlib import Path
    from quality import cli, process

    def body(args):
        scratch = Path(tempfile.mkdtemp(prefix="quality-", dir=sys.argv[1]))
        try:
            process.run(["sh", "-c", f"echo $$ > {sys.argv[2]}; exec sleep 60"], sys.argv[1], {"PATH": "/usr/bin:/bin"}, 60)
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


def test_a_terminated_check_removes_its_temp_dir_and_kills_its_tool(tmp_path):
    work, pidfile = tmp_path / "work", tmp_path / "tool.pid"
    work.mkdir()
    env = {"PATH": "/usr/bin:/bin", "PYTHONPATH": str(Path(quality.__file__).parents[1])}
    check = subprocess.Popen([sys.executable, "-c", SCRIPT, str(work), str(pidfile)], env=env)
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
