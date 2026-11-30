import re

RECIPE = "\t"
CONTINUATION = "\\"
MAKE_VARIABLE = re.compile(r"(?<!\$)\$[({]([A-Za-z_]\w*)[)}]")
RUN = re.compile(r"[ \t]*RUN\b", re.I)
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
        inside = continued or line.startswith(RECIPE)
        continued = inside and line.rstrip().endswith(CONTINUATION)
        kept.append(MAKE_VARIABLE.sub(lambda found: found[1].lower(), line).replace("$$", "$") if inside else "")
    return "\n".join(kept)


def comment_line(line: str) -> bool:
    return line.lstrip().startswith(COMMENT)


def instruction_end(lines: list, start: int) -> int:
    """
    Args:
        lines: Lines of a Dockerfile.
        start: Index of a line opening an instruction.

    Returns:
        Index of its last line, comment lines inside its continuation passed
        over as Docker drops them.
    """
    end = start
    last = start
    while end + 1 < len(lines) and lines[last].rstrip().endswith(CONTINUATION):
        end += 1
        last = last if comment_line(lines[end]) else end
    return end


def terminator(lines: list, start: int, delimiter: str) -> int | None:
    return next((place for place in range(start, len(lines)) if lines[place].strip() == delimiter), None)


def run_script(lines: list, start: int) -> tuple:
    """
    Args:
        lines: Lines of a Dockerfile.
        start: Index of a line opening a RUN instruction.

    Returns:
        The script the instruction runs, its heredoc bodies where it opens
        any and each closes, else its own text after RUN with its
        continuation lines but without comment lines, and the index of the
        line after it.
    """
    end = instruction_end(lines, start)
    kept = [line for line in lines[start : end + 1] if not comment_line(line)]
    instruction = RUN.sub("", "\n".join(kept), count=1)
    delimiters = [found[1] for found in HEREDOC.findall(instruction)]
    bodies = []
    place = end + 1
    for delimiter in delimiters:
        close = terminator(lines, place, delimiter)
        if close is None:
            return instruction, end + 1
        bodies += lines[place:close]
        place = close + 1
    return ("\n".join(bodies), place) if delimiters else (instruction, end + 1)


def run_bodies(text: str) -> list:
    """
    Args:
        text: Content of a Dockerfile.

    Returns:
        (line, script) per RUN instruction, see run_script().
    """
    lines = text.split("\n")
    found = []
    index = 0
    while index < len(lines):
        if RUN.match(lines[index]):
            script, after = run_script(lines, index)
            found.append((index + 1, script))
            index = after
        else:
            index += 1
    return found
