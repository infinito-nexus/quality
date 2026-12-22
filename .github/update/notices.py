import json
import re
import subprocess
import sys
from pathlib import Path

TABLE = re.compile(r'<table id="nix">(.*?)</table>', re.DOTALL)
HEADER = "<tr><th"
ROW = re.compile(r"<tr><td><code>([\w.-]+)</code></td><td>([^<{]+)</td>")
EVALUATED = ("nix", "--extra-experimental-features", "nix-command flakes", "eval", "--json", ".#lib.licencesOf", "--apply")


class LicenceError(Exception):
    pass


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


def cells(page: str) -> dict:
    """
    Args:
        page: Text of the notices template.

    Returns:
        The licence its nix table names, by nixpkgs attribute.

    Raises:
        LicenceError: The page has no such table, or a row of it names no
            attribute and licence or repeats an attribute, so a cell would go
            unchecked.
    """
    table = TABLE.search(page)
    rows = table.group(1) if table else ""
    found = dict(ROW.findall(rows))
    if not found or len(found) != rows.count("<tr") - rows.count(HEADER):
        raise LicenceError("the nix table of the notices page has a row without an attribute and a licence, a repeated attribute or no row")
    return found


def declared(flake: Path, names: list) -> dict:
    """
    Args:
        flake: The directory of flake.nix and its flake.lock.
        names: Attributes the notices page lists.

    Returns:
        The licence each package declares at the revisions flake.lock holds,
        written as the page writes it.

    Raises:
        LicenceError: nix cannot evaluate them, such as for an attribute a
            moved nixpkgs no longer has.
    """
    wanted = " ".join(json.dumps(name) for name in names)
    try:
        result = subprocess.run([*EVALUATED, f"of: of [ {wanted} ]"], cwd=flake, capture_output=True, text=True, check=False)
    except OSError as error:
        raise LicenceError(f"nix cannot start: {error}") from None
    if result.returncode != 0:
        raise LicenceError(f"nix gives no licence for the packages of the notices page: {result.stderr.strip()}")
    return {name: ", ".join(licences) for name, licences in json.loads(result.stdout).items()}


def differing(shown: dict, found: dict) -> list:
    """
    Args:
        shown: The licence the page names, by attribute.
        found: The licence the locked revision declares, by attribute.

    Returns:
        One sentence per attribute whose licences differ.
    """
    return [
        f"the licence of {name} changed from {shown[name]} to {found[name]}: a person decides whether the new licence permits the use,"
        " and only then moves the pins and this cell of the notices page together"
        for name in sorted(shown)
        if shown[name] != found[name]
    ]


def main(argv: list) -> int:
    """
    Args:
        argv: flake.lock before the update, flake.lock after it beside its
            flake.nix, the notices template.

    Returns:
        0 after rewriting the template; 1 on a usage error or when a licence
        it names is not the one the updated flake.lock leads to, which leaves
        it unchanged.
    """
    if len(argv) != 3:
        print("usage: notices.py <flake.lock before> <flake.lock after> <notices template>", file=sys.stderr)
        return 1
    before, after, template = (Path(arg) for arg in argv)
    old = revisions(json.loads(before.read_text(encoding="utf-8")))
    new = revisions(json.loads(after.read_text(encoding="utf-8")))
    page = template.read_text(encoding="utf-8")
    try:
        shown = cells(page)
        problems = differing(shown, declared(after.resolve().parent, sorted(shown)))
    except LicenceError as error:
        problems = [str(error)]
    if problems:
        print("\n".join(f"notices.py: {problem}" for problem in problems), file=sys.stderr)
        return 1
    template.write_text(moved(page, old, new), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
