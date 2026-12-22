#!/usr/bin/env python3
import json
import sys
from pathlib import Path

data = Path(f"{sys.argv[0]}.stub")
args = sys.argv[1:]
Path((data / "log").read_text(encoding="utf-8")).write_text(json.dumps(args), encoding="utf-8")
report = (data / "report").read_text(encoding="utf-8")
Path(args[args.index("--output") + 1], "jscpd-report.json").write_text(report, encoding="utf-8")
