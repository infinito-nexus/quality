import json
import re
from bisect import bisect_right

RESERVED = frozenset({0, 65534})
CONTINUATION = "\\"
COMMENT = "#"
ACCOUNT_TOOLS = frozenset({"groupadd", "addgroup", "useradd", "adduser", "groupmod", "usermod"})
OWNER_TOOLS = frozenset({"chown", "chgrp"})
INSTALL_TOOL = "install"
SEPARATORS = ";&|\n"
SHELLS = frozenset({"sh", "bash", "ash", "dash", "zsh"})
SHELL_COMMAND = re.compile(r"-[A-Za-z]{0,8}c[A-Za-z]{0,8}")
OPTION_SIGNS = ("-", "+")
VALUED_OPTIONS = frozenset({"-o", "+o", "-O", "+O"})
SINGLE_QUOTE = "'"
QUOTES = "\"" + SINGLE_QUOTE
LITERAL = (SINGLE_QUOTE, COMMENT)
ESCAPE = "\\"
TOOL = re.compile(r"^\s*(?:(?i:RUN)(?:\s+--\S{1,512})*\s+)?(?:sudo\s+)?(?:\S{0,256}/)?(?P<tool>[\w-]{1,64})(?!\S)")
EXEC_FORM = re.compile(r"^\s*RUN(?:\s+--\S{1,512})*\s+(?=\[)", re.IGNORECASE)
COPYING = re.compile(r"^\s*(?:COPY|ADD)(?!\S)", re.IGNORECASE)
HEREDOC = re.compile(r"<<(?P<dash>-?)(?P<quote>[\"']?)(?P<word>\w{1,64})(?P=quote)")
TABS = "\t"
SPACE = re.compile(r"\s")
MASK = "\x00"
LINE_END = "\r\n"
ACCOUNT_FLAG = re.compile(r"(?<!\S)(?:-[ug](?:\s+|=)?|--[ug]id(?:\s+|=))(?P<spec>\S{1,512})")
INSTALL_FLAG = re.compile(r"(?<!\S)(?:-[og](?:\s+|=)?|--(?:owner|group)(?:\s+|=))(?P<spec>\S{1,512})")
OWNER_ARGUMENT = re.compile(r"(?:\s+-\S{0,512})*\s+(?P<spec>[^\s-]\S{0,511})")
CHOWN_FLAG = re.compile(r"(?<!\S)--chown=(?P<spec>\S{1,512})")
USER = re.compile(r"^\s*USER\s+(?P<spec>\S{1,512})", re.IGNORECASE)
NUMBER = re.compile(r"\d{1,10}")


def copied_heredoc(parts: list) -> tuple | None:
    """
    Args:
        parts: Text of each line of one instruction.

    Returns:
        (delimiter, strip_tabs) of the heredoc a COPY or ADD instruction
        opens, whose body is file content and no instruction; strip_tabs
        is true for `<<-`, which alone lets leading tabs precede the
        delimiter. None without such a heredoc.
    """
    text = "".join(parts)
    heredoc = HEREDOC.search(text) if COPYING.match(text) else None
    return None if heredoc is None else (heredoc.group("word"), bool(heredoc.group("dash")))


def closes(line: str, closing: tuple) -> bool:
    """
    Args:
        line: A line inside a heredoc body.
        closing: (delimiter, strip_tabs) of copied_heredoc.

    Returns:
        Whether the line is the heredoc's delimiter line in its form.
    """
    word, strip_tabs = closing
    text = line.rstrip(LINE_END)
    return (text.lstrip(TABS) if strip_tabs else text) == word


