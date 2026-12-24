import io
import re
import tokenize
from functools import cache
from itertools import accumulate

from quality.embedded.markup import COMMENTS, code_spans
from quality.kinds import blank_spans
from quality.snapshot import PYTHON_KIND

FENCED = frozenset({"markdown", "mdx"})
INDENT_FREE = "mdx"
SCRIPT_MARKER = "//"
LONG_STRINGS = {
    "go": r"`[^`]*`",
    "java": r"\"{3}(?:\\.|[^\\])*?(?:\"{3}|\\?\Z)",
    "kotlin": r"\"{3}.*?\"{3}",
    "csharp": r"@\$?\"(?:[^\"]|\"\")*+\"|\"{3}.*?\"{3}",
    "rust": r"\bb?r(?P<hashes>#*+)\".*?(?:\"(?P=hashes)|\Z)|\"(?:\\.|[^\"\\])*+(?:\"|\\?\Z)|'(?=[^\W\d]\w*+(?!'))\w++",
}
NOTHING = r"(?!)"
CALL = r"\burl\((?=[ \t]*`)"
CODE_BLOCK = re.compile(
    r"^ {0,3}(?P<live><!--.*?(?:-->|\Z)|\{/\*.*?(?:\*/|\Z))"
    r"|^ {0,3}(?P<fence>`{3,}+(?=[^`\n]*$)|~{3,}+)[^\n]*(?:\n.*?(?:^ {0,3}(?P=fence)[`~]*[ \t\r]*$|\Z)|\Z)"
    r"|^[ \t>]*+(?:(?:[-*+]|\d++[.)])[ \t]++)*+(?P<nested>`{3,}+(?=[^`\n]*$)|~{3,}+)[^\n]*(?:\n.*?(?:^[ \t>]*+(?P=nested)[`~]*[ \t\r]*$|\Z)|\Z)"
    r"|^(?P<indented>(?: {4}|\t)[^\n]*)",
    re.S | re.M,
)
STATEMENT_STARTS = frozenset({None, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT})
LAYOUT = frozenset({tokenize.NL, tokenize.COMMENT})
LIMITS = "\"'`/"
ONE_LINE = re.compile(
    r"\"{3}|'{3}|`{3}|(?P<stored>``(?:[^`\n]|`(?!`))++``|\"(?:[^\"\\\n]|\\.)*+\"|(?<!\w)'(?:[^'\\\n]|\\.)*+'|`(?:[^`\\\n]|\\.)*+`)"
    r"|(?:[\"`]|(?<!\w)')[^\n]*"
)


def without_stored(text: str, kinds: frozenset, markers: set) -> str:
    """
    Args:
        text: Content of a file.
        kinds: Kinds of the file.
        markers: The line comment markers of those kinds.

    Returns:
        The text, as long as before, with what it only stores blanked: a
        string that is a value, a code block of Markdown and a code span. A
        docstring stays, and so does a heredoc.
    """
    if SCRIPT_MARKER in markers:
        return blank_spans(text, script_values(text, script_pattern(kinds.intersection(LONG_STRINGS))))
    if PYTHON_KIND in kinds:
        text = blank_spans(text, python_values(text))
    elif kinds & FENCED:
        kept = {"live", "indented"} if INDENT_FREE in kinds else {"live"}
        text = blank_spans(text, [found.span() for found in CODE_BLOCK.finditer(text) if found.lastgroup not in kept])
        text = blank_spans(text, code_spans(text))
    return blank_spans(text, one_line(text, 0, len(text)))


def one_line(text: str, start: int, end: int) -> list:
    return [found.span() for found in ONE_LINE.finditer(text, start, end) if found["stored"]]


@cache
def script_pattern(kinds: frozenset) -> re.Pattern:
    longer = "|".join([*(LONG_STRINGS[kind] for kind in sorted(kinds)), NOTHING])
    return re.compile(rf"(?P<long>{longer})|{CALL}|{COMMENTS.pattern}", COMMENTS.flags)


def script_values(text: str, pattern: re.Pattern) -> list:
    """
    Args:
        text: Source of a language with `//` comments.
        pattern: Its script_pattern().

    Returns:
        (start, end) of each string and each pattern in its code and of each
        string in its comments.
    """
    spans = []
    for found in pattern.finditer(text):
        code = (found["code"] or "").lstrip()
        if not found["long"] and (not code or code.startswith(SCRIPT_MARKER)):
            spans += one_line(text, *found.span())
        elif found["long"] or len(code) > 1 and code[0] in LIMITS and code[-1] == code[0]:
            spans.append(found.span())
    return spans


def python_values(text: str) -> list:
    """
    Args:
        text: Python source.

    Returns:
        (start, end) of each string in it that is no statement of its own,
        so no docstring; of source that stops tokenizing those before that
        point.
    """
    lines = io.StringIO(text).readlines()
    starts = list(accumulate(map(len, lines), initial=0))
    found, last = [], None
    try:
        for token in tokenize.generate_tokens(iter(lines).__next__):
            if tokenize.tok_name[token.type].endswith("STRING_MIDDLE") or token.type == tokenize.STRING and last not in STATEMENT_STARTS:
                (row, column), (end_row, end_column) = token.start, token.end
                found.append((starts[row - 1] + column, starts[end_row - 1] + end_column))
            if token.type not in LAYOUT:
                last = token.type
    except (tokenize.TokenError, SyntaxError, ValueError):
        return found
    return found
