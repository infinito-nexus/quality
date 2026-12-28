"""
Args:
    --repo, --base, --json, --no-cache: the scan security.py is called for.

Returns:
    On stdout the document `report.json` beside this script holds, with the
    exit code it names under `exit`, as security.py prints its report.
    Before that, HEAD of each repository under `moves` points at the commit
    beside it, as when somebody works there while the scan runs.
"""

import json
import subprocess
import sys
from pathlib import Path

report = json.loads(Path(__file__).with_name("report.json").read_text(encoding="utf-8"))
code = report.pop("exit")
for repo, commit in report.pop("moves"):
    subprocess.run(["git", "update-ref", "HEAD", commit], cwd=repo, check=True)
print(json.dumps(report))
sys.exit(code)
