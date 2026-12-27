import contextlib
import hashlib
import json
import os
import stat
from dataclasses import dataclass
from pathlib import Path

from quality import QualityError
from quality.agent import nofollow
from quality.db import guard_cache
from quality.dbhome import cache_home, within

FOLDER = "scancode"
ENTRY_MODE = 0o600
ENTRY_LIMIT = 1 << 26
DISK_BLOCK = 512
SHAPE = {"file", "rules"}


def place(wanted: bool, environ: dict, repository: str) -> Path | None:
    """
    Args:
        wanted: False under --no-scan-store.
        environ: The caller's environment, which alone names the folder.
        repository: Root of the checked repository.

    Returns:
        $XDG_CACHE_HOME/quality/scancode, or None when the run goes without
        it, no absolute home is given, or the way to the folder leads
        through the checked repository, by name or by a link.
    """
    home = cache_home(environ)
    if not wanted or home is None:
        return None
    folder = home / FOLDER
    return None if within(folder, repository) else folder


def opened(folder: Path | None, most: int):
    """
    Args:
        folder: The result of place().
        most: Bytes the store may take on disk.

    Returns:
        The Answers in that folder, made when it is missing, or None without
        a folder, where it cannot be made, and where it or the one above is a
        link, belongs to another user or is writable by others.
    """
    if folder is None:
        return None
    try:
        guard_cache(folder.parent)
        guard_cache(folder)
    except (OSError, QualityError):
        return None
    return Answers(folder, most)


def sealed(key: str, body: str) -> str:
    """
    Args:
        key: Name of an entry.
        body: Its text.

    Returns:
        The digest over both, so a damaged entry and one moved to another
        name both miss it.
    """
    return hashlib.sha256(f"{key}\n{body}".encode()).hexdigest()


def own_text(handle) -> str:
    """
    Args:
        handle: An open entry.

    Returns:
        Its text, empty when it belongs to another user. An own one becomes
        the youngest of the store, where that can be written.
    """
    if os.fstat(handle.fileno()).st_uid != os.getuid():
        return ""
    with contextlib.suppress(OSError):
        os.utime(handle.fileno())
    return handle.read(ENTRY_LIMIT).decode("utf-8", errors="replace")


def by_age(root: Path) -> list:
    """
    Args:
        root: The folder of a store.

    Returns:
        (last use, bytes on disk, path) of each file in it, oldest first,
        with what a killed run left half written.
    """
    found = []
    with os.scandir(root) as entries:
        for entry in entries:
            with contextlib.suppress(OSError):
                info = entry.stat(follow_symlinks=False)
                if not stat.S_ISDIR(info.st_mode):
                    found.append((info.st_mtime_ns, max(info.st_size, info.st_blocks * DISK_BLOCK), Path(entry.path)))
    return sorted(found)


@dataclass(frozen=True)
class Answers:
    """
    Args:
        root: A folder only this user can write.
        most: Bytes its files may take on disk; trim() removes the ones
            nobody used for the longest time until the rest fits.
    """

    root: Path
    most: int

    def read(self, key: str) -> dict | None:
        """
        Args:
            key: Name of an entry.

        Returns:
            What write() was given for it, or None when there is no whole and
            unchanged entry of this user and of SHAPE under that name.
        """
        try:
            with open(nofollow.open_below(self.root, self.root / key, os.O_RDONLY, 0), "rb") as handle:
                seal, _, body = own_text(handle).partition("\n")
        except OSError:
            return None
        answer = json.loads(body) if seal == sealed(key, body) else None
        return answer if isinstance(answer, dict) and answer.keys() == SHAPE else None

    def write(self, key: str, answer: dict) -> None:
        """
        Args:
            key: Name of the entry.
            answer: What read() is to return. It takes its place in one step;
                where it cannot be written there is none.
        """
        body = json.dumps(answer, sort_keys=True)
        with contextlib.suppress(OSError):
            nofollow.replace(self.root, self.root / key, f"{sealed(key, body)}\n{body}", ENTRY_MODE)

    def trim(self) -> None:
        with contextlib.suppress(OSError):
            entries = by_age(self.root)
            surplus = sum(size for _, size, _ in entries) - self.most
            for _, size, path in entries:
                if surplus <= 0:
                    break
                with contextlib.suppress(OSError):
                    nofollow.unlink(self.root, path)
                surplus -= size
