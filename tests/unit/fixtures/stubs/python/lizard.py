#!/usr/bin/env python3
import json
import sys
from pathlib import Path

data = Path(f"{sys.argv[0]}.stub")
Path((data / "log").read_text(encoding="utf-8")).write_text(json.dumps(sys.argv[1:]), encoding="utf-8")
for path in [arg for arg in sys.argv[1:] if arg.endswith(".py")]:
    print(path + ":1: warning: before has 4 NLOC, 12 CCN, 40 token, 1 PARAM, 4 length, 1 ND")
    print(path + ":3: warning: around has 5 NLOC, 12 CCN, 40 token, 1 PARAM, 5 length, 1 ND")
    print(path + ":5: warning: single has 1 NLOC, 12 CCN, 9 token, 1 PARAM, 1 length, 1 ND")
    print(path + ":6: warning: after has 5 NLOC, 12 CCN, 40 token, 1 PARAM, 5 length, 1 ND")
sys.exit(1)
