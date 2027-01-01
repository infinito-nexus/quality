import itertools
import re
from dataclasses import dataclass, field, replace

from quality.generic.documents.changelog import PLANNED, PUNCTUATION, RELEASE, plain
from quality.generic.documents.inline import Hidden
from quality.generic.documents.markup.blocks import LISTED
from quality.generic.documents.markup.emoji import bare
from quality.generic.documents.markup.links import definitions
from quality.generic.documents.releases.start import (
    NAME,
    age,
    first_release,
    text_of,
)
from quality.generic.markdown import text_lines
from quality.kinds import blank_spans

SECTION = re.compile(r"##?[ \t]")
HEADING = re.compile(r"#{3,6}[ \t]+")
LABEL_MARKS = " \t*_#"
COLON = ":"
TICK = "`"
NESTED = 2


@dataclass(frozen=True)
class Group:
    """
    Args:
        row: Its line.
        label: The words of that line without its colon.
        name: The group of the settings it stands for, None for another one.
        proper: Whether the line has the form of the settings: plain, with
            the emoji of the group and a colon.
        points: (line, texts) of each list item of the first level, with the
            lines that belong to it, code in a line as written.
        rest: (line, texts) of each other line.
    """

    row: int
    label: str
    name: str | None
    proper: bool
    points: list = field(default_factory=list)
    rest: list = field(default_factory=list)

    def gain(self, row: int, line: str) -> None:
        if self.points and line[:1] in " \t":
            self.points[-1][1].append(line)
        else:
            self.rest.append((row, [line]))

    def content(self) -> list:
        """
        Returns:
            (line, text) of each point, then of each other line.
        """
        return [(row, "\n".join(texts)) for row, texts in (*self.points, *self.rest)]


@dataclass(frozen=True)
class Entry:
    """
    Args:
        version: The release.
        row: The line of its heading.
        lines: (line, text) of each line below it, code in a line as written.
        opening: (line, text) of its first paragraph, None where it starts
            with a group or a list.
        groups: Its groups in their order.
        loose: How many points stand in front of the first group.
    """

    version: str
    row: int
    lines: list
    opening: tuple | None
    groups: list
    loose: int


def group_names(setting) -> dict:
    """
    Args:
        setting: Reader of the rule's settings.

    Returns:
        The name of each group an entry may have, in their order, to its
        emoji.
    """
    return {name: emoji for emoji, _, name in (group.partition(" ") for group in setting("groups"))}


def label_of(line: str) -> str:
    return line.strip(LABEL_MARKS).removesuffix(COLON).strip(LABEL_MARKS)


def group_of(row: int, line: str, names: dict) -> Group:
    """
    Args:
        row: The line of a group.
        line: Its text.
        names: Group name to its emoji.

    Returns:
        The Group, still without content.
    """
    label = label_of(line)
    words = label.lstrip("".join(char for char in label if not char.isalnum())).lower()
    name = next((name for name in names if name.lower() == words), None)
    return Group(row, label, name, name is not None and bare(line.rstrip()) == bare(f"{names[name]} {name}{COLON}"))


def point_start(line: str) -> int | None:
    """
    Args:
        line: A line of an entry.

    Returns:
        Where the text of a list item of the first level starts, None for
        any other line.
    """
    listed = LISTED.match(line)
    return listed.end() if listed and len(listed[1].expandtabs(4)) < NESTED else None


def follows_list(lines: list, index: int) -> bool:
    filled = (lines[place][1] for place in range(index + 1, len(lines)) if lines[place][1].strip())
    return LISTED.match(next(filled, "")) is not None


def stands_alone(lines: list, index: int) -> bool:
    above = index == 0 or not lines[index - 1][1].strip()
    below = index + 1 == len(lines) or not lines[index + 1][1].strip() or LISTED.match(lines[index + 1][1]) is not None
    return above and below


def starts_group(lines: list, index: int, names: dict) -> bool:
    """
    Args:
        lines: (line, text) of each line of an entry.
        index: One of them that is no list item.
        names: As for group_of().

    Returns:
        Whether it starts a group: it is a heading, it names a known one with
        a colon or in a paragraph of its own, or it ends in a colon and stands
        alone above a list.
    """
    line = lines[index][1]
    if HEADING.match(line):
        return True
    if line[:1] in " \t":
        return False
    known = group_of(0, line, names).name is not None
    if line.rstrip(LABEL_MARKS).endswith(COLON):
        return known or (stands_alone(lines, index) and follows_list(lines, index))
    return known and stands_alone(lines, index)


