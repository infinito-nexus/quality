import posixpath
import re

from quality.generic.documents.changelog import ARCHIVED, archive_files, archived
from quality.generic.documents.markup.addresses import known
from quality.generic.documents.markup.blocks import LISTED
from quality.generic.documents.markup.links import DEFINED, Marks
from quality.generic.documents.releases.entries import (
    Changelog,
    Entry,
    changelog_of,
    per_changelog,
    per_entry,
)
from quality.generic.documents.releases.start import NAME, age
from quality.generic.documents.update import Found
from quality.generic.markdown import resolved

ADDRESS = re.compile(r"https?://[^\s<>()\[\]\"']+")
OWNED = re.compile(r"https?://[^/]+/[^/]+/([^/]+)/")
FILE_NAME = re.compile(r"(?<![\w.+-])[\w.+-]+\.md\b")
FILE_LINK = re.compile(r"[\[/]")
TRAILING = ".,;:!?"


def pages_of(snapshot, folder: str) -> dict:
    """
    Args:
        snapshot: Snapshot of one side.
        folder: A folder with one file per release.

    Returns:
        Each release to the names of the files right below the folder that
        start with it, the shortest one first.
    """
    key = (pages_of.__name__, folder)
    if key not in snapshot.document_cache:
        pages = {}
        for name, version in sorted(archive_files(snapshot.paths(), folder).items(), key=lambda page: (len(page[0]), page[0])):
            pages.setdefault(version, []).append(name)
        snapshot.document_cache[key] = pages
    return snapshot.document_cache[key]


@per_changelog
def overlong(changelog: Changelog, setting, _snapshot) -> list:
    count = len(changelog.releases)
    return [Found(NAME, None, count)] if count > setting("releases") else []


def told(changelog: Changelog, folder: str, snapshot) -> set:
    """
    Args:
        changelog: The Changelog of the snapshot.
        folder: The archive, with one file per release.
        snapshot: Snapshot of one side.

    Returns:
        Each release with an entry in the changelog or a file in the archive.
    """
    return archived(snapshot.paths(), folder) | {version for version, _, _ in changelog.releases}


@per_changelog
def lost_releases(changelog: Changelog, setting, snapshot) -> list:
    folder = setting("archive")
    parents = snapshot.before()
    if not parents:
        return []
    there = set.intersection(*(told(changelog_of(parent), folder, parent) for parent in parents))
    return [Found(NAME, None, version, version) for version in sorted(there - told(changelog, folder, snapshot), key=age)]


def closing_list(changelog: Changelog) -> list:
    """
    Args:
        changelog: The Changelog.

    Returns:
        (line, file names) of each item of the list at its end whose items
        all name a Markdown file, the last item first. Reference definitions
        may stand below it.
    """
    found = []
    for row in range(len(changelog.lines), 0, -1):
        line = changelog.written[row - 1]
        names = {name for name in FILE_NAME.findall(line) if ARCHIVED.fullmatch(name)} if LISTED.match(line) else set()
        if line.strip() and not names and not DEFINED.match(line):
            break
        found += [(row, names)] if names else []
    return found


@per_changelog
def misnamed_archive(changelog: Changelog, setting, snapshot) -> list:
    files = sorted(archive_files(snapshot.paths(), setting("archive")))
    rows = {}
    for row, names in closing_list(changelog):
        for name in names:
            rows.setdefault(name, []).append(row)
    if files and not rows:
        return [Found(NAME, None)]
    missing = [Found(NAME, None, name, name) for name in files if name not in rows]
    return missing + [Found(NAME, rows[name][0], name, name) for name in files if name in rows and len(rows[name]) > 1]


def own_addresses(text: str, defined: dict, snapshot) -> list:
    """
    Args:
        text: Lines of an entry.
        defined: The reference definitions of the changelog.
        snapshot: Snapshot of one side.

    Returns:
        Each address in them that leads into this repository, written out or
        behind a link, without its anchor and query.
    """
    written = {address.rstrip(TRAILING) for address in ADDRESS.findall(text)}
    linked = {link.target for link in Marks(text, defined).links}
    whole = {address.partition("#")[0].partition("?")[0] for address in written | linked}
    return [address for address in whole if (found := OWNED.match(address)) and known(found[1].lower(), snapshot)]


@per_entry
def unlinked_details(entry: Entry, setting, snapshot) -> list:
    folder = setting("details")
    pages = pages_of(snapshot, folder)
    if entry.version not in pages:
        return []
    names = pages[entry.version]
    text = "\n".join(line for _, line in entry.lines)
    ends = [f"/{folder}/{page}" for page in names]
    if not set(names).isdisjoint(FILE_NAME.findall(text)):
        ends += [f"/{setting('archive')}", f"/{folder}"]
    addresses = own_addresses(text, changelog_of(snapshot).defined, snapshot)
    return [] if any(address.rstrip("/").endswith(tuple(ends)) for address in addresses) else [Found(NAME, entry.row, names[0])]


def details_named(text: str, defined: dict, folder: str, snapshot) -> set:
    """
    Args:
        text: One line of an entry.
        defined: The reference definitions of the changelog.
        folder: The folder with the pages.
        snapshot: Snapshot of one side.

    Returns:
        The page below the folder each link of the line leads to, those of
        other repositories left out.
    """
    inside = f"/{folder}/"
    paths = {f"{folder}/{address.partition(inside)[2]}" for address in own_addresses(text, defined, snapshot) if inside in address}
    relative = {resolved("", target.partition("#")[0]) for target in {link.target for link in Marks(text, defined).links} if "://" not in target}
    return paths | {path for path in relative if path is not None and path.startswith(f"{folder}/")}


@per_entry
def lost_details(entry: Entry, setting, snapshot) -> list:
    folder = setting("details")
    defined = changelog_of(snapshot).defined
    return [
        Found(NAME, row, posixpath.basename(path))
        for row, line in entry.lines
        if FILE_LINK.search(line) and not DEFINED.match(line)
        for path in sorted(details_named(line, defined, folder, snapshot))
        if path.endswith(".md") and path not in snapshot.tracked
    ]
