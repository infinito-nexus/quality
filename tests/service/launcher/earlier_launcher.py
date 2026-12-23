import os
import time

from tests.service.support import load_launcher

launcher = load_launcher()


def start_v1_5(state, retention_hours):
    """
    Args:
        state: State directory a later launcher worked on, treated as the start of v1.5.0, the last release without a ledger, treats it: claimed/ is emptied, markers and partial reports go, and old reports are deleted.
        retention_hours: Age after which a report is deleted.
    """
    for name in os.listdir(state / "claimed"):
        launcher.discard(state / "claimed", name)
    cutoff = time.time() - retention_hours * 3600
    for entry in os.scandir(state / "reports"):
        if entry.name.endswith(".running") or entry.name.startswith(".") or entry.stat().st_mtime < cutoff:
            os.unlink(entry.path)