def instructions(lines: list) -> list:
    """
    Args:
        lines: Lines of a Dockerfile.

    Returns:
        (rows, parts) per instruction: the line numbers it spans, joined by a
        trailing backslash, and the text of each without that backslash; a
        comment line names nothing and joins nothing, an empty line inside a
        continuation keeps it open, and the body of a COPY or ADD heredoc is
        skipped up to its delimiter.
    """
    found = []
    rows, parts = [], []
    closing = None
    for row, line in enumerate(lines, 1):
        if closing is not None:
            closing = None if closes(line, closing) else closing
            continue
        if line.lstrip().startswith(COMMENT) or (parts and not line.strip()):
            continue
        text = line.rstrip()
        rows.append(row)
        parts.append(text.removesuffix(CONTINUATION))
        if not text.endswith(CONTINUATION):
            found.append((rows, parts))
            closing = copied_heredoc(parts)
            rows, parts = [], []
    if parts:
        found.append((rows, parts))
    return found


def spec_ids(spec: str) -> list:
    """
    Args:
        spec: An owner spec as `N`, `N:N`, `N:` or `:N`, quoted or not.

    Returns:
        Each numeric id the spec spells, the RESERVED ids of root and nobody
        left out; a `$VAR` or `${VAR}` reference or a name spells none.
    """
    numbers = [int(part) for part in spec.strip(QUOTES).split(":") if NUMBER.fullmatch(part)]
    return [number for number in numbers if number not in RESERVED]


def breaks_word(char: str, literal: bool, quote: str | None) -> bool:
    """
    Args:
        char: Character just read.
        literal: Whether a backslash escaped it.
        quote: The quote or comment open after it, else None.

    Returns:
        Whether char ends a word, so a `#` right after it opens a comment:
        unescaped whitespace or a separator outside quotes. A `#` after
        `a#`, `$` or the escaped space of `a\\ ` is text.
    """
    return not literal and quote is None and (char.isspace() or char in SEPARATORS)


def opens_quote(char: str, boundary: bool) -> bool:
    """
    Args:
        char: Character outside quotes and comments.
        boundary: Whether the character before it ended a word.

    Returns:
        Whether char opens a quote, or a comment as a `#` at a word start.
    """
    return char in QUOTES or (char == COMMENT and boundary)


def ends_quote(char: str, quote: str) -> bool:
    """
    Args:
        char: Character inside an open quote or comment.
        quote: The quote mark, or `#` for a comment.

    Returns:
        Whether char closes it: the same quote mark, a line end for a comment.
    """
    return char in LINE_END if quote == COMMENT else char == quote


def quoted(text: str) -> list:
    """
    Args:
        text: Shell text.

    Returns:
        Per character, whether it sits between quotes or in a comment; the
        quote marks and the `#` themselves do not. A backslash outside single
        quotes and comments escapes the next character, so `it\\'s` or `\\"`
        opens or closes no quote. A comment runs to the line end, and a quote
        mark or a backslash inside it does nothing.
    """
    flags, quote, escaped, boundary = [], None, False, True
    for char in text:
        literal, opens = escaped, False
        if escaped:
            escaped = False
        elif char == ESCAPE and quote not in LITERAL:
            escaped = True
        elif quote is None:
            opens = opens_quote(char, boundary)
            quote = char if opens else None
        elif ends_quote(char, quote):
            quote = None
        flags.append(quote is not None and not opens)
        boundary = breaks_word(char, literal, quote)
    return flags


def shell_commands(text: str) -> list:
    """
    Args:
        text: Shell text of one instruction.

    Returns:
        (offset, text) of each command between `;`, `&`, `|` and line
        breaks outside quotes and comments, so an operator inside a quoted
        argument or a comment splits nothing.
    """
    found, start = [], 0
    for index, (char, inside) in enumerate(zip(text, quoted(text))):
        if char in SEPARATORS and not inside:
            found.append((start, text[start:index]))
            start = index + 1
    found.append((start, text[start:]))
    return found


def masked(text: str) -> str:
    """
    Args:
        text: One shell command.

    Returns:
        The command with each whitespace between quotes or in a comment
        masked, at the same offsets, so a quoted argument's or a comment's
        content never reads as a flag while a quoted flag value still does.
    """
    return "".join(MASK if inside and SPACE.match(char) else char for char, inside in zip(text, quoted(text)))


