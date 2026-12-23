import json
import os
import secrets

import launcher


class SpoolFull(Exception):
    pass


class Spool:
    def __init__(self, settings):
        self.spool = os.path.join(settings["state_dir"], "spool")
        self.reports = os.path.join(settings["state_dir"], "reports")

    def queued(self, tier):
        return launcher.queued(self.spool, tier)

    def submit(self, tier, job, principal):
        """
        Args:
            tier: member, registered or anonymous.
            job: The job as parse_job of the launcher reads it.
            principal: The submitter as access.principal names it, whose share the report takes.

        Returns:
            The new job id, which is also the report link.
        """
        job_id = secrets.token_hex(16)
        temporary = os.path.join(self.spool, f".{job_id}.tmp")
        try:
            handle = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                json.dump(job, stream)
            os.rename(temporary, os.path.join(self.spool, launcher.job_file_name(tier, job_id, principal)))
        except OSError as error:
            if os.path.lexists(temporary):
                os.unlink(temporary)
            raise SpoolFull from error
        return job_id

    def stored(self, job_id):
        """
        Args:
            job_id: Id from the report link.

        Returns:
            The size in bytes of the report file for the id, without reading it, or None when there is none.
        """
        if not launcher.JOB_ID.match(job_id):
            return None
        try:
            return os.stat(os.path.join(self.reports, f"{job_id}.json")).st_size
        except FileNotFoundError:
            return None

    def stamp(self, job_id):
        """
        Args:
            job_id: Id from the report link.

        Returns:
            (inode, mtime in ns, size) of the report file, which changes whenever the stored report does, or None when there is none.
        """
        if not launcher.JOB_ID.match(job_id):
            return None
        try:
            info = os.stat(os.path.join(self.reports, f"{job_id}.json"))
        except FileNotFoundError:
            return None
        return info.st_ino, info.st_mtime_ns, info.st_size

    def status(self, job_id):
        """
        Args:
            job_id: Id from the report link.

        Returns:
            ("report", document), a failed document for an empty report file, ("queued", None) while the job
            waits in the spool, ("running", None) once the launcher holds it, or (None, None) for an unknown id.
        """
        if not launcher.JOB_ID.match(job_id):
            return None, None
        try:
            with open(os.path.join(self.reports, f"{job_id}.json"), encoding="utf-8") as handle:
                return "report", json.load(handle)
        except FileNotFoundError:
            pass
        except ValueError:
            return "report", launcher.failed("not checked")
        if any(launcher.job_id_of(name) == job_id for name in os.listdir(self.spool)):
            return "queued", None
        if os.path.exists(os.path.join(self.reports, f"{job_id}.running")):
            return "running", None
        return None, None
