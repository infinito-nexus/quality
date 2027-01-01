import itertools
import re

INITIALS = re.compile(r"(?:\w\.)+|\d{1,2}\.")
FULL_STOP = re.compile(r"(?<=[\u3002\uff01\uff1f])")
OPENERS = "([{\"'\u201c\u201e\u00ab\u2018"
CLOSERS = ")]}\"'\u201d\u201c\u00bb\u2019*_"
ENDS = (".", "!", "?", "\u2026", "\u3002", "\uff01", "\uff1f")


def ending(word: str, following: str, abbreviations: frozenset) -> bool:
    """
    Args:
        word: A word with the marks around it.
        following: The word behind it.
        abbreviations: Words in lower case whose dot ends no sentence.

    Returns:
        Whether a sentence ends with the word. One never does before a small
        letter, nor with an initial or an ordinal number such as `1.`.
    """
    bare = word.rstrip(CLOSERS).lstrip(OPENERS)
    if not bare.endswith(ENDS) or following.lstrip(OPENERS)[:1].islower():
        return False
    return not (bare.lower() in abbreviations or INITIALS.fullmatch(bare))


def sentences(text: str, abbreviations: list) -> int:
    """
    Args:
        text: Text as a page shows it.
        abbreviations: Words whose dot ends no sentence, such as `etc.`.

    Returns:
        How many sentences it holds, a last one without a full stop included.
        What holds neither a letter nor a digit is none.
    """
    known = frozenset(abbreviations)
    words = " ".join(FULL_STOP.split(text)).split()
    count = 0
    spoken = False
    for word, following in itertools.pairwise([*words, ""]):
        spoken = spoken or any(char.isalnum() for char in word)
        if spoken and ending(word, following, known):
            count += 1
            spoken = False
    return count + spoken
