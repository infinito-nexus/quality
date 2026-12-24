#!/usr/bin/env python3
import json
import pathlib
import sys

print("told", flush=True)
pathlib.Path(sys.argv[-1]).write_text(json.dumps(sys.argv[1:]) + "\n")
