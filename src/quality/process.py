import contextlib
import os
import resource
import signal
import subprocess
import tempfile
import threading
from dataclasses import dataclass

from quality import QualityError
from quality.limit.board import BOARD

RUNNING = set()
STOPPING = threading.Event()


class Unfinished(QualityError):
    pass


class ToolTimeout(Unfinished):
    pass


@dataclass(frozen=True, repr=False)
class Completed:
    code: int
    stdout: bytes
    stderr: bytes


def kill_group(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        return


def abandon(proc: subprocess.Popen) -> None:
    kill_group(proc)
    for stream in (proc.stdin, proc.stdout, proc.stderr):
        if stream is not None:
            stream.close()
    proc.wait()


def stop_all() -> None:
    STOPPING.set()
    for proc in list(RUNNING):
        kill_group(proc)


@contextlib.contextmanager
def tracked(proc: subprocess.Popen, name: str):
    """
    Args:
        proc: A leader of a process group of its own, which stop_all() and
            the limit of the run end inside the block.
        name: Its program.
    """
    RUNNING.add(proc)
    try:
        with BOARD.group(proc.pid, name):
            if STOPPING.is_set():
                kill_group(proc)
            yield
    finally:
        RUNNING.discard(proc)


def started(argv: list, cwd: str, env: dict, streams: tuple) -> subprocess.Popen:
    """
    Args:
        argv: Program and arguments, never passed through a shell.
        cwd: Working directory.
        env: Complete environment.
        streams: Its stdin, stdout and stderr, each as Popen takes it.

    Returns:
        The running process, leader of a group of its own.

    Raises:
        QualityError: The process could not start.
    """
    stdin, stdout, stderr = streams
    try:
        return subprocess.Popen(argv, cwd=cwd, env=env, stdin=stdin, stdout=stdout, stderr=stderr, start_new_session=True)
    except OSError as error:
        raise QualityError(f"{os.path.basename(argv[0])} could not start: {error.strerror}") from None


def finished(proc: subprocess.Popen, name: str, timeout: float, stdin: bytes | None) -> Completed:
    """
    Args:
        proc: A process of started().
        name: Its name in an error.
        timeout: Seconds before the whole process group is killed.
        stdin: Bytes fed to the process, or None for an empty stdin.

    Returns:
        The exit code and the captured streams.

    Raises:
        ToolTimeout: The process ran past its timeout and was killed.
        Unfinished: The process died from a signal.
    """
    with tracked(proc, name):
        try:
            stdout, stderr = proc.communicate(stdin, timeout=timeout)
        except subprocess.TimeoutExpired:
            abandon(proc)
            raise ToolTimeout(f"{name} exceeded its timeout of {timeout} s and was killed") from None
        except BaseException:
            abandon(proc)
            raise
    if proc.returncode < 0:
        raise Unfinished(f"{name} was killed by signal {-proc.returncode}")
    return Completed(proc.returncode, stdout, stderr)


def run(argv: list, cwd: str, env: dict, timeout: float, stdin: bytes | None = None) -> Completed:
    """
    Args:
        argv: Program and arguments, never passed through a shell.
        cwd: Working directory.
        env: Complete environment.
        timeout: Seconds before the whole process group is killed.
        stdin: Bytes fed to the process, or None for an empty stdin.

    Returns:
        The exit code and both captured streams.

    Raises:
        ToolTimeout: The process ran past its timeout and was killed.
        QualityError: The process could not start or died from a signal.
    """
    fed = subprocess.DEVNULL if stdin is None else subprocess.PIPE
    proc = started(argv, cwd, env, (fed, subprocess.PIPE, subprocess.PIPE))
    return finished(proc, os.path.basename(argv[0]), timeout, stdin)


def bound(proc: subprocess.Popen, limits: dict) -> None:
    """
    Args:
        proc: A process of started(), abandoned when a limit cannot be set.
        limits: As run_bounded() takes them; a lower one of our own stays.
    """
    try:
        for kind, most in limits.items():
            held = resource.getrlimit(kind)[1]
            allowed = most if held == resource.RLIM_INFINITY else min(most, held)
            resource.prlimit(proc.pid, kind, (allowed, allowed))
    except BaseException:
        abandon(proc)
        raise


def run_bounded(argv: list, cwd: str, env: dict, timeout: float, limits: dict) -> Completed:
    """
    Args:
        argv, cwd, env, timeout: As run() takes them.
        limits: Resource of the `resource` module to the most the process may
            take of it. RLIMIT_FSIZE bounds its output, which goes to a file.

    Returns:
        The exit code and both captured streams.

    Raises:
        Unfinished: The process ran past its timeout or died from a signal,
            which ends one that takes more than its limits.
        QualityError: The process could not start.
    """
    with tempfile.TemporaryFile(dir=cwd) as output:
        proc = started(argv, cwd, env, (subprocess.DEVNULL, output, subprocess.PIPE))
        bound(proc, limits)
        done = finished(proc, os.path.basename(argv[0]), timeout, None)
        output.seek(0)
        return Completed(done.code, output.read(), done.stderr)
