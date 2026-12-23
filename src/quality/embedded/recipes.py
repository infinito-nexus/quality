import bisect
import json
import re

from quality.embedded.shell import argv_findings, embedded_bodies

RECIPE = "\t"
CONTINUATION = "\\"
MAKE_VARIABLE = re.compile(r"(?<!\$)\$[({]([A-Za-z_]\w*)[)}]")
INLINE_RECIPE = re.compile(r"[^\t#:;=][^#:;=]*::?(?![:=])[^#;=]*;")
RUN = re.compile(r"\A[ \t]*RUN\b", re.IGNORECASE)
HEREDOC = re.compile(r"""(?<!<)<<(?!<)-?[ \t]*(["']?)([A-Za-z_][\w.-]*)\1""")
COMMENT = "#"


def make_recipes(text: str) -> str:
    """
    Args:
        text: Content of a Makefile.

    Returns:
        The shell its recipes hand to the shell, line for line: every line
        outside a recipe blank, a variable such as `$(PYTHON)` as its name
        in lowercase, so it reads as the interpreter it names, and `$$` as
        `$`.
    """
    kept = []
    continued = False
    for line in text.split("\n"):
        recipe = recipe_part(line, continued)
        continued = recipe is not None and recipe.rstrip().endswith(CONTINUATION)
        kept.append("" if recipe is None else MAKE_VARIABLE.sub(lambda found: found[1].lower(), recipe).replace("$$", "$"))
    return "\n".join(kept)


def recipe_part(line: str, continued: bool) -> str | None:
    """
    Args:
        line: A line of a Makefile.
        continued: Whether the line before continues a recipe line.

    Returns:
        The recipe the line holds: all of a tab-prefixed or continued line,
        the text after `;` on a rule's target line, else None.
    """
    if continued or line.startswith(RECIPE):
        return line
    inline = INLINE_RECIPE.match(line)
    return line[inline.end() :] if inline else None


def dropped_line(line: str) -> bool:
    return not line.strip() or line.lstrip().startswith(COMMENT)


def instruction_end(lines: list, start: int) -> int:
    """
    Args:
        lines: Lines of a Dockerfile.
        start: Index of a line opening an instruction.

    Returns:
        Index of its last line, comment and empty lines inside its
        continuation passed over as Docker drops them.
    """
    end = start
    continued = lines[start].rstrip().endswith(CONTINUATION)
    while end + 1 < len(lines) and continued:
        end += 1
        if not dropped_line(lines[end]):
            continued = lines[end].rstrip().endswith(CONTINUATION)
    return end


def terminator_index(lines: list) -> dict:
    """
    Args:
        lines: Lines of a Dockerfile.

    Returns:
        Per stripped line text the ascending indexes of the lines that read
        it, built in one pass so a delimiter search is a bisect.
    """
    places = {}
    for place, line in enumerate(lines):
        places.setdefault(line.strip(), []).append(place)
    return places


def terminator(places: dict, start: int, delimiter: str) -> int | None:
    """
    Args:
        places: Lines by stripped text, see terminator_index().
        start: Index the search starts at.
        delimiter: Heredoc delimiter to find.

    Returns:
        Index of the first line from start that is the delimiter, else None.
    """
    found = places.get(delimiter, ())
    at = bisect.bisect_left(found, start)
    return found[at] if at < len(found) else None


def run_script(lines: list, start: int, places: dict) -> tuple:
    """
    Args:
        lines: Lines of a Dockerfile.
        start: Index of a line opening a RUN instruction.
        places: Lines by stripped text, see terminator_index().

    Returns:
        The script the instruction runs, its heredoc bodies where it opens
        any and each closes, else its own text after RUN with its
        continuation lines but without comment or empty lines, and the index
        of the line after it.
    """
    end = instruction_end(lines, start)
    kept = [line for line in lines[start : end + 1] if not dropped_line(line)]
    instruction = RUN.sub("", "\n".join(kept), count=1)
    delimiters = [found[1] for found in HEREDOC.findall(instruction)]
    bodies = []
    place = end + 1
    for delimiter in delimiters:
        close = terminator(places, place, delimiter)
        if close is None:
            return instruction, end + 1
        bodies += lines[place:close]
        place = close + 1
    return ("\n".join(bodies), place) if delimiters else (instruction, end + 1)


def instructions(text: str) -> list:
    """
    Args:
        text: Content of a Dockerfile.

    Returns:
        (line, opening, script) per instruction: the line it opens on, the
        text of that line and what it says, see run_script(). The heredoc
        bodies of an instruction hold no instruction of their own.
    """
    lines = text.split("\n")
    found = []
    places = terminator_index(lines)
    index = 0
    while index < len(lines):
        if dropped_line(lines[index]):
            index += 1
            continue
        script, after = run_script(lines, index, places)
        found.append((index + 1, lines[index], script))
        index = after
    return found


def run_bodies(text: str) -> list:
    """
    Args:
        text: Content of a Dockerfile.

    Returns:
        (line, script) per RUN instruction, see run_script(); the heredoc
        bodies of other instructions are passed over as data.
    """
    return [(row, script) for row, opening, script in instructions(text) if RUN.match(opening)]


def exec_form(script: str) -> list | None:
    """
    Args:
        script: A RUN script, see run_script().

    Returns:
        The words of an exec-form instruction as Docker decodes its JSON
        array, else None.
    """
    try:
        argv = json.loads(script.replace(CONTINUATION + "\n", ""))
    except ValueError:
        return None
    return argv if isinstance(argv, list) and all(isinstance(word, str) for word in argv) else None


def dockerfile_bodies(text: str) -> list:
    """
    Args:
        text: Content of a Dockerfile.

    Returns:
        The bodies its text hands to an interpreter, see embedded_bodies(),
        and those of each exec-form RUN instruction's decoded words, see
        argv_findings().
    """
    found = embedded_bodies(text, 1, 1)
    for row, script in run_bodies(text):
        argv = exec_form(script)
        found += [] if argv is None else argv_findings(argv, row)
    return found
