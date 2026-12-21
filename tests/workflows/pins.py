import re


def commit_pinned(ref: str) -> bool:
    """
    Args:
        ref: An action reference, `owner/name@<revision>`.

    Returns:
        True where the revision is a full 40-digit hexadecimal commit.
    """
    return re.fullmatch(r"[0-9a-f]{40}", ref.rpartition("@")[2]) is not None


def version_commented(comment: str) -> bool:
    """
    Args:
        comment: The text after an action reference, ` # v<version>`.

    Returns:
        True where the version holds dot-separated components of digits only.
    """
    return comment.startswith(" # v") and all(part.isdigit() for part in comment.removeprefix(" # v").split("."))


def runs_unless_cancelled(condition: str) -> bool:
    """
    Args:
        condition: An `if` expression, `${{ ... }}` or bare.

    Returns:
        True where `!cancelled()` is one of the `&&` terms of it.
    """
    terms = condition.strip().removeprefix("${{").removesuffix("}}").split("&&")
    return "!cancelled()" in [term.strip() for term in terms]
