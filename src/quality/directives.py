from quality import QualityError
from quality.linearre import Automaton, Overworked
from quality.suppress import (
    DECLARATION_FILE,
    DIRECTIVES,
    PATTERN_STEPS,
    PATTERN_WORK,
    TRAILING,
    declaration,
    directive_form,
    linear,
    spellings,
)

REASON_TAIL = "(?:--\\s+\\S.*)?"


class Directives:
    """
    Args:
        entries: Directive groups, each with the `pattern` a whole comment
            matches and the `position` it may stand at, None for any.
        comments: Content of comments.yml, whose `pattern_steps` caps one
            pattern and whose `pattern_work` caps the steps computed for all
            comments this object is asked about.
    """

    def __init__(self, entries: list, comments: dict):
        self.entries = entries
        self.work = spellings(comments, PATTERN_WORK)
        self.automaton = Automaton(tuple(entry["pattern"] for entry in entries), spellings(comments, PATTERN_STEPS), self.work)

    def placed(self, comment: str, start: tuple, snapshot, path: str) -> list:
        """
        Args:
            comment: Text of a real comment.
            start: Its 0-based line and its column.
            snapshot: Snapshot holding the file.
            path: The file.

        Returns:
            The groups the comment is a directive of, standing where the
            group lets it stand.

        Raises:
            QualityError: The groups cost more steps than `pattern_work`.
        """
        try:
            found = self.automaton.matches(comment)
        except Overworked:
            raise QualityError(f"{path}:{start[0] + 1}: the directives of {DECLARATION_FILE} exceed pattern_work {self.work}") from None
        return [self.entries[number] for number in sorted(found) if at_place(self.entries[number]["position"], start, snapshot, path)]


def at_place(position, start: tuple, snapshot, path: str) -> bool:
    """
    Args:
        position: A group's `position`: `trailing`, the first and last lines
            it may stand on, or None for anywhere.
        start: 0-based line and column of the comment.
        snapshot: Snapshot holding the file.
        path: The file.

    Returns:
        True where a directive of that position may stand there.
    """
    line, column = start
    if position is None:
        return True
    if position == TRAILING:
        return snapshot.indent(path, line) < column
    return line < position["first"] or line >= len(snapshot.lines(path)) - position["last"]


def declared_comment(comments: dict, data: bytes | None, languages: set) -> Directives:
    """
    Args:
        comments: Content of the catalogue's comments.yml.
        data: Content of the repository's .quality/comments.yml, or None
            when it has none.
        languages: ast-grep languages a directive group may name.

    Returns:
        The declared groups, whose pattern a whole comment matches when it
        is the directive with or without a ` -- <reason>` tail, each with its
        `languages`, None when the group names none.

    Raises:
        QualityError: The declaration is malformed, as for declaration(), or
            a group's directive form has no linear-time match.
    """
    cap = spellings(comments, PATTERN_STEPS)
    marker = spellings(comments, "marker")
    entries = [
        {
            "pattern": linear(f"^{directive_form(marker, group)}{REASON_TAIL}$", f"{DIRECTIVES} spellings", cap),
            "languages": group.get("languages"),
            "position": group.get("position"),
        }
        for group in declaration(data, languages, cap)[DIRECTIVES]
    ]
    return Directives(entries, comments)
