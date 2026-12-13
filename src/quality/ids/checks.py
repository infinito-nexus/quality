from quality.gate import code_hit
from quality.ids.places import id_places
from quality.port.checks import listed
from quality.version.checks import build_files

DEFINE = "define it once with ARG or ENV and reference it"


def id_message(number: int, row: int, rows: list) -> str:
    """
    Args:
        number: The repeated user or group id.
        row: Line of the finding.
        rows: Each distinct line of the id in the file, sorted.

    Returns:
        The finding's message, naming the id's other lines, at most SHOWN of
        them, or that it repeats on this line alone.
    """
    count = len(rows) - 1
    if not count:
        return f"id {number} repeats on this line; {DEFINE}"
    others = (str(other) for other in rows if other != row)
    return f"id {number} also on line {listed(others, count)}; {DEFINE}"


def row_message(message: str, ids: int) -> str:
    """
    Args:
        message: Message of the line's lowest repeated id.
        ids: How many repeated ids the line names.

    Returns:
        The message, with how many more repeated ids the line names.
    """
    more = ids - 1
    return message + (f"; {more} more repeated ids on this line" if more else "")


def repeated_rows(numbers: dict) -> dict:
    """
    Args:
        numbers: Each id one file spells, to the line of every occurrence.

    Returns:
        Line to [message, count] for each line naming an id the file spells
        twice or more, the message of the line's lowest such id.
    """
    rows = {}
    for number, places in sorted(numbers.items()):
        if len(places) < 2:
            continue
        lines = sorted(set(places))
        for row in lines:
            if row not in rows:
                rows[row] = [id_message(number, row, lines), 0]
            rows[row][1] += 1
    return rows


def duplicate_ids(item, snapshot) -> list:
    """
    Args:
        item: Bound rule; settings carry the `files` patterns of the
            Dockerfiles.
        snapshot: Snapshot of the whole tree or index.

    Returns:
        One finding per line of a Dockerfile of the run that spells a numeric
        user or group id in an owner context which the same file spells twice
        or more, for the lowest such id of the line with the count of the
        others; root's 0 and an ARG or ENV definition never count.
    """
    rule = item.binding.rule
    places = id_places(snapshot, build_files(item, item.files, {}))
    return [
        code_hit(rule, path, row, row_message(*found), snapshot)
        for path, numbers in sorted(places.items())
        for row, found in sorted(repeated_rows(numbers).items())
    ]


BUILTINS = {"duplicate-id": duplicate_ids}
