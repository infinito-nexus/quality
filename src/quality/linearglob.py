from dataclasses import dataclass

STAR = object()
ANY = object()
RECURSIVE = "**"
AT_LEAST_ONE = "**+"
NONE = 0
ABOVE = 1
EXACT = 2
OPEN = "["


@dataclass(frozen=True)
class Charclass:
    negate: bool
    singles: str
    ranges: tuple

    def holds(self, char: str) -> bool:
        found = char in self.singles or any(low <= char <= high for low, high in self.ranges)
        return found != self.negate


@dataclass(frozen=True)
class Glob:
    negate: bool
    dir_only: bool
    segments: tuple

    def matches(self, parts: list) -> int:
        """
        Args:
            parts: The path split at `/`.

        Returns:
            EXACT when the glob names the file itself, ABOVE when it names a
            folder above it, as gitignore patterns do, else NONE; `dir_only`
            globs name only folders above. The work is bounded by segments
            times path segments times the product of one segment's and one
            text's length, since no step backtracks over an earlier one.
        """
        size = len(parts)
        ends = {0}
        for segment in self.segments:
            ends = advance(ends, segment, parts)
            if not ends:
                return NONE
        if size in ends and not self.dir_only:
            return EXACT
        return ABOVE if any(end < size for end in ends) else NONE


def advance(ends: set, segment, parts: list) -> set:
    """
    Args:
        ends: Path segment counts the globs before this segment can end at.
        segment: `**`, or the tokens of one segment.
        parts: The path split at `/`.

    Returns:
        The counts after this segment.
    """
    size = len(parts)
    if segment == RECURSIVE:
        return set(range(min(ends), size + 1))
    if segment == AT_LEAST_ONE:
        return set(range(min(ends) + 1, size + 1))
    return {end + 1 for end in ends if end < size and segment_matches(segment, parts[end])}


def segment_matches(tokens: tuple, text: str) -> bool:
    """
    Args:
        tokens: One glob segment from `tokenize`.
        text: One path segment.

    Returns:
        Whether they match, with a single remembered star position so the
        work stays at most tokens times characters.
    """
    token = 0
    char = 0
    star = -1
    mark = 0
    while char < len(text):
        current = tokens[token] if token < len(tokens) else None
        if current is STAR:
            star = token
            mark = char
            token += 1
        elif current is not None and one_matches(current, text[char]):
            token += 1
            char += 1
        elif star >= 0:
            token = star + 1
            mark += 1
            char = mark
        else:
            return False
    return all(item is STAR for item in tokens[token:])


def one_matches(token, char: str) -> bool:
    if token is ANY:
        return True
    if isinstance(token, Charclass):
        return token.holds(char)
    return token == char


def tokenize(segment: str) -> tuple:
    """
    Args:
        segment: One `/`-separated part of a gitignore pattern.

    Returns:
        Its tokens: a literal character, STAR, ANY or a Charclass; a run of
        stars is one STAR.
    """
    tokens = []
    index = 0
    while index < len(segment):
        token, index = token_at(segment, index)
        if not (token is STAR and tokens and tokens[-1] is STAR):
            tokens.append(token)
    return tuple(tokens)


def token_at(segment: str, index: int) -> tuple:
    """
    Args:
        segment: One glob segment.
        index: Index of the token's first character.

    Returns:
        (token, index after it): an escaped character, a Charclass, STAR,
        ANY or a literal character.
    """
    char = segment[index]
    if char == "\\" and index + 1 < len(segment):
        return segment[index + 1], index + 2
    parsed = charclass(segment, index) if char == OPEN else None
    if parsed is not None:
        return parsed
    return STAR if char == "*" else ANY if char == "?" else char, index + 1


def charclass(segment: str, start: int):
    """
    Args:
        segment: One glob segment.
        start: Index of its `[`.

    Returns:
        (Charclass, index after the `]`), or None when the bracket never
        closes and is a literal.
    """
    index = start + 1
    negate = index < len(segment) and segment[index] in "!^"
    index += negate
    body_start = index
    while index < len(segment) and (segment[index] != "]" or index == body_start):
        index += 1
    if index >= len(segment):
        return None
    return build_class(segment[body_start:index], negate), index + 1


def build_class(body: str, negate: bool) -> Charclass:
    singles = []
    ranges = []
    index = 0
    while index < len(body):
        if index + 2 < len(body) and body[index + 1] == "-":
            ranges.append((body[index], body[index + 2]))
            index += 3
        else:
            singles.append(body[index])
            index += 1
    return Charclass(negate, "".join(singles), tuple(ranges))


def compile_glob(raw: str):
    """
    Args:
        raw: One gitignore pattern.

    Returns:
        A Glob, or None for a blank line, a comment or a lone `/`.
    """
    line = trimmed(raw)
    if not line or line.startswith("#") or line == "/":
        return None
    negate = line.startswith("!")
    parts = (line[1:] if negate else line).split("/")
    dir_only = parts[-1] == ""
    if dir_only:
        parts.pop()
    anchored = parts[0] == "" or len(parts) > 1
    if parts[0] == "":
        parts.pop(0)
    if not parts:
        return None
    return Glob(negate, dir_only, glob_segments(parts, anchored))


def trimmed(raw: str) -> str:
    line = raw
    while line.endswith(" ") and not line.endswith("\\ "):
        line = line[:-1]
    return line


def glob_segments(parts: list, anchored: bool) -> tuple:
    """
    Args:
        parts: The non-empty `/`-separated parts of a gitignore pattern.
        anchored: Whether the pattern holds a `/` before its end, so it
            starts at the root instead of in any folder.

    Returns:
        Its segments: RECURSIVE, AT_LEAST_ONE for a trailing `**`, or the
        tokens of one part; a run of `**` is one.
    """
    segments = [] if anchored else [RECURSIVE]
    for part in parts:
        segment = RECURSIVE if part == RECURSIVE else tokenize(part)
        if not (segment == RECURSIVE and segments and segments[-1] == RECURSIVE):
            segments.append(segment)
    if parts[-1] == RECURSIVE:
        segments[-1] = AT_LEAST_ONE
    return tuple(segments)


class GlobSpec:
    """
    Args:
        patterns: Gitignore patterns, the last one that matches deciding.
    """

    def __init__(self, patterns: list):
        self.globs = [glob for glob in map(compile_glob, patterns) if glob is not None]

    def match_file(self, path: str) -> bool:
        """
        Args:
            path: A file path with `/` separators.

        Returns:
            Whether the patterns select it, as pathspec's GitIgnoreSpec does:
            the last pattern naming the file itself decides, and only without
            one the last pattern naming a folder above it. The time is linear
            in the number of patterns and polynomial of fixed degree in the
            path, whatever the patterns hold.
        """
        parts = path.split("/")
        decided = {}
        for glob in self.globs:
            kind = glob.matches(parts)
            if kind != NONE:
                decided[kind] = not glob.negate
        return next((decided[kind] for kind in (EXACT, ABOVE) if kind in decided), False)


def glob_spec(patterns: list) -> GlobSpec:
    return GlobSpec(patterns)
