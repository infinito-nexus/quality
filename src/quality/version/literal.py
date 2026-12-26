import re

PLATFORMS = (
    "alpine",
    "slim",
    "squeeze",
    "wheezy",
    "jessie",
    "stretch",
    "buster",
    "bullseye",
    "bookworm",
    "trixie",
    "forky",
    "duke",
    "sid",
    "jammy",
    "noble",
    "focal",
    "bionic",
    "ubuntu",
    "debian",
    "windowsservercore",
    "nanoserver",
    "linux",
    "darwin",
    "windows",
    "amd64",
    "arm64",
    "x86",
    "musl",
    "gnu",
)
IDENTIFIER = rf"(?!(?:{'|'.join(PLATFORMS)})(?![a-z]))[0-9A-Za-z]+"
VERSION = rf"\d+\.\d+\.\d+(?:-{IDENTIFIER}(?:[.-]{IDENTIFIER})*)?"
NAMED_VERSION = re.compile(
    r"(?<![\w./-])(?P<name>[A-Za-z][\w.-]*(?:/[\w.-]+)*)"
    r"[\"']?\s*(?::=|\?=|\+=|==|[:=@])\s*[\"']?v?"
    rf"(?P<version>{VERSION})(?![.\d])"
)
NAME_SEPARATOR = re.compile(r"-")
ACTION_STEP = re.compile(r"^\s*(?:-\s*)?uses\s*:")


def named_versions(line: str) -> list:
    """
    Args:
        line: One line of a build file.

    Returns:
        (name, version) per version literal the line assigns to or tags a
        name with, such as `NODE_VERSION := 20.11.1`, `"node": "20.11.1"`,
        `node:20.11.1-alpine` or `requests==2.32.3`; the name is lowercased
        with `-` read as `_`. A workflow `uses:` line yields none, since
        Dependabot's github-actions ecosystem bumps an action in every
        workflow in one pull request.
    """
    if ACTION_STEP.match(line):
        return []
    return [
        (NAME_SEPARATOR.sub("_", found.group("name").lower()), found.group("version"))
        for found in NAMED_VERSION.finditer(line)
    ]


def literal_places(snapshot, paths: list) -> dict:
    """
    Args:
        snapshot: Snapshot holding the files.
        paths: Build files to read.

    Returns:
        (name, version) to each file spelling it, to its lines there.
    """
    snapshot.export(paths)
    places = {}
    for path in paths:
        for row, line in enumerate(snapshot.lines(path), 1):
            for key in named_versions(line):
                places.setdefault(key, {}).setdefault(path, []).append(row)
    return places
