#!/usr/bin/env python3
import json
import pathlib
import sys

found = [{"RuleID": "token"} for word in sys.argv if word.endswith("/faults/gitleaks/token.py")]
print("told", flush=True)
pathlib.Path(sys.argv[-1]).write_text(json.dumps(found or sys.argv[1:]) + "\n")
