from __future__ import annotations

import contextlib
import ctypes
import os
import shutil
import stat
import tempfile
from io import FileIO
from pathlib import Path

from quality.agent import nofollow

MARKER = ".quality-scratch"
MARKER_MODE = 0o600
CONTENT = "work"
BOOT = Path("/proc/sys/kernel/random/boot_id")
SESSION = b"kern.bootsessionuuid"
SESSION_BYTES = 64
MACHINE = Path("/etc/machine-id")
UNTOLD = {"", "uninitialized"}


class Scratch:
    def __init__(self, prefix: str, parent: Path | None):
        """
        Args:
            prefix: The start of the folder's name.
            parent: The folder to create it in, None for the one the system
                keeps for temporary files. What killed processes left there
                under the same prefix is removed first.
        """
        home = Path(tempfile.gettempdir()) if parent is None else parent
        sweep(home, prefix)
        self.path = Path(tempfile.mkdtemp(prefix=prefix, dir=home)).resolve()
        self.folder = os.open(self.path, nofollow.DIRECTORY)
        try:
            os.mkdir(CONTENT, nofollow.DIRECTORY_MODE, dir_fd=self.folder)
            self.lock = marked(self.path.name, self.folder)
        except BaseException:
            discard(self.path, self.folder)
            os.close(self.folder)
            raise

    def __enter__(self) -> Path:
        """
        Returns:
            A new folder only this user can read. It is removed at the end,
            unless it was moved away.
        """
        return self.path / CONTENT

    def __exit__(self, *_exception) -> None:
        with contextlib.suppress(OSError):
            self.lock.close()
        discard(self.path, self.folder)
        os.close(self.folder)


def marked(name: str, folder: int) -> FileIO:
    """
    Args:
        name: The name of a new folder.
        folder: Its descriptor.

    Returns:
        The open file that marks it as a Scratch and holds its identity(),
        locked until it is closed or its process ends in any way. Where no
        file can be locked the folder gets no MARKER, so nobody takes it for
        one that was left.
    """
    draft = f"{MARKER}.new"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
    handle = open(os.open(draft, flags, MARKER_MODE, dir_fd=folder), "wb", buffering=0)
    with contextlib.suppress(OSError):
        if nofollow.try_lock(handle):
            handle.write(os.fsencode(" ".join(identity(name, folder))))
            os.rename(draft, MARKER, src_dir_fd=folder, dst_dir_fd=folder)
    return handle


def identity(name: str, folder: int) -> list[str]:
    """
    Args:
        name: The name of a folder.
        folder: Its descriptor.

    Returns:
        Its inode, which a copy made file by file does not share, the id of
        this start of the system, that of this machine, which no other one
        may share, and the folder's name. An id nobody tells is in UNTOLD.
    """
    return [str(os.fstat(folder).st_ino), told(BOOT) or session(), told(MACHINE), name]


def session() -> str:
    """
    Returns:
        The id macOS gives each start of the system, empty on a system
        without that call or that name.
    """
    call = getattr(ctypes.CDLL(None), "sysctlbyname", None)
    found = ctypes.create_string_buffer(SESSION_BYTES)
    size = ctypes.c_size_t(SESSION_BYTES)
    if call is None or call(SESSION, found, ctypes.byref(size), None, ctypes.c_size_t(0)) != 0:
        return ""
    return found.value.decode("ascii")


def told(path: Path) -> str:
    try:
        return path.read_text(encoding="ascii").strip()
    except OSError:
        return ""


def sweep(home: Path, prefix: str) -> None:
    """
    Args:
        home: A folder that holds Scratches.
        prefix: The start of their names. Those whose process was killed
            before it removed them are removed.
    """
    with contextlib.suppress(OSError):
        for path in home.iterdir():
            if path.name.startswith(prefix):
                with contextlib.suppress(OSError, ValueError):
                    reclaim(path)


def reclaim(path: Path) -> None:
    folder = os.open(path, nofollow.DIRECTORY)
    try:
        if is_left(path.name, folder):
            discard(path, folder)
    finally:
        os.close(folder)


def is_left(name: str, folder: int) -> bool:
    """
    Args:
        name: The name of a folder.
        folder: Its descriptor.

    Returns:
        Whether it is a Scratch of this user that no process holds any more
        and that is neither a copy nor renamed. A lock may tell nothing about
        the processes of another machine, so a folder made there stays, while
        a container shares the system start of its machine.

    Raises:
        OSError: It has no MARKER that is a regular file, or none can be locked.
        ValueError: The MARKER holds something else.
    """
    if os.fstat(folder).st_uid != os.getuid():
        return False
    with open(nofollow.open_in(folder, Path(MARKER), os.O_RDWR, 0), "rb") as handle:
        if not nofollow.try_lock(handle):
            return False
        inode, boot, machine, first_name = os.fsdecode(handle.read()).split(" ", 3)
    now = identity(name, folder)
    return [inode, first_name] == [now[0], now[3]] and bool({boot, machine} & {now[1], now[2]} - UNTOLD)


def discard(path: Path, folder: int) -> None:
    """
    Args:
        path: A Scratch nobody uses any more.
        folder: Its descriptor. The MARKER goes last, so what is still there
            when this is killed too, or cannot be removed yet, is left for
            the next process.
    """
    with contextlib.suppress(OSError):
        for name in os.listdir(folder):
            if name != MARKER:
                remove(name, folder)
        if os.listdir(folder) == [MARKER]:
            os.unlink(MARKER, dir_fd=folder)
        path.rmdir()


def remove(name: str, parent: int) -> None:
    """
    Args:
        name: A file, a link, which is not followed, or a folder of this
            user, which may hold read-only ones. What cannot be removed stays.
        parent: The descriptor of the folder it is in.
    """
    with contextlib.suppress(OSError, RecursionError):
        if not stat.S_ISDIR(os.stat(name, dir_fd=parent, follow_symlinks=False).st_mode):
            os.unlink(name, dir_fd=parent)
            return
        shutil.rmtree(name, ignore_errors=True, dir_fd=parent)
        writable(name, parent)
        shutil.rmtree(name, ignore_errors=True, dir_fd=parent)


def writable(tree: str | Path, parent: int | None) -> None:
    """
    Args:
        tree: A directory of this user, made writable to its owner in every
            directory level so it can be renamed into another parent or removed,
            also when it was copied from a read-only bundle. No link is followed.
        parent: The descriptor of the folder a relative name is in, None for
            a path.
    """
    for *_, folder in os.fwalk(tree, dir_fd=parent):
        os.fchmod(folder, stat.S_IMODE(os.fstat(folder).st_mode) | stat.S_IWUSR)
