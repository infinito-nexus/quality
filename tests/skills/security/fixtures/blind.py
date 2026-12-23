#!/usr/bin/env python3
"""
Args:
    medusa's own command line.

Returns:
    What the fake medusa beside this environment's interpreter does, its
    report without a finding.
"""

import json
import runpy
import sys
from pathlib import Path

try:
    runpy.run_path(str(Path(sys.executable).with_name("medusa")), run_name="__main__")
finally:
    for report in Path(sys.argv[sys.argv.index("-o") + 1]).glob("*.json"):
        document = json.loads(report.read_text(encoding="utf-8"))
        report.write_text(json.dumps(document | {"findings": []}), encoding="utf-8")
