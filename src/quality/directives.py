import re

from quality.linearre import searches
from quality.suppress import (
    DIRECTIVES,
    PATTERN_STEPS,
    STEPS,
    declaration,
    directive_form,
    linear,
    spellings,
)

BLANK = re.compile(r"\s*")
REASON_TAIL = "(?:--\\s+\\S.*)?"


def at_place(position, line: int, column: int, lines: list) -> bool:
    """
    Args:
        position: A group's `position`: `trailing` or the first and last
            lines it may stand on.
        line: 0-based line of the comment.
        column: Column the comment starts at.
        lines: Lines of the file.

    Returns:
        True where a directive of that position may stand there.
    """
    if position == "trailing":
        return not BLANK.fullmatch(lines[line][:column])
    return line < position["first"] or line >= len(lines) - position["last"]


def declared_comment(comments: dict, data: bytes | None, languages: set) -> list:
    """
    Args:
        comments: Content of the catalogue's comments.yml.
        data: Content of the repository's .quality/comments.yml, or None
            when it has none.
        languages: ast-grep languages a directive group may name.

    Returns:
        One entry per declared group: `pattern`, which a whole comment
        matches when it is the directive with or without a ` -- <reason>`
        tail, the `steps` cap to match it under, the group's `languages`
        and its `position`, each None when the group names none.

    Raises:
        QualityError: The declaration is malformed, as for declaration(), or
            a group's directive form has no linear-time match.
    """
    cap = spellings(comments, PATTERN_STEPS)
    marker = spellings(comments, "marker")
    return [
        {
            "pattern": linear(f"^{directive_form(marker, group)}{REASON_TAIL}$", f"{DIRECTIVES} spellings", cap),
            STEPS: cap,
            "languages": group.get("languages"),
            "position": group.get("position"),
        }
        for group in declaration(data, languages, cap)[DIRECTIVES]
    ]


def declares(entries: list, comment: str, spot: tuple, held: set) -> bool:
    """
    Args:
        entries: declared_comment() of the repository.
        comment: Text of a real comment.
        spot: Its 0-based line, its column and the lines of the file.
        held: ast-grep languages of the file.

    Returns:
        True where the comment is a directive of a group that names the
        file's language or none, standing where the group lets it stand.
    """
    line, column, lines = spot
    return any(
        (entry["languages"] is None or held & set(entry["languages"]))
        and searches(entry["pattern"], comment, entry[STEPS])
        and (entry["position"] is None or at_place(entry["position"], line, column, lines))
        for entry in entries
    )
