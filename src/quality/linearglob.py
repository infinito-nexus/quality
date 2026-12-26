from dataclasses import dataclass
from functools import lru_cache

STAR = object()
ANY = object()
RECURSIVE = object()
AT_LEAST_ONE = object()
LOOPS = (STAR, RECURSIVE, AT_LEAST_ONE)
DOUBLE_STAR = "**"
OPEN = "["
CLOSE = "]"
SEPARATOR = "/"
READ_CHARACTERS = 128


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
    tokens: tuple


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
    last = segment.rfind(CLOSE)
    while index < len(segment):
        token, index = token_at(segment, index, last)
        if not (token is STAR and tokens and tokens[-1] is STAR):
            tokens.append(token)
    return tuple(tokens)


def token_at(segment: str, index: int, last: int) -> tuple:
    """
    Args:
        segment: One glob segment.
        index: Index of the token's first character.
        last: Index of the segment's last `]`, or -1.

    Returns:
        (token, index after it): an escaped character, a Charclass, STAR,
        ANY or a literal character.
    """
    char = segment[index]
    if char == "\\" and index + 1 < len(segment):
        return segment[index + 1], index + 2
    parsed = charclass(segment, index, last) if char == OPEN else None
    if parsed is not None:
        return parsed
    return STAR if char == "*" else ANY if char == "?" else char, index + 1


def charclass(segment: str, start: int, last: int):
    """
    Args:
        segment: One glob segment.
        start: Index of its `[`.
        last: Index of the segment's last `]`, or -1, so a bracket that never
            closes costs no scan.

    Returns:
        (Charclass, index after the `]`), or None when the bracket never
        closes and is a literal.
    """
    index = start + 1
    negate = index < len(segment) and segment[index] in "!^"
    index += negate
    if last <= index:
        return None
    end = segment.index(CLOSE, index + 1)
    return build_class(segment[index:end], negate), end + 1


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
        A Glob, or None for a blank line, a comment or a lone `/` or `!`.
    """
    line = trimmed(raw)
    if line in ("", "/", "!") or line.startswith("#"):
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
    return Glob(negate, dir_only, glob_tokens(parts, anchored))


def trimmed(raw: str) -> str:
    whole = raw.rstrip("\r\n")
    line = whole.rstrip(" ")
    return f"{line} " if line != whole and line.endswith("\\") else line


def glob_tokens(parts: list, anchored: bool) -> tuple:
    """
    Args:
        parts: The non-empty `/`-separated parts of a gitignore pattern.
        anchored: Whether the pattern holds a `/` before its end, so it
            starts at the root instead of in any folder.

    Returns:
        Its tokens, the parts joined by separators: RECURSIVE for a `**` and
        the separator after it, a run of them being one, and AT_LEAST_ONE for
        a trailing one.
    """
    tokens = [] if anchored else [RECURSIVE]
    for part in parts[:-1]:
        if part != DOUBLE_STAR:
            tokens += [*tokenize(part), SEPARATOR]
        elif not tokens or tokens[-1] is not RECURSIVE:
            tokens.append(RECURSIVE)
    if parts[-1] != DOUBLE_STAR:
        return (*tokens, *tokenize(parts[-1]))
    return (*(tokens[:-1] if tokens and tokens[-1] is RECURSIVE else tokens), AT_LEAST_ONE)


def bits(places: list) -> int:
    """
    Args:
        places: Bit positions.

    Returns:
        The integer with those bits set, in time linear in the highest.
    """
    data = bytearray(max(places) // 8 + 1) if places else b""
    for place in places:
        data[place >> 3] |= 1 << (place & 7)
    return int.from_bytes(data, "little")


class GlobSpec:
    """
    Args:
        patterns: Gitignore patterns, the last one that matches deciding.
            All of them are one automaton: a bit per token and a closing bit
            per pattern, laid out in order, so a character of a path steps
            every pattern at once.
    """

    def __init__(self, patterns: list):
        self.places = {}
        self.classes = []
        self.selects = {}
        starts, ends, files, place = [], [], [], 0
        for glob in filter(None, map(compile_glob, patterns)):
            starts.append(place)
            for token in glob.tokens:
                self.place(token, place)
                place += 1
            self.selects[place] = not glob.negate
            ends.append(place)
            files += [] if glob.dir_only else [place]
            place += 1
        self.stars, self.recursive, self.trailing = (bits(self.places.get(loop, [])) for loop in LOOPS)
        self.ends, self.files = bits(ends), bits(files)
        self.moves = lru_cache(maxsize=READ_CHARACTERS)(self.moved)
        self.root = (self.opened(bits(starts), True), 0)
        self.folder = ("", *self.root)

    def place(self, token, place: int) -> None:
        if isinstance(token, Charclass):
            self.classes.append((token, place))
        else:
            self.places.setdefault(token, []).append(place)

    def moved(self, char: str) -> int:
        """
        Args:
            char: One character of a path.

        Returns:
            The bits of the tokens that consume it and pass on.
        """
        if char == SEPARATOR:
            return bits(self.places.get(char, [])) | self.trailing
        classes = [place for token, place in self.classes if token.holds(char)]
        return bits(self.places.get(char, [])) | bits(self.places.get(ANY, [])) | bits(classes) | self.trailing

    def opened(self, state: int, part: bool) -> int:
        """
        Args:
            state: The bits reached.
            part: Whether a part of the path starts here.

        Returns:
            The bits with those behind a star, and at the start of a part
            behind a `**`, which both may consume nothing.
        """
        state |= (state & self.recursive) << 1 if part else 0
        return state | (state & self.stars) << 1

    def read(self, state: int, above: int, text: str) -> tuple:
        """
        Args:
            state: The bits reached before the text.
            above: The closing bits of the patterns naming a folder above.
            text: The next characters of the path.

        Returns:
            Both after the text.
        """
        anywhere = self.recursive | self.trailing
        for char in text:
            if not state:
                break
            part = char == SEPARATOR
            above |= state & self.ends if part else 0
            held = state & (anywhere if part else anywhere | self.stars)
            state = self.opened((state & self.moves(char)) << 1 | held, part)
        return state, above

    def match_file(self, path: str) -> bool:
        """
        Args:
            path: A file path with `/` separators.

        Returns:
            Whether the patterns select it, as pathspec's GitIgnoreSpec does:
            the last pattern naming the file itself decides, and only without
            one the last pattern naming a folder above it. The work is one
            step per character of the path, the folder of the path before it
            read once, whatever the patterns hold.
        """
        cut = path.rfind(SEPARATOR) + 1
        folder, state, above = self.folder
        if folder != path[:cut]:
            state, above = self.read(*self.root, path[:cut])
            self.folder = (path[:cut], state, above)
        state, above = self.read(state, above, path[cut:])
        found = state & self.files or above
        return found != 0 and self.selects[found.bit_length() - 1]

    def naming(self, path: str) -> int:
        """
        Args:
            path: A path with `/` separators.

        Returns:
            The closing bits of the patterns that name the path itself, not
            only a folder above it, in the order of `selects`.
        """
        return self.read(*self.root, path)[0] & self.files


def glob_spec(patterns: list) -> GlobSpec:
    return GlobSpec(patterns)
