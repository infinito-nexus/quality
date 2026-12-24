import re

from quality.legal.stored import without_stored
from quality.snapshot import textual

COMMENT_SIGNS = " \t.:-"
CLOSING = ")"
BLANKS = r"[ \t\xa0]"
CUT_OFF = re.compile(
    rf"(?:[ \t]*+\xa0{BLANKS}*+[,;/&|]?|[ \t]*+[,;/&|]){BLANKS}*+"
    rf"(?:\(*+[A-Za-z0-9.+-]++\)*+{BLANKS}*+(?:[,;/&|]|(?i:AND|OR|WITH)\b){BLANKS}*+)*?"
    rf"(?i:(?:AND|OR|WITH){BLANKS}++)?\(*+(?:LicenseRef-|[A-Za-z]++(?:-[A-Za-z]++)*+(?:-|(?<=[A-Z]v))\d(?!\d*\.\d+\.\d))"
)
NAMED = re.compile(r"\(*[A-Za-z0-9.+-]*[A-Z0-9]")


def spdx_headers(item, snapshot, path: str, settings: tuple) -> list:
    """
    Args:
        item: Bound rule with the file and its kinds.
        snapshot: Snapshot holding the file.
        path: The file.
        settings: Pattern of an SPDX header, its first group the expression;
            how many first bytes hold the file's own one; the pattern of the
            files that name the licences of others, as a notice does, so only
            their own header is one.

    Returns:
        (line, licence expression, whether it is the file's own) per SPDX
        header: the own one, which is the first of the top wherever it
        stands, and every other one that names a licence id and stands in no
        without_stored() text. Of a binary blob only the top is read, as far
        as that is text.
    """
    header, top, listing = settings
    data = textual(snapshot.data(path))
    alone = data is None or re.search(listing, path) is not None
    if data is None:
        data = textual(snapshot.data(path)[:top]) or b""
    if re.search(header.encode(), data) is None:
        return []
    text = data.decode("utf-8", "replace")
    found = list(re.finditer(header, text))
    first = found[0].start()
    own = found[:1] if first < top and len(text[:first].encode()) < top else []
    others = [] if alone else of_parts(found[len(own) :], text, item.kinds[path], snapshot.kind_map.markers)
    return numbered(text, own, others)


def of_parts(found: list, text: str, kinds: frozenset, markers: dict) -> list:
    """
    Args:
        found: The SPDX tags behind the file's own header.
        text: Content of the file.
        kinds: Kinds of the file.
        markers: The line comment marker per kind.

    Returns:
        Those that name a licence id and stand in no text the file only
        stores.
    """
    named = [match for match in found if NAMED.match(match[1])]
    if not named:
        return []
    live = without_stored(text, kinds, {markers.get(kind) for kind in kinds})
    return [match for match in named if not live[match.start()].isspace()]


def numbered(text: str, own: list, others: list) -> list:
    """
    Args:
        text: Content of a file.
        own: The file's own SPDX header, if any.
        others: Those behind it, in file order.

    Returns:
        (line, licence expression, whether it is the own one) per header, a
        line naming each expression once. An expression another licence
        follows, as in `MIT, GPL-3.0-only`, holds that one too, so it does
        not parse.
    """
    declared, row, counted = {}, 1, 0
    for match in own + others:
        row += text.count("\n", counted, match.start())
        counted = match.start()
        behind = CUT_OFF.match(text, match.end())
        expression = f"{bare(match[1])} {behind[0]}" if behind else bare(match[1])
        declared.setdefault((row, expression), match in own)
    return [(*place, mine) for place, mine in declared.items()]


def bare(expression: str) -> str:
    """
    Args:
        expression: What the header pattern takes for an expression.

    Returns:
        It without the signs of a comment behind it, such as the `)` of
        `[//]: # (SPDX-License-Identifier: MIT)`.
    """
    text = expression.rstrip(COMMENT_SIGNS)
    extra = text.count(CLOSING) - text.count("(")
    behind = len(text) - len(text.rstrip(CLOSING))
    return text[: len(text) - max(0, min(extra, behind))].rstrip(COMMENT_SIGNS)
