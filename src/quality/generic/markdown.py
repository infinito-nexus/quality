import posixpath
import re

from quality.generic.documents.inline import code_ranges
from quality.kinds import blank_spans

LINE_BREAK = re.compile(r"\r?\n")
BLOCK_BREAK = re.compile(r"\n(?=[ \t]*(?:\n|[>#|]|(?:[-*+]|\d{1,9}[.)])[ \t]))")
CONTAINER = re.compile(r"(?:[ \t]*(?:>|[-*+][ \t]|\d{1,9}[.)][ \t]))*[ \t]*")
FENCE = re.compile(r"`{3,}(?=[^`]*$)|~{3,}")
COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.DOTALL)
LINK_MIDDLE = "]("
LINK = re.compile(r"!?\[[^\[\]]*\]\(([^()]*(?:\([^()]*\)[^()]*)*)\)")
CODE_SPAN = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)")
SKIPPED = ("http://", "https://", "//", "mailto:", "tel:", "ftp://", "ssh://")
PLACEHOLDER = frozenset("<>{}*$|")


def prose_lines(text: str) -> list:
    """
    Args:
        text: A Markdown document.

    Returns:
        (line number, line) of every line outside a fenced code block, the
        fence lines left out.
    """
    found = []
    fence = None
    for number, line in enumerate(LINE_BREAK.split(text), start=1):
        if fence is not None:
            mark = line.lstrip(" \t>").rstrip()
            fence = None if mark.startswith(fence) and not mark.strip(fence[0]) else fence
        elif opening := FENCE.match(line, CONTAINER.match(line).end()):
            fence = opening[0]
        else:
            found.append((number, line))
    return found


def linked_lines(text: str) -> list:
    """
    Args:
        text: A Markdown document.

    Returns:
        (line number, line) of every line, its code and its comments blanked.
        A code span may run over the lines of its paragraph.
    """
    lines = [""] * (text.count("\n") + 1)
    for number, line in prose_lines(text):
        lines[number - 1] = line
    prose = "\n".join(blank_spans(block, code_ranges(block)) for block in BLOCK_BREAK.split("\n".join(lines)))
    shown = blank_spans(prose, [found.span() for found in COMMENT.finditer(prose)])
    return list(enumerate(shown.split("\n"), start=1))


def destination(raw: str) -> str:
    """
    Args:
        raw: Text between the parentheses of a link.

    Returns:
        The file and anchor it names, without a title and without the angle
        brackets around it.
    """
    text = raw.strip()
    if text.startswith("<"):
        return text[1:].partition(">")[0]
    first, _, rest = text.partition(" ")
    return first if rest.lstrip()[:1] in ("'", '"') else text


def link_targets(text: str) -> list:
    """
    Args:
        text: A Markdown document.

    Returns:
        (line, destination) of each inline link and image outside code blocks,
        code spans and comments.
    """
    lines = linked_lines(text) if LINK_MIDDLE in text else []
    return [(number, destination(found[1])) for number, line in lines if LINK_MIDDLE in line for found in LINK.finditer(line)]


def resolved(folder: str, target: str) -> str:
    """
    Args:
        folder: Folder of the document, `` for the root.
        target: A path, a leading `/` meaning the root.

    Returns:
        The path it names in the repository; one that leaves it starts
        with `..`.
    """
    return posixpath.normpath(target.lstrip("/") if target.startswith("/") else posixpath.join(folder, target))


def standing(path: str, files: set, folders: set, index_pages: list) -> bool:
    """
    Args:
        path: A repository path, see resolved().
        files: Every file of the repository.
        folders: Every folder of the repository, `.` for the root.
        index_pages: File names that stand in for a folder.

    Returns:
        Whether it is a file, or a folder holding one of the index pages.
    """
    if path in files:
        return True
    return path in folders and any(posixpath.join(path, name) in files for name in index_pages)


def checkable(target: str) -> bool:
    if not target or target.startswith("#") or target.startswith(SKIPPED):
        return False
    stripped = target.split("#", maxsplit=1)[0]
    return not (stripped and all(char in "./" for char in stripped))


def broken_links(text: str, folder: str, tree: tuple, index_pages: list) -> list:
    """
    Args:
        text: A Markdown document.
        folder: Its folder in the repository, `` for the root.
        tree: The files and the folders of the repository.
        index_pages: File names that stand in for a folder.

    Returns:
        The line of each relative or root-absolute link or image whose
        target is no file and no folder with an index page.
    """
    rows = []
    for number, target in link_targets(text):
        path = target.split("#", maxsplit=1)[0]
        if checkable(target) and path and not standing(resolved(folder, path), *tree, index_pages):
            rows.append(number)
    return rows


def candidate(span: str) -> bool:
    text = span.strip()
    if "/" not in text or PLACEHOLDER & set(text) or " " in text or text.startswith("/"):
        return False
    return text.strip("./") != ""


def unlinked_paths(text: str, folder: str, tree: tuple, index_pages: list) -> list:
    """
    Args:
        text: A Markdown document.
        folder: Its folder in the repository, `` for the root.
        tree: As for broken_links().
        index_pages: File names that stand in for a folder.

    Returns:
        The line of each inline code span, outside a link, that names a
        folder holding one of the index pages.
    """
    files, folders = tree
    rows = []
    for number, line in prose_lines(text):
        for match in CODE_SPAN.finditer(LINK.sub("", line)):
            span = match.group(2)
            path = resolved(folder, span.strip().rstrip("/"))
            if candidate(span) and path in folders and standing(path, files, folders, index_pages):
                rows.append(number)
    return rows
