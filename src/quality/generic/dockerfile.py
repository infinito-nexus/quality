import re

from quality.embedded.recipes import (
    CONTINUATION,
    dropped_line,
    instructions,
    run_bodies,
)
from quality.kinds import mask_jinja

APT_OPTIONS = r"\bapt-get\b(?:\s+-\S+(?:\s+[^-\s]\S*)?){0,16}\s+"
APT = re.compile(APT_OPTIONS + r"(?:update|install)\b", re.IGNORECASE)
RETRIES = re.compile(r"Acquire::Retries", re.IGNORECASE)
APT_UPDATE = re.compile(APT_OPTIONS + r"update\b", re.IGNORECASE)
RM_LISTS = re.compile(r"\brm\s+-[Rfv]*r[rRfv]*\s+/var/lib/apt/lists/\*")
COMMAND_END = re.compile(r"&&|\|\||[;|]|\s#")
PIP_INSTALL = re.compile(r"\bpip3?(?:\s+-[\w.=/-]+){0,16}\s+install\b")
PIP_PIN = re.compile(r"(?<![A-Za-z0-9._/-])[A-Za-z0-9][A-Za-z0-9._-]*(?:\[[A-Za-z0-9,._-]+\])?==[0-9]")
FROM = re.compile(r"\s*FROM\s", re.IGNORECASE)
ARG = re.compile(r"\s*ARG\s", re.IGNORECASE)
ARG_WORD = re.compile(r"(?:\"[^\"]*\"|'[^']*'|[^\s\"'])+")
BARE_VARIABLE = re.compile(r"(?<!\\)\$(?:\{(\w+)(?:\}|:?\?)|(\w+))")
PLATFORM_ARGS = frozenset(f"{side}{part}" for side in ("BUILD", "TARGET") for part in ("PLATFORM", "OS", "ARCH", "VARIANT"))
CHECK_VALID_UNTIL = re.compile(r"Acquire::Check-Valid-Until\s*[= ]\s*['\"]?(?:false|0|no)\b", re.IGNORECASE)


def stale_apt_lists(text: str) -> list:
    """
    Args:
        text: A Dockerfile or a Dockerfile template.

    Returns:
        The line of each RUN that calls `apt-get update` without an
        `rm -rf /var/lib/apt/lists/*` before it in the same RUN, or that
        passes Acquire::Check-Valid-Until=false, 0 or no. A RUN with both
        problems is listed once. Jinja tags are blanked first.
    """
    rows = []
    for row, script in run_bodies(mask_jinja(text)):
        update = APT_UPDATE.search(script)
        if update is None:
            continue
        if CHECK_VALID_UNTIL.search(script):
            rows.append(row)
        purge = RM_LISTS.search(script)
        if purge is None or purge.start() > update.start():
            rows.append(row)
    return sorted(set(rows))


def apt_without_retries(text: str) -> list:
    """
    Args:
        text: A Dockerfile or a Dockerfile template.

    Returns:
        The line of each RUN that calls `apt-get update` or `apt-get
        install` and names Acquire::Retries nowhere in its body. Jinja tags
        are blanked first, their line breaks kept.
    """
    return [row for row, script in run_bodies(mask_jinja(text)) if APT.search(script) and not RETRIES.search(script)]


def undeclared_from_args(text: str) -> list:
    """
    Args:
        text: A Dockerfile or a Dockerfile template.

    Returns:
        The line of each FROM that expands a variable no ARG before the
        first FROM declares, so the build reads it as empty. A variable
        with a default or an alternative of its own and the platform
        arguments BuildKit declares itself need no ARG. Jinja tags are
        blanked first.
    """
    declared = set(PLATFORM_ARGS)
    rows = []
    stages = 0
    for row, opening, script in instructions(mask_jinja(text)):
        if FROM.match(opening):
            stages += 1
            used = {braced or plain for braced, plain in BARE_VARIABLE.findall(script)}
            rows += [row] if used - declared else []
        elif not stages and ARG.match(opening):
            declared |= {word.partition("=")[0] for word in ARG_WORD.findall(script)}
    return rows


def inline_pip_pins(text: str) -> list:
    """
    Args:
        text: A Dockerfile or a Dockerfile template.

    Returns:
        Each line on which a `pip install` pins a package with `==`, over
        its continuation lines up to the end of the command. Comment and
        empty lines inside it are passed over as Docker drops them, and
        Jinja tags are blanked first.
    """
    rows = []
    installing = False
    for row, line in enumerate(mask_jinja(text).split("\n"), start=1):
        if dropped_line(line):
            continue
        pinned = False
        for index, command in enumerate(COMMAND_END.split(line)):
            opening = PIP_INSTALL.search(command)
            installing = opening is not None or (installing and not index)
            pinned |= installing and PIP_PIN.search(command, opening.end() if opening else 0) is not None
        rows += [row] if pinned else []
        installing = installing and line.rstrip().endswith(CONTINUATION)
    return rows