def entry_of(version: str, row: int, lines: list, written: list, names: dict) -> Entry:
    """
    Args:
        version: The release.
        row: The line of its heading.
        lines: (line, text) of each line below it, code and comments blanked.
        written: They with the code in a line as written.
        names: As for group_of().

    Returns:
        The Entry.
    """
    groups = []
    loose = 0
    for index, (number, line) in enumerate(lines):
        start = point_start(written[index][1])
        if start is not None and point_start(line) is not None:
            loose += not groups
            for group in groups[-1:]:
                group.points.append((number, [written[index][1][start:]]))
        elif line.strip() and starts_group(lines, index, names):
            groups.append(group_of(number, line, names))
        elif line.strip() and groups:
            groups[-1].gain(*written[index])
    return Entry(version, row, written, opening_of(lines, names), groups, loose)


def opening_of(lines: list, names: dict) -> tuple | None:
    """
    Args:
        lines: As for entry_of().
        names: As for group_of().

    Returns:
        (line, text) of the paragraph an entry starts with, None where a list
        or a group stands there.
    """
    first = next((index for index, (_, line) in enumerate(lines) if line.strip()), len(lines))
    told = itertools.takewhile(
        lambda index: lines[index][1].strip() and point_start(lines[index][1]) is None and not starts_group(lines, index, names),
        range(first, len(lines)),
    )
    text = "\n".join(lines[index][1] for index in told)
    return (lines[first][0], text) if text else None


def bounds(lines: list) -> list:
    """
    Args:
        lines: The lines of a changelog, code and comments blanked.

    Returns:
        (line, release) of each heading that ends an entry, the release None
        for one that starts none, such as the planned one.
    """
    found = []
    for row, line in enumerate(lines, start=1):
        release = RELEASE.match(line)
        if release and PLANNED not in line.lower():
            found.append((row, plain(release[1].rstrip(PUNCTUATION))))
        elif release or SECTION.match(line):
            found.append((row, None))
    return found


class Changelog:
    """
    Args:
        text: The changelog of a repository, each line break as one
            character.

    Attributes:
        lines: Its lines, code and comments blanked.
        written: They with the code in a line as written.
        defined: Its reference definitions.
        labels: Their labels.
        releases: (version, line of its heading, line behind its last one) of
            each release.
    """

    def __init__(self, text: str):
        prose = text_lines(text)
        hidden = Hidden(prose).ranges()
        self.lines = blank_spans(prose, hidden).split("\n")
        self.written = blank_spans(prose, [span for span in hidden if prose[span[0]] != TICK]).split("\n")
        self.defined = definitions("\n".join(self.lines))
        self.labels = frozenset(self.defined)
        ends = bounds(self.lines)
        behind = [*(row for row, _ in ends[1:]), len(self.lines) + 1][: len(ends)]
        self.releases = [(version, row, end) for (row, version), end in zip(ends, behind, strict=True) if version is not None]

    def entries(self, start: str, names: dict) -> list:
        """
        Args:
            start: The first release in the new form.
            names: Group name to its emoji.

        Returns:
            The Entry of each release from that one on.
        """
        return [
            entry_of(version, row, numbered(self.lines, row + 1, end), numbered(self.written, row + 1, end), names)
            for version, row, end in self.releases
            if age(version) >= age(start)
        ]


def numbered(lines: list, first: int, end: int) -> list:
    return [(row, lines[row - 1]) for row in range(first, end)]


def changelog_of(snapshot) -> Changelog:
    if NAME not in snapshot.document_cache:
        snapshot.document_cache[NAME] = Changelog(text_of(snapshot))
    return snapshot.document_cache[NAME]


def per_changelog(judge):
    """
    Args:
        judge: Function from the Changelog, a reader of the rule's settings
            and the snapshot to its Found.

    Returns:
        The judge from_release() takes, silent until the repository names
        its first release in the new form.
    """

    def check(snapshot, setting) -> list:
        return [] if first_release(snapshot) is None else judge(changelog_of(snapshot), setting, snapshot)

    return check


def per_entry(judge):
    """
    Args:
        judge: Function from an Entry, a reader of the rule's settings and
            the snapshot to its Found.

    Returns:
        The judge from_release() takes, which leaves out each release older
        than the first one in the new form and keeps the findings of one
        release apart from those of another.
    """

    def check(changelog: Changelog, setting, snapshot) -> list:
        key = (NAME, Entry.__name__)
        if key not in snapshot.document_cache:
            snapshot.document_cache[key] = changelog.entries(first_release(snapshot), group_names(setting))
        return [replace(found, key=f"{entry.version} {found.key}") for entry in snapshot.document_cache[key] for found in judge(entry, setting, snapshot)]

    return per_changelog(check)
