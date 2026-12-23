"""
Args:
    --repo, --base, --json, --no-cache: the scan security.py is called for.

Returns:
    On stdout the document `report.json` beside this script holds, with the
    exit code it names under `exit`, as security.py prints its report.
"""

import json
import sys
from pathlib import Path

report = json.loads(Path(__file__).with_name("report.json").read_text(encoding="utf-8"))
code = report.pop("exit")
print(json.dumps(report))
sys.exit(code)
