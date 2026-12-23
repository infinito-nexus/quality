import re
from dataclasses import dataclass, field

TARGET = re.compile(r"(?P<name>[A-Za-z][A-Za-z0-9_-]*)\s*:(?!:*=)")
ASSIGNMENT = re.compile(r"(?:(?:export|override|private)[ \t]+)*(?P<name>[A-Za-z0-9_.-]+)[ \t]*(?P<operator>\+|\?|!|:{1,3})?=(?P<value>.*)")
INCLUDE = re.compile(r"(?:-|s)?include[ \t]+(?P<paths>.+)")
DEFINITION = re.compile(r"[ \t]*(?:override[ \t]+)?define\b")
DEFINITION_END = re.compile(r"[ \t]*endef\b")
EVALUATION = re.compile(r"\$[({]eval[ \t]")
NESTING = re.compile(r"\$[({]|[(){}:=#;]")
REFERENCE = re.compile(r"\$[({]([A-Za-z0-9_.-]+)[)}]")
OPENERS = "({"
CLOSERS = ")}"
RECIPE = "\t"
RECIPE_PREFIX = ".RECIPEPREFIX"
SEARCH_PATH = "vpath "
CONTINUATION = "\\"
COMMENT = "#"
PHONY = ".PHONY"
DEFAULT_GOAL = ".DEFAULT_GOAL"
PATH_MARKS = ("/", ".")
NOCHECK = re.compile(r"[ \t]*#[ \t]*nocheck[ \t]*:")
SCHEMA = re.compile(r"[ \t]*#[ \t]*(?:(?:Usage|Example|Note|Param[ \t]+[A-Za-z_][A-Za-z0-9_-]*)[ \t]*:[ \t]+\S|Param:[ \t]+[A-Za-z_][A-Za-z0-9_-]*(?:[ \t]+\([^()]*\))?[ \t]+-[ \t]+\S)")


@dataclass
class Rule:
    """
    Args:
        line: Line of the rule, counted from 1.
        names: The targets it spells out, each with its line.
        needs: The words of its prerequisites.
        recipe: The lines of its recipe.
    """

    line: int
    names: list
    needs: list
    recipe: list = field(default_factory=list)


def logical_lines(lines: list) -> list:
    """
    Args:
        lines: The lines of a Makefile.

    Returns:
        (index, pieces) per line make reads, a line continued by a trailing
        backslash holding every piece of it.
    """
    found = []
    continued = False
    for index, line in enumerate(lines):
        if continued:
            found[-1][1].append(line.removesuffix(CONTINUATION))
        else:
            found.append((index, [line.removesuffix(CONTINUATION)]))
        continued = line.endswith(CONTINUATION)
    return found


def outer_marks(line: str) -> list:
    """
    Args:
        line: One piece of a Makefile.

    Returns:
        The match of each `:`, `=`, `#` and `;` outside every `$( )`.
    """
    found, depth = [], 0
    for mark in NESTING.finditer(line):
        text = mark.group()
        if text[-1] in OPENERS:
            depth += 1
        elif text in CLOSERS:
            depth = max(depth - 1, 0)
        elif depth == 0:
            found.append(mark)
    return found


def split_rule(line: str) -> tuple | None:
    """
    Args:
        line: One piece of a Makefile outside a recipe.

    Returns:
        The text before the colon of a rule and the text after it, both
        without a comment, or None where the line opens no rule; a colon or
        `=` inside `$( )` counts for neither.
    """
    marks = outer_marks(line)
    colon = marks[0].start() if marks and marks[0].group() == ":" else 0
    if not line[:colon].strip():
        return None
    stop = next((mark.start() for mark in marks if mark.group() == COMMENT), len(line))
    needs = line[colon:stop].lstrip(":")
    return None if needs.startswith("=") else (line[:colon], needs)


