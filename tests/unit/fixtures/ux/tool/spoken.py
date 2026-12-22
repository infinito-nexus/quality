import json
from getpass import getpass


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
