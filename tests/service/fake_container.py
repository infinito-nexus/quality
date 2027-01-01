"""
Args:
    argv[1]: JSON file holding {"info": text, "containers": [ids], "steps": {step: {"exit": n, "stdout": text}},
        "states": [text or null], "logs": text}, info being what `info` prints, step the last part of the
        container name (fetch, prepare, scan, database), states what each `inspect` in turn prints, null for no
        such container and the last one for every later call, and logs what `logs` prints.
    argv[2]: JSON-lines file each call appends {"argv": [...], "stdin": text or null} to.
    argv[3:]: The container CLI arguments the launcher passes.

Exit codes:
    The configured exit of a `run` step, 1 for an `inspect` without a container, else 0.
"""

import json
import sys


def inspected(behaviour, calls_file):
    with open(calls_file, encoding="utf-8") as handle:
        asked = sum(json.loads(line)["argv"][0] == "inspect" for line in handle)
    state = behaviour["states"][min(asked, len(behaviour["states"])) - 1]
    print(state or "")
    return int(state is None)


def main(behaviour_file, calls_file, *args):
    with open(behaviour_file, encoding="utf-8") as handle:
        behaviour = json.load(handle)
    stdin = sys.stdin.buffer.read().decode("utf-8", "replace") if "--interactive" in args else None
    with open(calls_file, "a", encoding="utf-8") as handle:
        handle.write(json.dumps({"argv": list(args), "stdin": stdin}) + "\n")
    if args[0] == "info":
        sys.stdout.write(behaviour["info"])
    elif args[:2] == ("ps", "-aq"):
        print("\n".join(behaviour["containers"]))
    elif args[0] == "inspect":
        return inspected(behaviour, calls_file)
    elif args[0] == "logs":
        sys.stderr.write(behaviour["logs"])
    elif args[0] == "run":
        name = next(arg for arg in args if arg.startswith("--name="))
        step = behaviour["steps"][name.rsplit("-", 1)[-1]]
        sys.stdout.write(step["stdout"])
        return step["exit"]
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
