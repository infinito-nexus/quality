import posixpath
import re
from urllib.parse import unquote

from quality.generic.markdown import SKIPPED, resolved

HOLDER = "[^/]+"
FOLDERS = 40


def names_of(repo) -> set:
    """
    Args:
        repo: The checked Repo.

    Returns:
        The name its remotes give the repository, in lower case. A fork
        keeps the name and changes the owner.
    """
    return {posixpath.basename(url.rstrip("/")).removesuffix(".git").rpartition(":")[2].lower() for url in repo.remote_urls()}


def tracked_path(address: str, snapshot, forms: list) -> str | None:
    """
    Args:
        address: Address of a link or picture of a document at the root.
        snapshot: Snapshot of one side.
        forms: Addresses under which a host shows the files of a repository,
            each with `{owner}` and `{name}`, up to the branch or tag.

    Returns:
        The path of the repository it leads to, None for another place. A
        path without a file is returned as it stands; a full address counts
        only when its file is there.
    """
    bare = unquote(address.partition("#")[0].partition("?")[0])
    if not address.startswith(SKIPPED):
        return resolved("", bare) if bare else None
    for form in forms:
        found = re.match(re.escape(form).replace(r"\{owner\}", HOLDER).replace(r"\{name\}", rf"(?P<name>{HOLDER})"), bare)
        if found is not None:
            parts = bare[found.end() :].split("/")[:FOLDERS]
            path = next((path for path in map("/".join, (parts[start:] for start in range(1, len(parts)))) if path in snapshot.tracked), None)
            return path if path is not None and known(found["name"].lower(), snapshot) else None
    return None


def document_text(name: str, snapshot) -> str | None:
    """
    Args:
        name: Path of a Markdown document.
        snapshot: Snapshot of one side.

    Returns:
        Its text, each line break as one character and without a byte order
        mark, None where that side has none or only a link to another file.
    """
    if name not in snapshot.files or name in snapshot.links:
        return None
    return snapshot.data(name).decode("utf-8-sig", "replace").replace("\r\n", "\n")


def known(name: str, snapshot) -> bool:
    if names_of.__name__ not in snapshot.document_cache:
        snapshot.document_cache[names_of.__name__] = names_of(snapshot.repo)
    names = snapshot.document_cache[names_of.__name__]
    return not names or name in names
