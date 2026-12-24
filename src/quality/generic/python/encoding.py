import codecs
import re

LINE_END = re.compile(rb"\r\n|\r|\n")
WITHOUT_CODE = re.compile(rb"[ \t\f]*(?:#|$)")
CODING = re.compile(rb"[ \t\f]*#.*?coding[:=][ \t]*(?P<codec>[-\w.]+)")
CODING_ROWS = (1, 2)
FAMILIES = {
    "utf-8": re.compile(r"(?i)utf[-_]8(?:[-_].*)?"),
    "iso-8859-1": re.compile(r"(?i)(?:latin[-_]1|iso[-_]8859[-_]1|iso[-_]latin[-_]1)(?:[-_].*)?"),
}
HOST_NAME_CODECS = ("idna", "punycode")


def coding_line(data: bytes) -> tuple | None:
    """
    Args:
        data: Content of a Python file.

    Returns:
        The row of the line that declares its encoding, as PEP 263 defines
        it, the name there and the content from the line break behind it on,
        None without one.
    """
    start = 0
    for row in CODING_ROWS:
        end = LINE_END.search(data, start)
        line = data[start : end.start() if end else len(data)]
        start = end.end() if end else len(data)
        found = CODING.match(line)
        if found:
            return row, found["codec"].decode("ascii"), data[start - 1 :]
        if not WITHOUT_CODE.match(line):
            return None
    return None


def codec_of(name: str) -> str | None:
    """
    Args:
        name: Encoding a coding line declares.

    Returns:
        The codec Python reads the file with: `utf-8-unix` is UTF-8. None for
        an unknown one and for one of host names, whose decoder takes
        quadratic time.
    """
    codec = next((codec for codec, spelling in FAMILIES.items() if spelling.fullmatch(name)), name)
    try:
        found = codecs.lookup(codec).name
    except LookupError:
        return None
    return None if found in HOST_NAME_CODECS else codec


def changes(data: bytes, codec: str) -> bool:
    """
    Args:
        data: Bytes Python decodes.
        codec: The codec it takes.

    Returns:
        Whether the text differs from the same bytes read as UTF-8, False
        where the codec refuses them.
    """
    try:
        return data.decode(codec).encode("utf-8", "surrogatepass") != data
    except (UnicodeError, LookupError):
        return False


def misread(data: bytes) -> list:
    """
    Args:
        data: Content of a Python file.

    Returns:
        The line that declares its encoding, where Python reads another text
        than the one every tool reads as UTF-8, or where the codec is
        unknown. An import decodes the whole file with each line ended by LF,
        a script up to Python 3.13 only from the end of that line on. Empty
        where both read the same text or refuse the file, as they do for a
        byte order mark before a codec other than UTF-8.
    """
    declared = None if data.startswith(codecs.BOM_UTF8) else coding_line(data)
    if declared is None:
        return []
    row, name, rest = declared
    codec = codec_of(name)
    whole = LINE_END.sub(b"\n", data).removesuffix(b"\n") + b"\n"
    return [row] if codec is None or changes(whole, codec) or changes(rest, codec) else []
