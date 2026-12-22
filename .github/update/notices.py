import json
import sys
from pathlib import Path


def revisions(lock: dict) -> dict:
    """
    Args:
        lock: Parsed flake.lock.

    Returns:
        The locked revision of every node that has one, by node name.
    """
    return {name: node["locked"]["rev"] for name, node in lock["nodes"].items() if "rev" in node.get("locked", {})}


def moved(page: str, before: dict, after: dict) -> str:
    """
    Args:
        page: Text of the notices template.
        before: Revisions by node name before the update.
        after: Revisions by node name after the update.

    Returns:
        The page with every revision a node moved away from replaced by its new one.
    """
    for name, revision in before.items():
        if name in after and after[name] != revision:
            page = page.replace(revision, after[name])
    return page


def main(argv: list) -> int:
    """
    Args:
        argv: flake.lock before the update, flake.lock after it, the notices template.

    Returns:
        0 after rewriting the template, 1 on a usage error, which leaves it unchanged.
    """
    if len(argv) != 3:
        print("usage: notices.py <flake.lock before> <flake.lock after> <notices template>", file=sys.stderr)
        return 1
    before, after, template = (Path(arg) for arg in argv)
    old = revisions(json.loads(before.read_text(encoding="utf-8")))
    new = revisions(json.loads(after.read_text(encoding="utf-8")))
    template.write_text(moved(template.read_text(encoding="utf-8"), old, new), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
