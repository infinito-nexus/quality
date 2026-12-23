import re

from quality.gate import code_hit
from quality.kinds import mask_jinja

STYLE_TEXT = r"/\*.*?(?:\*/|\Z)|\"[^\"\n]*\"|'[^'\n]*'"
STYLE_BLANKS = re.compile(STYLE_TEXT, re.S)
SCSS_BLANKS = re.compile(rf"{STYLE_TEXT}|(?<![:(/])//[^\n]*", re.S)
SCSS = (".scss", ".scss.j2")
LINE_CONTENT = re.compile(r"[^\n]+")
STYLE_MARK = re.compile(r"[{};]")
VENDOR_PSEUDO = re.compile(r"(?<!:):-webkit-|::?-(?:moz|ms|o)-")
SELECTOR_MARK = re.compile(rf"[(),]|{VENDOR_PSEUDO.pattern}")
AT_RULE = "@"
JOIN_BEHIND = re.compile(r"'[ \t]*(~)[ \t]*[\w(]")
JOIN_BEFORE = re.compile(r"[\w)\]][ \t]*(~)[ \t]*'")
CHOICE_BEHIND = re.compile(r"'[ \t]+(if)[ \t]")
CHOICE_BEFORE = re.compile(r"[ \t](else)[ \t]+'")
LEAKS = ((JOIN_BEHIND, JOIN_BEFORE), (CHOICE_BEHIND, CHOICE_BEFORE))
JINJA_TAG = re.compile(rb"\{\{|\{%|\{#")
OWN_DELIMITERS = "#jinja2:"
PYTHON = "python"


def masked_style(text: str, path: str) -> str:
    """
    Args:
        text: Source of a style sheet or of its template.
        path: Its path.

    Returns:
        The text with every Jinja tag, comment and quoted text blanked, each
        character left at its line and column; `//` starts a comment in SCSS
        alone.
    """
    return (SCSS_BLANKS if path.endswith(SCSS) else STYLE_BLANKS).sub(lambda found: LINE_CONTENT.sub(lambda line: " " * len(line[0]), found[0]), mask_jinja(text))


def vendors(prelude: str) -> set:
    """
    Args:
        prelude: The selector list before a rule's `{`.

    Returns:
        Per selector the vendors whose prefixed pseudo it uses; one inside
        parentheses belongs to `:is()` or `:where()`, which forgive it.
    """
    found, current, depth = set(), set(), 0
    for mark in SELECTOR_MARK.finditer(prelude):
        text = mark[0]
        if text in "()":
            depth = max(depth + (1 if text == "(" else -1), 0)
        elif depth == 0 and text == ",":
            found.add(frozenset(current))
            current = set()
        elif depth == 0:
            current.add(text.strip(":-"))
    found.add(frozenset(current))
    return found


def mixed_vendor_lists(text: str, path: str) -> list:
    """
    Args:
        text: Source of a style sheet or of its template.
        path: Its path.

    Returns:
        The line of each selector list that holds the prefixed pseudo of one
        vendor beside a selector without it. Every browser accepts a
        `::-webkit-` element it does not know, so that one drops no rule.
    """
    source, rows, start, line = masked_style(text, path), [], 0, 1
    for mark in STYLE_MARK.finditer(source):
        prelude, first = source[start : mark.start()], line
        line, start = line + prelude.count("\n"), mark.end()
        if mark[0] != "{" or VENDOR_PSEUDO.search(prelude) is None or prelude.lstrip().startswith(AT_RULE):
            continue
        if len(vendors(prelude)) > 1:
            rows.append(first + prelude[: len(prelude) - len(prelude.lstrip())].count("\n"))
    return rows


def leaks(line: str) -> bool:
    """
    Args:
        line: A line of a template, its tags blanked.

    Returns:
        Whether it holds a piece of a Jinja expression as text, such as
        `(' ~ scope ~ ')` or `a' if x else 'b`.
    """
    for behind, before in LEAKS:
        first = behind.search(line)
        ends = [found.start(1) for found in before.finditer(line)] if first else []
        if ends and first.start(1) < ends[-1]:
            return True
    return False


def leaked_expressions(item, snapshot) -> list:
    """
    Args:
        item: Bound rule and the templates it judges.
        snapshot: Snapshot holding the files.

    Returns:
        One finding per line that leaks() names. Python writes both forms
        itself, and a template with delimiters of its own hides its tags.
    """
    hits = []
    for path in item.files:
        text = snapshot.data(path).decode("utf-8", "replace")
        if PYTHON in snapshot.kinds_of(path) or text.startswith(OWN_DELIMITERS):
            continue
        rows = [row for row, line in enumerate(mask_jinja(text).split("\n"), start=1) if "'" in line and leaks(line)]
        hits += [code_hit(item.binding.rule, path, row, "", snapshot) for row in rows]
    return hits


def without_tags(data: bytes) -> list:
    """
    Args:
        data: Content of a template.

    Returns:
        [1] where it holds no Jinja tag and names no delimiters of its own.
    """
    return [] if JINJA_TAG.search(data) or data.startswith(OWN_DELIMITERS.encode()) else [1]
