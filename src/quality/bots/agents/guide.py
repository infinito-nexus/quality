import re
from pathlib import Path

from quality import QualityError
from quality.bots.agents.switch import PATH

EXPORT = "agents"
GUIDE = "AGENTS.md"
POINTERS = ("CLAUDE.md", "GEMINI.md")
TEXT_FILE = "agents.md"
TITLE = b"# Agent Guide\n"
BOM = b"\xef\xbb\xbf"
BEGIN = b"<!-- quality export agents: begin, change nothing down to the end mark -->"
END = b"<!-- quality export agents: end -->"
MARK = re.compile(rb"(?m)(?:^|(?<=^\xef\xbb\xbf))<!-- quality export agents: [^\n]*?-->(?=\r?$)")
OPENING = re.compile(
    rb"(?m)(?:\xef\xbb\xbf)?(?:---\r?\n(?:(?!---\r?$)[^\n]*\n)*---\r?(?:\n|\Z))?"
    rb"(?:(?:[ \t]*(?:\r?\n|<!--(?:(?!-->)[\s\S])*-->))* {0,3}#[ \t][^\n]*(?:\n|\Z))?"
)
TITLE_LINE = re.compile(rb"(?:\xef\xbb\xbf)?#[ \t]")
POINTER = re.compile(rb"(?:\xef\xbb\xbf)?(?:(?:[Ff]ollow|[Rr]ead|[Ss]ee) )?(?:@(?:\./)?AGENTS\.md|`?(?:\./)?AGENTS\.md`?|\[`?AGENTS\.md`?\]\((?:\./)?AGENTS\.md\))\.?")
WRITE = "run `quality export agents --write`"


def common_part(rules_dir: Path) -> bytes:
    """
    Args:
        rules_dir: Directory holding the rule data.

    Returns:
        The common part of every agent guide between its two marks.

    Raises:
        QualityError: The rule data does not hold it.
    """
    text = rules_dir / TEXT_FILE
    if not text.is_file():
        raise QualityError(f"{rules_dir} holds no {TEXT_FILE}, the common part of every {GUIDE}")
    return b"\n\n".join((BEGIN, text.read_bytes().strip(), END))


def marked(data: bytes) -> tuple | None:
    """
    Args:
        data: Content of a guide.

    Returns:
        The offsets where its first mark starts and its second one ends, None
        without a mark.

    Raises:
        QualityError: Its marks are not one begin mark and an end mark behind
            it.
    """
    marks = list(MARK.finditer(data))
    if not marks:
        return None
    if [mark[0] == END for mark in marks] != [False, True]:
        raise QualityError(f"{GUIDE} must hold one begin and one end mark of `quality export agents` in this order, not {len(marks)}: delete them and what stands between them, then {WRITE}")
    return marks[0].start(), marks[1].end()


def placed(data: bytes | None, part: bytes) -> bytes:
    """
    Args:
        data: Content of a guide, or None without one.
        part: The common_part().

    Returns:
        The guide with the part in place of the one it holds, else behind its
        title, or at the top without one, front matter staying first;
        every other byte stays.

    Raises:
        QualityError: See marked().
    """
    if data is None:
        return TITLE + b"\n" + part + b"\n"
    held = marked(data)
    if held is not None:
        return data[: held[0]] + part + data[held[1] :]
    end = OPENING.match(data).end()
    head, rest = data[:end], data[end:]
    before = b"" if head in (b"", BOM) else b"\n" if head.endswith(b"\n") else b"\n\n"
    after = b"\n" if not rest or rest.startswith((b"\n", b"\r\n")) else b"\n\n"
    return head + before + part + after + rest


def faults(files, read, part: bytes) -> list:
    """
    Args:
        files: The paths of one side.
        read: Function from one of them to its bytes.
        part: The common_part().

    Returns:
        (path, what is wrong) of its AGENTS.md without the current common part
        and of each other guide that says more than where AGENTS.md lies.
    """
    found = [(name, f"says more than where {GUIDE} lies; move the rest there") for name in POINTERS if name in files and not points(read(name))]
    if GUIDE not in files:
        return [(PATH, f"{GUIDE} is missing; {WRITE}"), *found]
    data = read(GUIDE)
    try:
        held = marked(data)
    except QualityError as error:
        return [(GUIDE, str(error)), *found]
    if held is None:
        return [(GUIDE, f"lacks the common part; {WRITE}"), *found]
    if data[slice(*held)].replace(b"\r\n", b"\n") != part:
        return [(GUIDE, f"holds another common part than this release; {WRITE}"), *found]
    return found


def points(data: bytes) -> bool:
    """
    Args:
        data: Content of a CLAUDE.md or GEMINI.md, or the target of a link.

    Returns:
        Whether it holds nothing but a title and one line that names
        AGENTS.md.
    """
    lines = [line.strip() for line in data.splitlines() if line.strip()]
    named = lines[1:] if lines and TITLE_LINE.match(lines[0]) else lines
    return len(named) == 1 and POINTER.fullmatch(named[0]) is not None
