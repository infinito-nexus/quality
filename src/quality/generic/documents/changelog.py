import bisect
import re

from quality.gate import code_hit
from quality.generic.markdown import LINE_BREAK
from quality.ruledata import gitignore_spec, require

RELEASE = re.compile(r"(?:##?[ \t]+\[?|###[ \t]+\[)v?(\d+(?:\.\d+)+[^\]\s]*)(?:\]|\s|$)")
ARCHIVED = re.compile(r"v?(\d+(?:\.\d+)+)(?:-[^/]*)?\.md")
DEBIAN_ENTRY = re.compile(r"[a-z0-9][a-z0-9+.-]* \(([^()\s]+)\) ")
UNRELEASED = re.compile(r"(?m)^[a-z0-9][a-z0-9+.-]* \(([^()\s]+)\) UNRELEASED\b")
RPM_ENTRY = re.compile(r"\* .*\d")
RPM_VERSION = re.compile(r"(?:\d+:)?\d[^\s:]*")
RPM_SECTION = "%changelog"
RPM_FIELD = re.compile(r"Version:[ \t]*(\d[\w.~^+]{0,63})")
RPM_MACRO = "%{version}"
OLDER = re.compile(r"(?<![\w.])(\d+(?:\.\d+)+) \(\d{4}-\d\d-\d\d\)")
LEADING_ZEROS = re.compile(r"(?<!\d)0+(?=\d)")
REPACKED = re.compile(r"[+~.](?:dfsg|ds|repack|deb|ubuntu).*|~(?!alpha|beta|rc|pre|dev|[ab]\d)[a-z].*")
PLANNED = "unreleased"
PUNCTUATION = ".,:;"
NUMBERS = re.compile(r"\d{1,18}(?:\.\d{1,18})*")


def plain(version: str) -> str:
    return LEADING_ZEROS.sub("", version)


def upstream(version: str) -> str:
    """
    Args:
        version: Version of a package entry, such as `1:2.0~rc1+dfsg-1`.

    Returns:
        The version of the release it packages, without epoch, package
        revision and the mark of a repacked source.
    """
    bare = version.rpartition(":")[2]
    return plain(REPACKED.sub("", bare.rpartition("-")[0] or bare).replace("~", "-"))


def rank(version: str) -> tuple:
    """
    Args:
        version: Any version.

    Returns:
        A key that sorts releases by age, a pre-release such as `2.0-rc1`
        before its release.
    """
    numbers = NUMBERS.match(version)
    return (tuple(map(int, numbers[0].split("."))), numbers[0] == version) if numbers else ((), False)


def released(text: str) -> set:
    """
    Args:
        text: The changelog of a project.

    Returns:
        The version of each heading, but for one it calls unreleased.
    """
    return {plain(found[1].rstrip(PUNCTUATION)) for found in map(RELEASE.match, LINE_BREAK.split(text)) if found and PLANNED not in found.string.lower()}


def archived(paths: list, folder: str) -> set:
    """
    Args:
        paths: Every file of the repository.
        folder: The folder with one file per older release.

    Returns:
        The versions those file names start with.
    """
    return set(archive_files(paths, folder).values())


def archive_files(paths: list, folder: str) -> dict:
    """
    Args:
        paths: Every file of the repository.
        folder: The folder with one file per older release.

    Returns:
        Name of each file right below the folder to the version it starts
        with.
    """
    names = [ARCHIVED.fullmatch(path[len(folder) + 1 :]) for path in paths if path.startswith(f"{folder}/")]
    return {name[0]: plain(name[1]) for name in names if name}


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
    lines = LINE_BREAK.split(text)
    rpm = RPM_SECTION in lines
    start = lines.index(RPM_SECTION) if rpm else 0
    field = next(filter(None, map(RPM_FIELD.match, lines[:start])), None)
    entries = {}
    older = {}
    for number, line in enumerate(lines[start:], start=start + 1):
        version = entry_version(line.replace(RPM_MACRO, field[1]) if field else line, rpm)
        if version is not None:
            entries.setdefault(version, number)
        for listed in OLDER.findall(line):
            older.setdefault(plain(listed), number)
    return entries, older


def forgotten(releases: set, places: dict, complete: bool) -> list:
    """
    Args:
        releases: Every version the project released.
        places: Version to line of a package changelog.
        complete: Whether the package changelog lists its older releases too.

    Returns:
        Per release the package changelog lacks, the line of the next older
        one, above which it belongs. One older than every release of the
        package was never packaged, unless the list of older ones lacks it;
        then its line is that of the oldest.
    """
    known = sorted((rank(version), line) for version, line in places.items())
    missing = sorted(rank(version) for version in releases - places.keys())
    below = [bisect.bisect_left(known, (key,)) for key in missing]
    return [known[max(index - 1, 0)][1] for index in below if index or complete]


def gaps(text: str, inline: set, older: set) -> list:
    """
    Args:
        text: A Debian changelog or an RPM spec file.
        inline: The versions CHANGELOG.md describes.
        older: The versions its archive describes.

    Returns:
        The line of each version no release has, and of the entry below each
        release the text lacks. Where the text lists older releases, it keeps
        the entries of CHANGELOG.md and lists the archive: an entry for an
        archived release and a listed one CHANGELOG.md describes count too. An
        UNRELEASED entry may name a release to come. A text without any entry
        has no gap.
    """
    entries, listed = packaged(text)
    if not entries:
        return []
    window, archive = (inline, older) if listed else (inline | older, inline | older)
    drafts = {upstream(version) for version in UNRELEASED.findall(text)}
    late = [listed[version] for version in listed if version not in archive and version not in entries]
    return forgotten(inline | older, {**listed, **entries}, bool(listed)) + [entries[version] for version in entries if version not in window | drafts] + late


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
