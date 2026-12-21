import re

from quality.embedded.recipes import run_bodies

JINJA_TAG = re.compile(r"\{%-?.*?-?%\}", re.DOTALL)
APT = re.compile(r"\bapt-get\b(?:\s+-\S+(?:\s+[^-\s]\S*)?)*\s+(?:update|install)\b", re.IGNORECASE)
RETRIES = re.compile(r"Acquire::Retries", re.IGNORECASE)


APT_UPDATE = re.compile(r"\bapt-get\b(?:\s+-\S+(?:\s+[^-\s]\S*)?)*\s+update\b", re.IGNORECASE)
RM_LISTS = re.compile(r"\brm\s+-[rRfv]*r[rRfv]*f?[rRfv]*\s+/var/lib/apt/lists/\*")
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
