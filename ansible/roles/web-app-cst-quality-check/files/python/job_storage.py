# nocheck: mirrored-unit-test (its tests live in this role's own repository under tests/service, which core cannot mirror); nocheck: clean.comment -- the marker before this one is core's lint directive
import contextlib
import errno
import os
import stat
import subprocess
import sys

LABEL = "quality-check.job"
CLEAN_ENV = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"}
DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def unmount(path):
    if os.path.ismount(path):
        subprocess.run(["umount", path], env=CLEAN_ENV, check=False)
    if os.path.isdir(path) and not os.path.islink(path):
        os.rmdir(path)


def discard(directory, name):
    """
    Args:
        directory: Directory a less trusted uid may have written to.
        name: Entry in it that goes, a directory of any depth included. One whose owner still adds to it can stay, which ends no run.
    """
    target = os.path.join(directory, name)
    if os.path.isdir(target) and not os.path.islink(target):
        removal = subprocess.run(["rm", "-rf", "--", target], env=CLEAN_ENV, stderr=subprocess.DEVNULL, check=False)
        if removal.returncode != 0:
            print(f"launcher: a directory in {os.path.basename(directory)} was not removed, the next run tries again", file=sys.stderr)
    elif os.path.lexists(target):
        os.unlink(target)


def open_beneath(root, names, flags):
    """
    Args:
        root: Directory a less trusted uid owns and writes to.
        names: Path of the file below root, as its names.
        flags: os.open flags for the file; O_NOFOLLOW and O_NONBLOCK are always added.

    Returns:
        A descriptor of a regular file with a single link, reached through directory descriptors without following a link.

    Raises:
        OSError: A name is a link or missing, or the file is no regular file with a single link.
    """
    directory = os.open(root, DIRECTORY_FLAGS)
    try:
        for name in names[:-1]:
            inner = os.open(name, DIRECTORY_FLAGS, dir_fd=directory)
            os.close(directory)
            directory = inner
        handle = os.open(names[-1], flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o644, dir_fd=directory)
    finally:
        os.close(directory)
    status = os.fstat(handle)
    if not stat.S_ISREG(status.st_mode) or status.st_nlink != 1:
        os.close(handle)
        raise OSError(errno.EPERM, f"{names[-1]} is no regular file with a single link")
    return handle


def read_beneath(root, names, limit):
    """
    Args:
        root: Directory a less trusted uid owns and writes to.
        names: Path of the file below root, as its names.
        limit: Most bytes the file may hold.

    Returns:
        The file's bytes, or None when a name does not exist.

    Raises:
        OSError: open_beneath refuses the file, or it holds more than limit bytes.
    """
    try:
        handle = open_beneath(root, names, os.O_RDONLY)
    except FileNotFoundError:
        return None
    with os.fdopen(handle, "rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise OSError(errno.EFBIG, f"{names[-1]} holds more than {limit} bytes")
    return data


def touch_beneath(root, name):
    """
    Args:
        root: Directory a less trusted uid owns and writes to.
        name: File directly below root.

    Returns:
        True once the file is a regular file with a single link and a fresh modification time, False when open_beneath refuses it.
    """
    try:
        handle = open_beneath(root, (name,), os.O_WRONLY | os.O_CREAT)
    except OSError:
        return False
    try:
        os.utime(handle)
    finally:
        os.close(handle)
    return True


def make_entry(directory, name):
    """
    Args:
        directory: The launcher's directory of claimed jobs.
        name: Job file that becomes the empty ledger entry of its report: a submission in it goes, and anything but a regular file with a single link is replaced by an empty one, as far as there is room.
    """
    try:
        handle = open_beneath(directory, (name,), os.O_WRONLY)
    except OSError:
        discard(directory, name)
        touch_beneath(directory, name)
        return
    try:
        os.ftruncate(handle, 0)
    finally:
        os.close(handle)


def regular_mtime(path):
    """
    Returns:
        The modification time of path when it is a regular file itself, not a link, else None.
    """
    with contextlib.suppress(FileNotFoundError):
        status = os.lstat(path)
        if stat.S_ISREG(status.st_mode):
            return status.st_mtime
    return None


class JobStorage:
    def __init__(self, launcher, job_id, tier):
        self.launcher, self.job_id, self.tier = launcher, job_id, tier
        self.mode = launcher.config["job_storage"]
        self.volume = f"quality-check-job-{job_id}"
        self.mountpoint = os.path.join(launcher.config["jobs_dir"], job_id)

    def __enter__(self):
        limits = self.launcher.limits
        if self.mode == "volume":
            self.launcher.cli("volume", "create", f"--label={LABEL}={self.job_id}", self.volume, timeout=60)
            return self
        os.mkdir(self.mountpoint, 0o700)
        options = f"size={limits['repo_bytes'][self.tier]},nr_inodes={limits['inodes']},uid=65534,gid=65534,mode=0700,nosuid,nodev,noexec"
        subprocess.run(["mount", "-t", "tmpfs", "-o", options, "tmpfs", self.mountpoint], env=CLEAN_ENV, check=True)
        return self

    def __exit__(self, *_exception):
        if self.mode == "volume":
            self.launcher.cli("volume", "rm", "-f", self.volume, timeout=120)
            return
        unmount(self.mountpoint)

    def mount_flag(self, readonly):
        source = f"volume,source={self.volume}" if self.mode == "volume" else f"bind,source={self.mountpoint}"
        return f"--mount=type={source},target=/src{',readonly' if readonly else ''}"

    def full(self):
        if self.mode == "volume":
            return False
        usage = os.statvfs(self.mountpoint)
        return usage.f_bavail * usage.f_frsize < 1024 * 1024 or usage.f_favail < 16
