#!/usr/bin/env kvb-quality-python
"""
Args:
    <fd>: inherited descriptor the report is written to; the command does not inherit it.
    <command...>: the command, spawned from this small process: Linux carries the
        peak RSS of the process that execs into the command's own, so a command
        started straight from a large caller reports at least the caller's RSS.

Outputs:
    On <fd> one JSON object: `status` (wait status), `cpu` (user plus system seconds
    of the command and its waited-for children), `maxrss` (ru_maxrss) and `wall`
    (seconds from spawn to exit); or `error` when the command cannot start.
"""

from __future__ import annotations

import json
import os
import signal
import sys
import time

PYTHON_IGNORED = (signal.SIGPIPE, signal.SIGXFSZ)


def main(argv: list[str]) -> int:
    fd = int(argv[0])
    os.set_inheritable(fd, False)
    started = time.perf_counter()
    try:
        pid = os.posix_spawnp(argv[1], argv[1:], os.environ, setsigdef=PYTHON_IGNORED)
    except OSError as error:
        report: dict[str, object] = {"error": str(error)}
    else:
        _, status, usage = os.wait4(pid, 0)
        report = {
            "status": status,
            "cpu": usage.ru_utime + usage.ru_stime,
            "maxrss": usage.ru_maxrss,
            "wall": time.perf_counter() - started,
        }
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        json.dump(report, out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
