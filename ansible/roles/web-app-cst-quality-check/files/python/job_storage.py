# nocheck: mirrored-unit-test (its tests live in this role's own repository under tests/service, which core cannot mirror); nocheck: clean.comment -- the marker before this one is core's lint directive
import contextlib
import errno
import os
import stat
import subprocess
import sys
import time

LABEL = "quality-check.job"
CLEAN_ENV = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"}
BUNDLE_DIR, STAMP = "/db/bundle", ".updated"
FIRST_DOWNLOAD = "quality-check-first-database"
POLL_SECONDS = 5
TIMEOUT_EXIT = 124
SAID_LINES, SAID_CHARS = 10, 600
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


def said(output):
    """
    Args:
        output: What a container printed.

    Returns:
        Its last lines in one, at most SAID_CHARS of them and without control characters.
    """
    lines = [" ".join("".join(char if char.isprintable() else " " for char in line).split()) for line in output.splitlines()]
    return " | ".join([line for line in lines if line][-SAID_LINES:])[-SAID_CHARS:]


class Database:
    def __init__(self, launcher):
        self.launcher, self.config, self.seconds = launcher, launcher.config["database"], launcher.limits["timeouts"]

    def age(self):
        modified = regular_mtime(os.path.join(self.config["dir"], STAMP))
        return None if modified is None else time.time() - modified

    def refusal(self):
        """
        Returns:
            Why no job can be scanned with it, else None.
        """
        age = self.age()
        if self.config["update_hours"] is None or (age is not None and age <= self.config["max_age_hours"] * 3600):
            return None
        return "no database yet" if age is None else "database too old"

    def update(self):
        """
        Returns:
            False when a download failed. A first one that runs out of time or still runs counts as none: the next run goes on with it.
        """
        age = self.age()
        if self.config["update_hours"] is None or (age is not None and age < self.config["update_hours"] * 3600):
            return True
        if age is None:
            return self.first()
        name = "quality-check-database"
        result = subprocess.run([*self.launcher.sandbox(name, self.launcher.config["fetch"]["network"]), *self.command("database")], env=CLEAN_ENV, capture_output=True, text=True, errors="replace", check=False)
        return self.ended(result.returncode, result.stdout + result.stderr)

    def command(self, limit):
        fetch = self.launcher.config["fetch"]
        mounts = [f"--env=https_proxy={fetch['proxy']}", f"--mount=type=bind,source={self.config['dir']},target=/db"]
        return [*mounts, self.launcher.config["images"]["scan"], "timeout", str(self.seconds[limit]), "quality", "db", "update", "--db", BUNDLE_DIR]

    def ended(self, code, output):
        if code == 0:
            return touch_beneath(self.config["dir"], STAMP)
        print(f"launcher: the database download ended with exit {code}, check that the egress proxy runs and lets it through; the next run tries again. It said: {said(output)}", file=sys.stderr)
        return False

    def first(self):
        """
        Returns:
            As update(). The first download runs in a container of its own, which outlives this run for as long as its limit allows. The run that starts it waits for it no longer than for a later update, and answers new jobs meanwhile.
        """
        running = self.state()
        if running is None:
            started = self.launcher.cli("run", "--detach", *self.launcher.confinement(FIRST_DOWNLOAD, self.launcher.config["fetch"]["network"]), *self.command("first_database"), timeout=120)
            if started.returncode != 0:
                self.launcher.remove(FIRST_DOWNLOAD)
                return self.ended(started.returncode, started.stderr)
            running = self.waited(time.monotonic() + self.seconds["database"])
        if running[0] in ("created", "running"):
            print(f"launcher: no database yet, its first download goes on; read how far it is with `container logs {FIRST_DOWNLOAD}`", file=sys.stderr)
            return True
        return self.first_ended(int(running[1]))

    def waited(self, deadline):
        while True:
            running = self.state()
            if running is None:
                return ("removed", "1")
            if running[0] not in ("created", "running") or time.monotonic() >= deadline:
                return running
            if self.launcher.waiting():
                self.launcher.serve()
            time.sleep(POLL_SECONDS)

    def state(self):
        shown = self.launcher.cli("inspect", "--type", "container", "--format", "{{.State.Status}} {{.State.ExitCode}}", FIRST_DOWNLOAD, timeout=60)
        return tuple(shown.stdout.split()) if shown.returncode == 0 else None

    def first_ended(self, code):
        printed = self.launcher.cli("logs", "--tail", str(SAID_LINES), FIRST_DOWNLOAD, timeout=60)
        self.launcher.remove(FIRST_DOWNLOAD)
        if self.ended(code, printed.stdout + printed.stderr):
            return True
        if code == TIMEOUT_EXIT:
            print(f"launcher: no database yet, its first download ran out of its {self.seconds['first_database']} s; set a higher limits.timeouts.first_database when that happens again", file=sys.stderr)
        return code == TIMEOUT_EXIT
