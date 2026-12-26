import re
import resource
import sys
import threading
import time
from pathlib import Path

from quality import process
from quality.adapters.builtin import BUILTINS
from quality.cli import main

PIDFILE, *ARGUMENTS = sys.argv[1:]
CPU_SECONDS = 30
FAMILY = 'sleep 60 & echo $! $$ > "$1"; exec sleep 60'
ENDLESS = "a" * 60 + "b"


def held(item, _snapshot) -> list:
    """
    Args:
        item: A bound rule with its files. At a file whose name starts with
            `held` one single step never ends, a tool running beside it when
            PIDFILE is no `-`.
        _snapshot: Unused.

    Returns:
        No finding.
    """
    for path in item.files:
        if path.startswith("held"):
            if PIDFILE != "-":
                tool = (["sh", "-c", FAMILY, "sh", PIDFILE], "/", {"PATH": "/usr/bin:/bin"}, 60)
                threading.Thread(target=process.run, args=tool, daemon=True).start()
                while not Path(PIDFILE).is_file() or not Path(PIDFILE).read_text(encoding="ascii").strip():
                    time.sleep(0.01)
            re.match("(a+)+$", ENDLESS)
    return []


BUILTINS["file-lines"] = held
resource.setrlimit(resource.RLIMIT_CPU, (CPU_SECONDS, CPU_SECONDS))
sys.exit(main(ARGUMENTS))
