#!/usr/bin/env -S python -E
"""A medusa that scans Python files alone and reports, for every line holding
the marker of an entry of replay.json beside it, that entry's finding."""

import json
import sys
from pathlib import Path

target, out = Path(sys.argv[2]), Path(sys.argv[sys.argv.index("-o") + 1])
marks = json.loads(Path(__file__).with_name("replay.json").read_text(encoding="utf-8"))
texts = {path: path.read_text(encoding="utf-8") for path in sorted(target.rglob("*.py"))}
findings = [
    {"file": str(path), "line": number, **finding}
    for path, text in texts.items()
    for number, line in enumerate(text.split("\n"), 1)
    for marker, finding in marks
    if marker in line
]
counts = {"files_scanned": len(texts), "lines_scanned": sum(text.count("\n") + 1 for text in texts.values())}
out.mkdir(parents=True)
report = json.dumps({"findings": findings, "scan_summary": counts})
(out / "medusa-scan-20261222-120000.json").write_text(report, encoding="utf-8")
