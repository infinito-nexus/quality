import contextlib
import fcntl
import os
import select
import signal
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from quality import process
from quality.agent.scratch import sweep
from quality.limit.answer import Answer, decoded, lost, stopped
from quality.limit.board import BOARD

ENDING = (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)
CLEAN_UP_SECONDS = 2
FREEZE_SECONDS = 1
LOOK_SECONDS = 0.2
PAUSE_SECONDS = 0.005
CHUNK_BYTES = 1 << 20
FIRST_GROUP = 2


def guarded(work: Callable, lower: int | None, as_json: bool) -> Answer:
    """
    Args:
        work: Function without arguments that runs the check and returns its
            Answer. It runs in a child process, this one keeps the time.
        lower: The --check-seconds value, or None.
        as_json: Whether --json is given.

    Returns:
        Its answer, or that of a run that reached its limit or ended without
        one, none of whose processes is left.
    """
    BOARD.clear(lower)
    for stream in (sys.stdout, sys.stderr):
        stream.flush()
    signal.signal(signal.SIGCHLD, signal.SIG_DFL)
    reader, writer = os.pipe()
    life, held = os.pipe()
    mask = signal.pthread_sigmask(signal.SIG_BLOCK, ENDING)
    pid = os.fork()
    if pid == 0:
        os.close(reader)
        os.close(held)
        serve(work, writer, life, mask)
    os.close(writer)
    os.close(life)
    try:
        signal.pthread_sigmask(signal.SIG_SETMASK, mask)
        return followed(pid, reader, as_json)
    except BaseException:
        dismiss(pid)
        raise
    finally:
        os.close(reader)
        os.close(held)


def serve(work: Callable, writer: int, life: int, mask: set) -> None:
    """
    Args:
        work: As guarded() takes it.
        writer: The descriptor its answer goes to.
        life: A descriptor that ends when the parent does.
        mask: The signals blocked before the fork. This process never returns.
    """
    code = 1
    try:
        for signum in ENDING:
            if signal.getsignal(signum) is not signal.SIG_IGN:
                signal.signal(signum, ended)
        signal.pthread_sigmask(signal.SIG_SETMASK, mask)
        follow(life)
        with open(writer, "wb") as pipe:
            pipe.write(work().encoded())
        for stream in (sys.stdout, sys.stderr):
            stream.flush()
        code = 0
    finally:
        os._exit(code)


def ended(signum: int, _frame) -> None:
    """
    Args:
        signum: The signal that ends the check.
        _frame: The interrupted frame, unused.

    Raises:
        SystemExit: Always, once, after killing every running tool, so every
            finally block removes its folder.
    """
    for other in (*ENDING, signal.SIGIO):
        signal.signal(other, signal.SIG_IGN)
    process.stop_all()
    for number in children(os.getpid()):
        end_group(number)
    raise SystemExit(128 + signum)


def follow(life: int) -> None:
    """
    Args:
        life: As serve() takes it. The kernel sends this process SIGIO when
            it ends, which also reaches a step no other thread can run
            beside; one that ended before is noticed here.
    """
    signal.signal(signal.SIGIO, ended)
    fcntl.fcntl(life, fcntl.F_SETOWN, os.getpid())
    fcntl.fcntl(life, fcntl.F_SETFL, fcntl.fcntl(life, fcntl.F_GETFL) | os.O_ASYNC)
    if select.select([life], [], [], 0)[0]:
        signal.raise_signal(signal.SIGIO)


def followed(pid: int, reader: int, as_json: bool) -> Answer:
    data = collected(reader)
    if data is None:
        return stopped(BOARD.seconds(), stop(pid), as_json)
    exited = os.waitid(os.P_PID, pid, os.WEXITED | os.WNOWAIT)
    if exited.si_code == os.CLD_EXITED and exited.si_status == 0:
        os.waitpid(pid, 0)
        return decoded(data)
    stop(pid)
    return lost(None if exited.si_code == os.CLD_EXITED else exited.si_status)


def collected(reader: int) -> bytes | None:
    """
    Args:
        reader: The descriptor the child writes its answer to.

    Returns:
        All it wrote before it ended, or None at the limit.
    """
    chunks = []
    while (left := BOARD.left()) > 0:
        if select.select([reader], [], [], min(left, LOOK_SECONDS))[0]:
            chunk = os.read(reader, CHUNK_BYTES)
            if not chunk:
                return b"".join(chunks)
            chunks.append(chunk)
    return None


def dismiss(pid: int) -> None:
    try:
        send(pid, signal.SIGTERM)
        wait_for(pid, os.WEXITED, CLEAN_UP_SECONDS)
    finally:
        stop(pid)


def stop(pid: int) -> list:
    """
    Args:
        pid: The child, ended whole: a signal to this process waits until
            then, so none leaves it standing still.

    Returns:
        The steps that were open.
    """
    mask = signal.pthread_sigmask(signal.SIG_BLOCK, ENDING)
    try:
        return halted(pid)
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, mask)


def halted(pid: int) -> list:
    """
    Args:
        pid: The child. It stands still while its process groups are ended,
            so it opens no other one, then it is ended itself.

    Returns:
        The steps that were open.
    """
    send(pid, signal.SIGSTOP)
    wait_for(pid, os.WSTOPPED | os.WEXITED, FREEZE_SECONDS)
    steps, groups = BOARD.read()
    for number in groups:
        end_group(number)
    for number in children(pid):
        end_group(number)
        send(number, signal.SIGKILL)
    send(pid, signal.SIGKILL)
    with contextlib.suppress(ChildProcessError):
        os.waitpid(pid, 0)
    sweep(Path(tempfile.gettempdir()), "quality-")
    return steps


def end_group(number: int) -> None:
    if number >= FIRST_GROUP and number != os.getpgrp():
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(number, signal.SIGKILL)


def send(pid: int, signum: int) -> None:
    with contextlib.suppress(ProcessLookupError):
        os.kill(pid, signum)


def children(pid: int) -> list:
    """
    Args:
        pid: The child.

    Returns:
        The processes it started, one that has no group on the BOARD yet
        included, all of them while it stands still; none on a system that
        does not list them.
    """
    found = []
    for listed in Path(f"/proc/{pid}/task").glob("*/children"):
        with contextlib.suppress(OSError):
            found += [int(number) for number in listed.read_text(encoding="ascii").split()]
    return found


def wait_for(pid: int, events: int, seconds: float) -> None:
    """
    Args:
        pid: The child.
        events: What to wait for, as os.waitid() takes it. The child stays
            waitable.
        seconds: The longest to wait.
    """
    deadline = time.monotonic() + seconds
    with contextlib.suppress(ChildProcessError):
        while os.waitid(os.P_PID, pid, events | os.WNOHANG | os.WNOWAIT) is None and time.monotonic() < deadline:
            time.sleep(PAUSE_SECONDS)
