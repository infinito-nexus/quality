import re

from quality.bots.automerge.shell.signature.verdict import (
    LOST,
    VOID,
    answer,
    opened,
    unsure,
)

STEP = r"\.?\[\s*\"\w+\"\s*\]|\.\"\w+\"|\.[A-Za-z_]\w*"
PATH = rf"(?:(?:{STEP})+|\.)"
OR_NOTHING = r"\s*==\s*true|\s*//\s*(?:false|null|empty)"
PROGRAM = re.compile(rf"\s*({PATH})({OR_NOTHING})?\s*")
NAMED = re.compile(r"\w+")


TEMPLATE = re.compile(r"\{\{\s*((?:\.[A-Za-z_]\w*)+)\s*\}\}")
NEXT = "|"


def of_template(template: str) -> str:
    """
    Args:
        template: A Go template.

    Returns:
        The jq program that prints the same, empty for a template that does
        more than print one field.
    """
    found = TEMPLATE.fullmatch(template)
    return found.group(1) if found else ""


def filtered(text: str, program: str) -> str:
    """
    Args:
        text: What a jq program reads.
        program: The program.

    Returns:
        The text that stands for what it prints, empty unless that is
        GitHub's answer about a commit or a part of it that holds the answer.
        A program that turns another answer than `true` into `true` is none.
    """
    for part in program.split(NEXT):
        text = stepped(text, part)
    return text


def stepped(text: str, part: str) -> str:
    """
    Args:
        text: As in filtered().
        part: The program, or what stands between two `|` of it.

    Returns:
        As filtered(). A part of an answer that may be LOST may be so too,
        and whether GitHub verified the commit is VOID then: it may be
        nothing, but no text of an error.
    """
    given, found = opened(text), PROGRAM.fullmatch(part)
    if given is None or found is None:
        return ""
    way, commit = given
    names = tuple(NAMED.findall(found.group(1)))
    left = way[len(names) :]
    lost = (LOST if left else VOID) if unsure(text) else ""
    return lost + answer(left, commit) if way[: len(names)] == names and not (left and found.group(2)) else ""
