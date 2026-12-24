#!/usr/bin/env python3
import json
import os
import sys

print(json.dumps({"argv": sys.argv, "path": os.environ["PATH"]}))
