#!/usr/bin/env python3
import json
import os
import sys

found = [{"test_id": "B307"}] if sys.argv[-1].endswith("/faults/bandit/call.py") else []
print(json.dumps({"results": found} if found else {"argv": sys.argv, "path": os.environ["PATH"]}))
