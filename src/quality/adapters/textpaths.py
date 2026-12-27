import re
from posixpath import dirname, normpath

UPWARD = re.compile(r"^(?:\.\./|/)+")
OPENING = re.compile(rb"[\w.\s(]*['\"`]?")
MOST = 100
LONGEST = 512


class Spelling:
    """
    Args:
        path: The test file.
        data: Its source.
        files: The paths of the repository.
    """

    def __init__(self, path: str, data: bytes, files):
        self.data = data
        self.files = files
        self.folders = [""]
        while path := dirname(path):
            self.folders.append(f"{path}/")

    def rooted(self, start: int, first: int, word: str) -> bool:
        """
        Args:
            start: Start of an expression.
            first: Start of its first word.
            word: That word.

        Returns:
            True where the expression, or the call it is, starts with the
            word and the word with a slash, unlike one behind a folder the
            source computes.
        """
        return word.startswith("/") and OPENING.fullmatch(self.data, start, first) is not None

    def joined(self, parts: list, lists: list) -> frozenset:
        """
        Args:
            parts: Start, end and texts of each word and name of an
                expression, in the order of the source.
            lists: Start and end of each list in it, in the same order.

        Returns:
            The texts the expression may spell, a comma between two parts
            read as a slash as in a call of join; none where they are many.
        """
        texts = {""}
        behind = len(self.data)
        for start, end, choices in grouped(parts, lists):
            joint = "/" if b"," in self.data[behind:start] else ""
            if not texts or len(texts) * len(choices) > MOST:
                return frozenset()
            texts = {text for text in (f"{text}{joint}{choice}" for text in texts for choice in choices) if len(text) <= LONGEST}
            behind = end
        return frozenset(texts)

    def held(self, texts) -> bool:
        """
        Args:
            texts: The paths an expression may spell.

        Returns:
            True where one is a file of the repository, seen from the folder
            of the test or one above it.
        """
        names = {UPWARD.sub("", normpath(text)) for text in texts}
        return any(f"{folder}{name}" in self.files for name in names for folder in self.folders)

    def above(self, texts) -> bool:
        """
        Args:
            texts: The folders an expression may spell.

        Returns:
            True where each is the folder of the test or one above it.
        """
        return bool(texts) and {UPWARD.sub("", normpath(text)) for text in texts} <= {"", ".", ".."}


def grouped(parts: list, lists: list) -> list:
    """
    Args:
        parts: As `Spelling.joined` takes them.
        lists: As `Spelling.joined` takes them.

    Returns:
        The parts, those in one outermost list as a single one that offers
        the texts of each.
    """
    found = []
    ahead = iter(lists)
    around = next(ahead, None)
    for start, end, choices in parts:
        while around is not None and around[1] <= start:
            around = next(ahead, None)
        if around is None or start < around[0]:
            found.append((start, end, choices))
        elif found and found[-1][0] == around[0]:
            found[-1][2].update(choices)
        else:
            found.append((*around, set(choices)))
    return found
