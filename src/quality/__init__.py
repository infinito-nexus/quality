import os
import shlex

__version__ = "1.5.0"


class QualityError(Exception):
    pass


def printable(text: str) -> str:
    """
    Args:
        text: Output that may hold a file name or an ignore reason from the target.

    Returns:
        The text with every non-printable character escaped.
    """
    return "".join(
        char if char.isprintable() else char.encode("unicode_escape").decode("ascii")
        for char in text
    )


def shell_word(text: str) -> str:
    """
    Args:
        text: One argument of a command line shown to the operator, such as a file name.

    Returns:
        One printable bash word that bash expands back to the bytes of text:
        shlex quoting for printable text, else ANSI-C quoting with each
        non-printable character, quote and backslash as its file system
        bytes in \\xHH form, independent of the locale.
    """
    if text.isprintable():
        return shlex.quote(text)
    return "$'" + "".join(
        char if char.isprintable() and char not in "'\\" else "".join(f"\\x{byte:02x}" for byte in os.fsencode(char))
        for char in text
    ) + "'"
