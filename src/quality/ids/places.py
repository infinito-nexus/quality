import re
from bisect import bisect_right

RESERVED = frozenset({0, 65534})
CONTINUATION = "\\"
COMMENT = "#"
ACCOUNT_TOOLS = frozenset({"groupadd", "addgroup", "useradd", "adduser", "groupmod", "usermod"})
OWNER_TOOLS = frozenset({"chown", "chgrp"})
INSTALL_TOOL = "install"
SEGMENT = re.compile(r"[^;&|]+")
TOOL = re.compile(r"^\s*(?:(?i:RUN)(?:\s+--\S{1,512})*\s+)?(?:sudo\s+)?(?:\S{0,256}/)?(?P<tool>[\w-]{1,64})(?!\S)")
ACCOUNT_FLAG = re.compile(r"(?<!\S)(?:-[ug]|--[ug]id)(?:\s+|=)(?P<spec>\S{1,512})")
INSTALL_FLAG = re.compile(r"(?<!\S)(?:-[og]|--owner|--group)(?:\s+|=)(?P<spec>\S{1,512})")
OWNER_ARGUMENT = re.compile(r"(?:\s+-\S{0,512})*\s+(?P<spec>[^\s-]\S{0,511})")
CHOWN_FLAG = re.compile(r"(?<!\S)--chown=(?P<spec>\S{1,512})")
USER = re.compile(r"^\s*USER\s+(?P<spec>\S{1,512})", re.IGNORECASE)
NUMBER = re.compile(r"\d{1,10}")
QUOTES = "\"'"


def instructions(lines: list) -> list:
    """
    Args:
        lines: Lines of a Dockerfile.

    Returns:
        (rows, parts) per instruction: the line numbers it spans, joined by a
        trailing backslash, and the text of each without that backslash; a
        comment line names nothing and joins nothing.
    """
    found = []
    rows, parts = [], []
    for row, line in enumerate(lines, 1):
        if line.lstrip().startswith(COMMENT):
            continue
        text = line.rstrip()
        rows.append(row)
        parts.append(text.removesuffix(CONTINUATION))
        if not text.endswith(CONTINUATION):
            found.append((rows, parts))
            rows, parts = [], []
    if parts:
        found.append((rows, parts))
    return found


def spec_ids(spec: str) -> list:
    """
    Args:
        spec: An owner spec as `N`, `N:N`, `N:` or `:N`, quoted or not.

    Returns:
        Each numeric id the spec spells, the RESERVED ids of root and nobody
        left out; a `$VAR` or `${VAR}` reference or a name spells none.
    """
    numbers = [int(part) for part in spec.strip(QUOTES).split(":") if NUMBER.fullmatch(part)]
    return [number for number in numbers if number not in RESERVED]


def segment_specs(segment) -> list:
    """
    Args:
        segment: Match of one shell command of an instruction.

    Returns:
        Match of each owner spec the command names, by the flags of its tool:
        `-u`, `--uid`, `-g` and `--gid` of an account tool, `-o`, `--owner`,
        `-g` and `--group` of install, the first argument of chown and chgrp.
    """
    text = segment.group()
    tool = TOOL.match(text)
    if tool is None:
        return []
    name = tool.group("tool")
    if name in ACCOUNT_TOOLS:
        return list(ACCOUNT_FLAG.finditer(text))
    if name == INSTALL_TOOL:
        return list(INSTALL_FLAG.finditer(text))
    if name in OWNER_TOOLS:
        argument = OWNER_ARGUMENT.match(text, tool.end())
        return [] if argument is None else [argument]
    return []


def instruction_ids(parts: list) -> list:
    """
    Args:
        parts: Text of each line of one instruction.

    Returns:
        (index of the line, id) for each numeric user or group id the
        instruction spells in an owner context: `USER`, `--chown=`, and the
        flags or argument of the tools segment_specs names.
    """
    starts, offset = [], 0
    for part in parts:
        starts.append(offset)
        offset += len(part) + 1
    text = " ".join(parts)
    user = USER.match(text)
    specs = [] if user is None else [(user.start("spec"), user.group("spec"))]
    specs += [(match.start("spec"), match.group("spec")) for match in CHOWN_FLAG.finditer(text)]
    for segment in SEGMENT.finditer(text):
        specs += [(segment.start() + match.start("spec"), match.group("spec")) for match in segment_specs(segment)]
    return [(bisect_right(starts, start) - 1, number) for start, spec in specs for number in spec_ids(spec)]


def id_places(snapshot, paths: list) -> dict:
    """
    Args:
        snapshot: Snapshot holding the files.
        paths: Dockerfiles to read.

    Returns:
        Path to each numeric id the file spells in an owner context, to the
        line of every occurrence, a line once per occurrence.
    """
    snapshot.export(paths)
    places = {}
    for path in paths:
        for rows, parts in instructions(snapshot.lines(path)):
            for index, number in instruction_ids(parts):
                places.setdefault(path, {}).setdefault(number, []).append(rows[index])
    return places
