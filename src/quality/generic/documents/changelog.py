import re

from quality.gate import code_hit
from quality.ruledata import gitignore_spec, require

RELEASE = re.compile(r"##[ \t]+\[?v?(\d+(?:\.\d+)+[^\]\s]*)(?:\]|\s|$)")
ARCHIVED = re.compile(r"v?(\d+(?:\.\d+)+)(?:-[^/]*)?\.md")
DEBIAN_ENTRY = re.compile(r"[a-z0-9][a-z0-9+.-]* \(([^()\s]+)\) ")
RPM_ENTRY = re.compile(r"\* .*\d")
RPM_VERSION = re.compile(r"(?:\d+:)?\d[^\s:]*")
RPM_SECTION = "%changelog"
OLDER = re.compile(r"(?<![\w.])(\d+(?:\.\d+)+) \(\d{4}-\d\d-\d\d\)")


def upstream(version: str) -> str:
    """
    Args:
        version: Version of a package entry, such as `1:2.0~rc1-1`.

    Returns:
        The version of the release it packages, without epoch and package
        revision.
    """
    bare = version.rpartition(":")[2]
    return (bare.rpartition("-")[0] or bare).replace("~", "-")


def released(text: str) -> set:
    return {found[1] for found in map(RELEASE.match, text.splitlines()) if found}


def archived(paths: list, folder: str) -> set:
    """
    Args:
        paths: Every file of the repository.
        folder: The folder with one file per older release.

    Returns:
        The versions those file names start with, without leading zeros.
    """
    names = [ARCHIVED.fullmatch(path[len(folder) + 1 :]) for path in paths if path.startswith(f"{folder}/")]
    return {".".join(str(int(part)) for part in name[1].split(".")) for name in names if name}


def entry_version(line: str, rpm: bool) -> str | None:
    if not rpm:
        found = DEBIAN_ENTRY.match(line)
        return upstream(found[1]) if found else None
    last = line.split()[-1] if RPM_ENTRY.match(line) else ""
    return upstream(last) if RPM_VERSION.fullmatch(last) else None


def packaged(text: str) -> tuple:
    """
    Args:
        text: A Debian changelog or an RPM spec file.

    Returns:
        Two maps of version to line: the releases with an entry of their own,
        and those a list of older releases such as `1.0.0 (2026-01-31)`
        names. A spec file counts from its %changelog on.
    """
    lines = text.splitlines()
    rpm = RPM_SECTION in lines
    start = lines.index(RPM_SECTION) if rpm else 0
    entries = {}
    older = {}
    for number, line in enumerate(lines[start:], start=start + 1):
        version = entry_version(line, rpm)
        if version is not None:
            entries.setdefault(version, number)
        for listed in OLDER.findall(line):
            older.setdefault(listed, number)
    return entries, older


def gaps(text: str, inline: set, older: set) -> list:
    """
    Args:
        text: A Debian changelog or an RPM spec file.
        inline: The versions CHANGELOG.md describes.
        older: The versions its archive describes.

    Returns:
        The line of each version no release has, and None per release the text
        lacks. Where the text lists older releases, it keeps the entries of
        CHANGELOG.md and lists the archive: an entry for an archived release
        and a listed one CHANGELOG.md describes count too. A text without any
        entry has no gap.
    """
    entries, listed = packaged(text)
    if not entries:
        return []
    known = inline | older
    rows = [line for found in (entries, listed) for version, line in found.items() if version not in known]
    rows += [None for version in known if version not in entries and version not in listed]
    if listed:
        rows += [line for version, line in entries.items() if version in older - inline]
        rows += [line for version, line in listed.items() if version in inline and version not in entries]
    return rows


def package_changelogs(item, snapshot) -> list:
    """
    Args:
        item: Bound rule. `changelog` names the file that describes the
            releases, `archive` the folder of the older ones and `packages`
            the package changelogs.
        snapshot: Snapshot of the whole tree or index.

    Returns:
        The gaps of every package changelog, also one the change leaves out:
        a release is most often forgotten there. None without a release in
        the changelog.
    """
    where = f"enforcer of {item.binding.rule.id}"
    changelog = require(item.binding.settings, "changelog", where)
    paths = snapshot.paths()
    inline = released(snapshot.data(changelog).decode("utf-8", "replace")) if changelog in snapshot.files else set()
    if not inline:
        return []
    older = archived(paths, require(item.binding.settings, "archive", where))
    packages = gitignore_spec(require(item.binding.settings, "packages", where))
    return [
        code_hit(item.binding.rule, path, row, "", snapshot)
        for path in paths
        if packages.match_file(path)
        for row in gaps(snapshot.data(path).decode("utf-8", "replace"), inline, older)
    ]
