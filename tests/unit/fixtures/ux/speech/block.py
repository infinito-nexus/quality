"""Push the branch."""

import argparse
import json
import sys
from getpass import getpass

LOCKED = "{} is locked; wait for the other run"
CACHE = "not read by a person"


def answer(tool: str, name: str) -> str:
    label = "not read by a person"
    if tool == "commit":
        return json.dumps({"decision": "block", "reason": f"{name} is not staged; run git add {name}"})
    if tool == "push":
        raise ValueError(
            "the remote refuses this; "
            "pull first"
        )
    return getpass("Password of the remote: ") + label


def options() -> argparse.ArgumentParser:
    sys.stderr.write("reading the options\n")
    if CACHE in sys.argv:
        raise SystemExit(LOCKED.format(CACHE))
    return argparse.ArgumentParser(description=__doc__)
