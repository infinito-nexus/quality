import contextlib
import fcntl
import math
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


class Child:
    """
    Attributes:
        pid: Its process id, nobody else's as long as code is None.
        code: None until it is known to have ended, then its exit code or
            the negative number of the signal that ended it.
    """

    def __init__(self, pid: int) -> None:
        self.pid = pid
        self.code = None

    def send(self, signum: int) -> None:
        if self.code is None:
            os.kill(self.pid, signum)

    def changed(self, options: int) -> bool:
        """
        Args:
            options: What to look for beside its end, as os.waitpid() takes it.

        Returns:
            Whether it ended or changed that way. A signal waits until code
            is noted.
        """
        if self.code is not None:
            return True
        mask = signal.pthread_sigmask(signal.SIG_BLOCK, ENDING)
        try:
            number, status = os.waitpid(self.pid, options | os.WNOHANG)
            if number and not os.WIFSTOPPED(status):
                self.code = os.waitstatus_to_exitcode(status)
            return number != 0
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, mask)

    def wait_for(self, options: int, seconds: float) -> None:
        """
        Args:
            options: As changed() takes it.
            seconds: The longest to wait.
        """
        deadline = time.monotonic() + seconds
        while not self.changed(options) and time.monotonic() < deadline:
            time.sleep(PAUSE_SECONDS)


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
    child = Child(pid)
    os.close(writer)
    os.close(life)
    try:
        signal.pthread_sigmask(signal.SIG_SETMASK, mask)
        return followed(child, reader, as_json)
    except BaseException:
        dismiss(child)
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
    signal.pthread_sigmask(signal.SIG_UNBLOCK, (signal.SIGIO,))
    fcntl.fcntl(life, fcntl.F_SETOWN, os.getpid())
    fcntl.fcntl(life, fcntl.F_SETFL, fcntl.fcntl(life, fcntl.F_GETFL) | os.O_ASYNC)
    if select.select([life], [], [], 0)[0]:
        signal.raise_signal(signal.SIGIO)


def followed(child: Child, reader: int, as_json: bool) -> Answer:
    data = collected(reader)
    if data is None:
        return stopped(BOARD.seconds(), stop(child), as_json)
    child.wait_for(0, max(CLEAN_UP_SECONDS, min(BOARD.left(), BOARD.seconds())))
    if child.code is None:
        return stopped(BOARD.seconds(), stop(child), as_json)
    if child.code == 0:
        return decoded(data)
    stop(child)
    return lost(-child.code if child.code < 0 else None)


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


def dismiss(child: Child) -> None:
    try:
        child.send(signal.SIGTERM)
        child.wait_for(0, CLEAN_UP_SECONDS)
    finally:
        stop(child)


def stop(child: Child) -> list:
    """
    Args:
        child: The child, ended whole: a signal to this process waits until
            then, so none leaves it standing still.

    Returns:
        The steps that were open.
    """
    mask = signal.pthread_sigmask(signal.SIG_BLOCK, ENDING)
    try:
        return halted(child)
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, mask)


def halted(child: Child) -> list:
    """
    Args:
        child: The child. It stands still while its process groups are ended,
            so it opens no other one, then it is ended itself.

    Returns:
        The steps that were open.
    """
    child.send(signal.SIGSTOP)
    child.wait_for(os.WUNTRACED, FREEZE_SECONDS)
    steps, groups = BOARD.read()
    for number in groups:
        end_group(number)
    for number in children(child.pid) if child.code is None else ():
        end_group(number)
        with contextlib.suppress(ProcessLookupError):
            os.kill(number, signal.SIGKILL)
    child.send(signal.SIGKILL)
    child.wait_for(0, math.inf)
    sweep(Path(tempfile.gettempdir()), "quality-")
    return steps


def end_group(number: int) -> None:
    if number >= FIRST_GROUP and number != os.getpgrp():
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(number, signal.SIGKILL)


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
