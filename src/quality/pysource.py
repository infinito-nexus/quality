import ast
import codecs

CODING = b"coding"
HEADER_LINES = 2
KEPT_LENGTH = 4 * 1024 * 1024


class Trees:
    """
    Attributes:
        kept: Content to its tree. No tree leaves again, so rules that read
            the same files one after the other find the same ones.
        length: Length of the kept contents together, at most KEPT_LENGTH: a
            tree takes about thirty times the memory of its source.
    """

    def __init__(self):
        self.kept = {}
        self.length = 0

    def tree(self, source: str | bytes) -> ast.Module:
        tree = self.kept.get(source)
        if tree is None:
            tree = ast.parse(source)
            if self.length + len(source) <= KEPT_LENGTH:
                self.kept[source] = tree
                self.length += len(source)
        return tree


TREES = Trees()


def tree_of(source: str | bytes) -> ast.Module:
    """
    Args:
        source: Content of a Python file, as text or as its bytes.

    Returns:
        The tree ast.parse() gives, one per content for every rule of the
        run while Trees keeps it, so no caller may change it.

    Raises:
        SyntaxError: As ast.parse(), for each caller anew.
        ValueError: As ast.parse(), for each caller anew.
        RecursionError: As ast.parse(), for each caller anew.
    """
    return TREES.tree(source if isinstance(source, str) else plain_text(source))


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
