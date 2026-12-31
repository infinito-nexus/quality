from tests.unit.documents.support import judged, side_of

PAGE = "CHANGELOG.md"
START = ".quality/changelog.yml"
ARCHIVE = "docs/changelog"
ADA = "- [Ada Lovelace](https://ada.example.org): mill"
ENTRY = f"""The mill now reads cards, so you never type a sum twice.

⚠️ Breaking:

- Cards of the old size are refused

✨ Added:

- Mill: reads a card
  and the one behind it
- Store: keeps a sum

📦 Version jumps:

- Nextcloud: 31.0.2 → 32.0.1

👥 Contributors:

{ADA}
"""
OLD = "* Whatever\n\n### Added\n\n- Things\n"


def changelog(entry: str, *older: str) -> str:
    """
    Args:
        entry: Text of the release 2.0.0, the first in the new form.
        older: Releases below it, each with an entry in the old form.

    Returns:
        A changelog.
    """
    below = "".join(f"\n## [{version}] - 1843-08-01\n\n{OLD}" for version in older)
    return f"# Changelog\n\n## [2.0.0] - 1843-09-01\n\n{entry}{below}"


def entry_hits(root, rule: str, entry: str, files: dict | None = None) -> list:
    """
    Args:
        root: Folder the files are written to.
        rule: Name of a rule of the changelog behind `convention.changelog-`.
        entry: Text of the release 2.0.0.
        files: Further files of the repository.

    Returns:
        (line of the entry, value) per finding, 0 for its heading.
    """
    side = side_of(root, {PAGE: changelog(entry, "1.9.0"), START: "from: 2.0.0\n", **(files or {})})
    return [(line - 4 if line > 3 else 0, value) for _, line, value in judged(f"convention.changelog-{rule}", side)]


def page_name(version: str) -> str:
    return f"{ARCHIVE}/{version}-1843-08-01.md"


def files_of(kept: list, archived: list, listed: list | None = None) -> dict:
    """
    Args:
        kept: The releases in the changelog, newest first.
        archived: Those with a file in the archive.
        listed: Those the list at the end of the changelog names, None for
            the ones in the archive.

    Returns:
        The files of the repository, path to text.
    """
    names = archived if listed is None else listed
    entries = "".join(f"## [{version}] - 1843-08-01\n\n{ENTRY}\n" for version in kept)
    closing = "".join(f"- [{version}]({page_name(version)})\n" for version in names)
    text = f"# Changelog\n\n{entries}" + (f"## Older Releases\n\n{closing}" if names else "")
    pages = {page_name(version): f"# {version} (1843-08-01)\n\n{OLD}" for version in archived}
    return {PAGE: text, START: "from: 2.0.0\n", **pages}
