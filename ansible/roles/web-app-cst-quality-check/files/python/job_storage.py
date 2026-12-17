# nocheck: mirrored-unit-test (its tests live in this role's own repository under tests/service, which core cannot mirror); nocheck: clean.comment -- the marker before this one is core's lint directive
import os
import subprocess

LABEL = "quality-check.job"
CLEAN_ENV = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"}


def unmount(path):
    if os.path.ismount(path):
        subprocess.run(["umount", path], env=CLEAN_ENV, check=False)
    if os.path.isdir(path) and not os.path.islink(path):
        os.rmdir(path)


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
