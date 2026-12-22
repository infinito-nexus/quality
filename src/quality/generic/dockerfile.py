import re

from quality.embedded.recipes import instructions, run_bodies
from quality.kinds import mask_jinja

JINJA_TAG = re.compile(r"\{%-?.*?-?%\}", re.DOTALL)
APT = re.compile(r"\bapt-get\b(?:\s+-\S+(?:\s+[^-\s]\S*)?)*\s+(?:update|install)\b", re.IGNORECASE)
RETRIES = re.compile(r"Acquire::Retries", re.IGNORECASE)


APT_UPDATE = re.compile(r"\bapt-get\b(?:\s+-\S+(?:\s+[^-\s]\S*)?)*\s+update\b", re.IGNORECASE)
RM_LISTS = re.compile(r"\brm\s+-[rRfv]*r[rRfv]*f?[rRfv]*\s+/var/lib/apt/lists/\*")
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
        problems is listed once. Jinja statement tags are blanked first.
    """
    cleaned = JINJA_TAG.sub(lambda match: "\n" * match.group().count("\n"), text)
    rows = []
    for row, script in run_bodies(cleaned):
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
        install` and names Acquire::Retries nowhere in its body. Jinja
        statement tags are blanked first, their line breaks kept.
    """
    cleaned = JINJA_TAG.sub(lambda match: "\n" * match.group().count("\n"), text)
    return [row for row, script in run_bodies(cleaned) if APT.search(script) and not RETRIES.search(script)]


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
