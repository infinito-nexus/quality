import unicodedata

VARIANT = "\ufe0f"
SYMBOL = "So"
PICTOGRAPHS = ("\U0001f000", "\U0001faff")


def bare(emoji: str) -> str:
    return emoji.replace(VARIANT, "")


def leads_with_emoji(text: str) -> bool:
    """
    Args:
        text: Text of a heading.

    Returns:
        Whether it starts with an emoji, one built from a digit or a sign and
        the mark that turns it into a picture included.
    """
    first = text[:1]
    if not first:
        return False
    return unicodedata.category(first) == SYMBOL or PICTOGRAPHS[0] <= first <= PICTOGRAPHS[1] or text[1:2] == VARIANT
