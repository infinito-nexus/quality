import re

from quality.heredoc import ends_of, opened, terminators

PROMPT = re.compile(r"[ \t]*(?:\$|>|PS[^>]*>)[ \t]+(?=\S)")
CONTINUED = "\\"
COMMENT = "#"
QUOTES = b"'\""


def without_bodies(lines: list) -> list:
    """
    Args:
        lines: The lines of a script.

    Returns:
        They without the text a heredoc hands to a command.
    """
    raw = [line.encode() for line in lines]
    ends = terminators(raw)
    kept = []
    skipped = 0
    for index, line in enumerate(raw):
        if index >= skipped:
            kept.append(lines[index])
            closing = ends_of(ends, index, opened(line.translate(None, QUOTES)), len(raw), enclosed=False)
            skipped = closing[-1][0] + 1 if closing else skipped
    return kept


def commands(words: str, lines: list, shells: list) -> int:
    """
    Args:
        words: What stands behind the fence of a code block, first its
            language.
        lines: The lines of the block.
        shells: Languages whose lines are commands.

    Returns:
        How many commands a reader has to run, a line that goes on after `\\\\`
        and a chain with `&&` as one. In a block that shows prompts only
        those lines count, the others are answers; a block without a language
        counts only with prompts.
    """
    language = words.split(" ")[0].lower()
    if language and language not in shells:
        return 0
    prompted = sum(1 for line in lines if PROMPT.match(line))
    if prompted or not language:
        return prompted
    count = 0
    continued = False
    for line in map(str.strip, without_bodies(lines)):
        count += bool(line) and not continued and not line.startswith(COMMENT)
        continued = line.endswith(CONTINUED)
    return count