class Makefile:
    """
    Args:
        text: Content of a Makefile.

    Attributes:
        lines: Its lines.
        targets: (name, line) per rule whose first target is named like a
            command, in file order, target-specific variables left out.
        rules: Every Rule, target-specific variables left out.
        phony: (word, line) per word of its .PHONY lines.
        alone: Per name a .PHONY statement of its own declares the line the
            name stands on.
        settings: Every line that sets a variable for a target alone.
        values: Per variable the text its assignments give it.
        variables: Every variable it assigns or reads.
        includes: The words of its include lines.
        evaluates: Whether an `$(eval …)` may define more targets.
    """

    def __init__(self, text: str):
        self.lines = [line.removesuffix("\r") for line in text.split("\n")]
        self.targets, self.rules, self.phony, self.includes = [], [], [], []
        self.alone, self.values, self.settings = {}, {}, set()
        self.variables = set(REFERENCE.findall(text))
        self.evaluates = EVALUATION.search(text) is not None
        self.prefix = RECIPE
        defining = False
        for index, pieces in logical_lines(self.lines):
            if defining or DEFINITION.match(pieces[0]):
                defining = DEFINITION_END.match(pieces[0]) is None
            elif pieces[0].startswith(self.prefix):
                self.add_recipe(pieces)
            elif not pieces[0].lstrip().startswith((COMMENT, SEARCH_PATH)):
                self.add_line(index + 1, pieces)
        self.variables.update(self.values)

    def add_recipe(self, pieces: list) -> None:
        if self.rules:
            self.rules[-1].recipe += pieces

    def add_line(self, line: int, pieces: list) -> None:
        assigned = ASSIGNMENT.fullmatch(pieces[0])
        included = INCLUDE.match(pieces[0])
        if assigned is not None:
            self.values.setdefault(assigned["name"], []).extend([assigned["value"], *pieces[1:]])
            if assigned["name"] == RECIPE_PREFIX:
                self.prefix = assigned["value"].strip()[:1] or RECIPE
        elif included is not None:
            self.includes += uncommented([included["paths"], *pieces[1:]])
        else:
            self.add_rule(line, pieces)

    def add_rule(self, line: int, pieces: list) -> None:
        opened = next((place for place, piece in enumerate(pieces) if split_rule(piece) is not None), None)
        if opened is None:
            return
        head, needs = split_rule(pieces[opened])
        names = placed([*pieces[:opened], head], line)
        rest = [needs, *pieces[opened + 1 :]]
        if names[0][0] == PHONY:
            words = placed(rest, line + opened)
            self.phony += words
            self.alone.update(words if len(words) == 1 else [])
        elif ASSIGNMENT.fullmatch(needs.strip()) is None:
            target = TARGET.match(pieces[0])
            self.targets += [] if target is None else [(target["name"], line)]
            prerequisites, _, inline = " ".join(rest).partition(";")
            self.rules.append(Rule(line, names, prerequisites.split(), [inline] if inline.strip() else []))
        else:
            self.settings.update(range(line, line + len(pieces)))

    def words(self, word: str) -> list | None:
        """
        Args:
            word: A word of a target or .PHONY line.

        Returns:
            The names it stands for: itself, or the words of the variable
            that is all of it; None where the file does not tell.
        """
        if "$" not in word:
            return [word]
        reference = REFERENCE.fullmatch(word)
        values = self.values.get(reference[1]) if reference else None
        if values is None or any("$" in value for value in values):
            return None
        return [name for value in values for name in uncommented([value])]


def placed(pieces: list, line: int) -> list:
    """
    Args:
        pieces: The pieces of a continued line.
        line: Line of the first one.

    Returns:
        (word, line) per word of them, comments left out.
    """
    return [(word, line + place) for place, piece in enumerate(pieces) for word in uncommented([piece])]


def uncommented(pieces: list) -> list:
    return [word for piece in pieces for word in piece.split(COMMENT)[0].split()]


def names_a_path(word: str) -> bool:
    """
    Args:
        word: A target with `$( )` or `%` in it.

    Returns:
        Whether the text around them holds a `/` or `.`, so it can only stand
        for a path, never for a name like `build`.
    """
    literal = REFERENCE.sub("", word)
    return "$" not in literal and any(mark in literal for mark in PATH_MARKS)


def unsorted_targets(text: str) -> list:
    """
    Args:
        text: Content of a Makefile.

    Returns:
        The line of each target that stands behind one its name sorts
        before. The first target of a file without .DEFAULT_GOAL is what a
        bare `make` runs, so it may stand first under any name.
    """
    makefile = Makefile(text)
    targets = makefile.targets if DEFAULT_GOAL in makefile.values else makefile.targets[1:]
    rows, highest = [], ""
    for name, line in targets:
        if name < highest:
            rows.append(line)
        highest = max(highest, name)
    return rows


def comment_block(lines: list, index: int) -> list:
    """
    Args:
        lines: The lines of a Makefile.
        index: Index of the line that defines a target.

    Returns:
        The index of each comment line directly above it, waivers left out,
        from top to bottom.
    """
    first = index
    while first and lines[first - 1].lstrip().startswith(COMMENT):
        first -= 1
    return [place for place in range(first, index) if NOCHECK.match(lines[place]) is None]


def comment_schema(text: str) -> list:
    """
    Args:
        text: Content of a Makefile.

    Returns:
        The line of each comment line above a target that breaks the block
        the convention asks for: one line that says what the target does,
        then only `Usage:`, `Example:`, `Note:`, `Param <name>:` and
        `Param: <name> - ` lines.
        A target its own `.PHONY` line declares is one more where that line
        does not stand directly above the block, but for lines that set a
        variable for a target.
    """
    makefile = Makefile(text)
    rows = set()
    for name, line in makefile.targets:
        block = comment_block(makefile.lines, line - 1)
        rows.update(place + 1 for place in misfits(makefile.lines, block))
        above = line - 2
        while above >= 0 and (above + 1 in makefile.settings or makefile.lines[above].lstrip().startswith(COMMENT)):
            above -= 1
        if name in makefile.alone and makefile.alone[name] != above + 1:
            rows.add(line)
    return sorted(rows)


def misfits(lines: list, block: list) -> list:
    """
    Args:
        lines: The lines of a Makefile.
        block: comment_block() of one target.

    Returns:
        The first line of the block where it already carries a marker, so no
        description opens the block, else each later line without one.
    """
    if block and SCHEMA.match(lines[block[0]]):
        return block[:1]
    return [place for place in block[1:] if SCHEMA.match(lines[place]) is None]
