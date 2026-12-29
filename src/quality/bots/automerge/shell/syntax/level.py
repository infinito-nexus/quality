from dataclasses import dataclass, field

PATTERN = "@("


@dataclass
class Level:
    """
    Args:
        closer: The character that ends it, empty for a whole script.
        tokens: The words, as tuples of Parts, and the signs read so far.
        word: The Parts of the word being read, None between words.
        start: True where a command can start.
        blocks: The `(` and `case` that are open in it, so a `)` that ends a
            pattern closes nothing; PATTERN for a `(` inside a word of a test.
        test: True inside `[[ ]]`.
        heredocs: (place in tokens, delimiter, tabs stripped, filled in) per
            here-document whose lines follow the next line break.
    """

    closer: str
    tokens: list = field(default_factory=list)
    word: list | None = None
    start: bool = True
    blocks: list = field(default_factory=list)
    test: bool = False
    heredocs: list = field(default_factory=list)
