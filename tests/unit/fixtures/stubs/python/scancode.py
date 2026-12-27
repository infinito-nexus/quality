#!/usr/bin/env python3
import json
import sys
from pathlib import Path

DATA = Path(f"{sys.argv[0]}.stub")
RULE = {"identifier": "gpl.RULE", "is_license_text": False, "is_license_notice": True}
HOLDER = "HOLDER "


def seconds(lines: list) -> float:
    return next((float(line.split()[1]) for line in lines if line.startswith("SECONDS ")), 0.1)


def detections(path: str, lines: list) -> list:
    """
    Args:
        path: The staged file, with its input folder.
        lines: Its lines; GPL is a licence notice and ELSEWHERE one that
            scancode found in another file.

    Returns:
        What scancode reports as its license_detections.
    """
    sources = {"GPL": path, "ELSEWHERE": "in/other/file"}
    return [
        {
            "license_expression_spdx": "GPL-3.0-or-later",
            "matches": [{"matcher": "2-aho", "rule_identifier": RULE["identifier"], "start_line": number, "from_file": sources[line]}],
        }
        for number, line in enumerate(lines, 1)
        if line in sources
    ]


def scanned(path: Path) -> dict:
    lines = path.read_text(encoding="utf-8").splitlines()
    held = [(number, line) for number, line in enumerate(lines, 1) if line.startswith(HOLDER)]
    return {
        "path": path.relative_to("in").as_posix(),
        "type": "file",
        "license_detections": detections(path.as_posix(), lines),
        "copyrights": [{"copyright": line.replace(HOLDER, "Copyright 2024 "), "start_line": number} for number, line in held],
        "holders": [{"holder": line.removeprefix(HOLDER), "start_line": number} for number, line in held],
        "scan_errors": ["ERROR: Processing interrupted: timeout after 120 seconds."] if "STUCK" in lines else [],
        "scan_timings": {"licenses": seconds(lines), "copyrights": 0.1} if "--timing" in sys.argv else {},
    }


files = [scanned(path) for path in sorted(Path("in").glob("*/*"))]
errors = [f"Path: in/{entry['path']}" for entry in files if entry["scan_errors"]]
errors += (DATA / "errors").read_text(encoding="utf-8").splitlines()
with Path((DATA / "log").read_text(encoding="utf-8")).open("a", encoding="utf-8") as log:
    log.write(json.dumps({"argv": sys.argv[1:], "names": [Path(entry["path"]).name for entry in files]}) + "\n")
print(json.dumps({"headers": [{"errors": errors}], "files": files, "license_rule_references": [RULE]}))
sys.exit(int((DATA / "exit").read_text(encoding="utf-8")))