def shell_script(arguments: list) -> str | None:
    """
    Args:
        arguments: Decoded argument array of an exec-form RUN.

    Returns:
        The script a shell runs with -c, found among its leading options
        alone or combined (`-c`, `-e -c`, `-ec`, `-lc`, `-o pipefail -c`),
        else None.
    """
    if not arguments or arguments[0].rsplit("/", 1)[-1] not in SHELLS:
        return None
    index = 1
    while index < len(arguments) and arguments[index].startswith(OPTION_SIGNS):
        option = arguments[index]
        if SHELL_COMMAND.fullmatch(option):
            return arguments[index + 1] if index + 1 < len(arguments) else None
        index += 2 if option in VALUED_OPTIONS else 1
    return None


def commands(text: str) -> list:
    """
    Args:
        text: Text of one instruction.

    Returns:
        (offset, text) of each command it runs, all of an exec-form RUN at
        the array's offset: the shell_commands of the script its shell runs
        with -c, else its arguments as one command, whitespace inside an
        argument masked so its content never reads as a flag; the
        shell_commands of the text for the shell form. Each shell command
        is masked(), as quotes there delimit arguments.
    """
    exec_form = EXEC_FORM.match(text)
    if exec_form is not None:
        try:
            arguments = json.loads(text[exec_form.end() :])
        except (ValueError, RecursionError):
            arguments = None
        if isinstance(arguments, list) and all(isinstance(argument, str) for argument in arguments):
            script = shell_script(arguments)
            if script is not None:
                return [(exec_form.end(), masked(command)) for _, command in shell_commands(script)]
            return [(exec_form.end(), " ".join(SPACE.sub(MASK, argument) for argument in arguments))]
    return [(start, masked(command)) for start, command in shell_commands(text)]


def command_specs(text: str) -> list:
    """
    Args:
        text: One shell command of an instruction.

    Returns:
        Match of each owner spec the command names, by the flags of its tool:
        `-u`, `--uid`, `-g` and `--gid` of an account tool, `-o`, `--owner`,
        `-g` and `--group` of install, short flags with the value attached
        too, the first argument of chown and chgrp.
    """
    tool = TOOL.match(text)
    if tool is None:
        return []
    name = tool.group("tool")
    if name in ACCOUNT_TOOLS:
        return list(ACCOUNT_FLAG.finditer(text))
    if name == INSTALL_TOOL:
        return list(INSTALL_FLAG.finditer(text))
    if name in OWNER_TOOLS:
        argument = OWNER_ARGUMENT.match(text, tool.end())
        return [] if argument is None else [argument]
    return []


def instruction_ids(parts: list) -> list:
    """
    Args:
        parts: Text of each line of one instruction.

    Returns:
        (index of the line, id) for each numeric user or group id the
        instruction spells in an owner context: `USER`, `--chown=` of COPY
        and ADD, and the flags or argument of the tools command_specs names;
        the lines join without a separator, as Docker joins them.
    """
    starts, offset = [], 0
    for part in parts:
        starts.append(offset)
        offset += len(part)
    text = "".join(parts)
    user = USER.match(text)
    specs = [] if user is None else [(user.start("spec"), user.group("spec"))]
    if COPYING.match(text):
        specs += [(match.start("spec"), match.group("spec")) for match in CHOWN_FLAG.finditer(text)]
    for start, command in commands(text):
        specs += [(start + match.start("spec"), match.group("spec")) for match in command_specs(command)]
    return [(bisect_right(starts, start) - 1, number) for start, spec in specs for number in spec_ids(spec)]


def id_places(snapshot, paths: list) -> dict:
    """
    Args:
        snapshot: Snapshot holding the files.
        paths: Dockerfiles to read.

    Returns:
        Path to each numeric id the file spells in an owner context, to the
        line of every occurrence, a line once per occurrence.
    """
    snapshot.export(paths)
    places = {}
    for path in paths:
        for rows, parts in instructions(snapshot.lines(path)):
            for index, number in instruction_ids(parts):
                places.setdefault(path, {}).setdefault(number, []).append(rows[index])
    return places
