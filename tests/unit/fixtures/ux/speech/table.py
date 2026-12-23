"""Not read by a person."""

import sys

LOCKED: str = "the file is locked; wait for the other run"
FREE: str
TEXTS = {
    "staged": "nothing is staged; run git add first",
    "pushed":
        "the remote refuses this; pull first",
}
CODES = {
    "staged": 3,
}


def leave(step: str) -> None:
    if step == "lock":
        raise SystemExit(LOCKED)
    if step == "quiet":
        sys.exit(CODES[step])
    raise SystemExit(TEXTS[step])
