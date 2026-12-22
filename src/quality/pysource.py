import ast
import codecs
import functools

CODING = b"coding"
HEADER_LINES = 2
KEPT_TREES = 1024


def tree_of(source: str | bytes) -> ast.Module:
    """
    Args:
        source: Content of a Python file, as text or as its bytes.

    Returns:
        The tree ast.parse() gives, one per content for every rule of the
        run, so no caller may change it. The last KEPT_TREES stay in memory.

    Raises:
        SyntaxError: As ast.parse(), for each caller anew.
        ValueError: As ast.parse(), for each caller anew.
        RecursionError: As ast.parse(), for each caller anew.
    """
    return parsed(source if isinstance(source, str) else plain_text(source))


@functools.lru_cache(maxsize=KEPT_TREES)
def parsed(source: str | bytes) -> ast.Module:
    return ast.parse(source)


def plain_text(data: bytes) -> str | bytes:
    """
    Args:
        data: Content of a Python file.

    Returns:
        Its text where Python reads the bytes as that text: UTF-8 without a
        byte order mark and without a line that may declare an encoding.
        Else the bytes, whose tree can differ from the text's.
    """
    if data.startswith(codecs.BOM_UTF8) or any(CODING in line for line in data.split(b"\n", HEADER_LINES)[:HEADER_LINES]):
        return data
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data
