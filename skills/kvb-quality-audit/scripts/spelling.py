import re

DOCS = frozenset({".md", ".txt", ".rst", ".png", ".jpg", ".jpeg", ".gif", ".webp"})
ENDS = frozenset(suffix[at:] for suffix in DOCS for at in range(len(suffix) + 1))
MARKS = r"[*?[{]|[@!+]\("
MARKED = re.compile(r"[*?[{]")
UNREAD = re.compile("[\udc80-\udcff]")
WORD = re.compile(r"[]\w./*?[!{},$^:@-]+")
CUTS = (re.compile(r"(?!)"), re.compile(r"[:@]|(?<!\[)\^"), re.compile(r"[:@$^]"), re.compile(r"[{},:@$^]"))
ESCAPE = re.compile(r"\\(.)")
EXTENDED = re.compile(r"[@!+*?]\([^()]*\)")
SUFFIXED = re.compile(r"[]*?]\.(?:\$\w+|\$?\{[^{},]*\})$")
NAMED_CLASS = re.compile(r"\[[^][]*(?:\[:\w+:\][^][]*)+\]")
FIELD = re.compile(r"\$\w+|\$?\{[^{},]*\}")
CHOICE = re.compile(r"\{([^{}]*)\}")
WILD = re.compile(r"[*?[]|\{[^{}]*,")
MOST_CHOICES = 64
LONGEST = 4096
QUOTES = "\"'"
UNQUOTED = str.maketrans("", "", QUOTES)
GLOB_ONLY = "*?[]!"
WITHOUT_NAME = f"{GLOB_ONLY}{{}},./"
ABOVE = "../"
GLOBSTAR = "**/"


def choice(pattern: str) -> re.Match | None:
    return next((group for group in CHOICE.finditer(pattern) if "," in group[1]), None)


def width(group: re.Match | None) -> int:
    return group[1].count(",") + 1 if group else 1


def written_out(pattern: str, group: re.Match | None) -> list[str]:
    if group is None:
        return [pattern]
    return [pattern[: group.start()] + part + pattern[group.end() :] for part in group[1].split(",")]


def widened(pattern: str) -> str:
    """
    Returns:
        The pattern with one `*` from its first opening bracket or brace to
        its last closing one, which matches at least as much; unchanged
        without such a pair.
    """
    first = min((pattern.index(mark) for mark in "[{" if mark in pattern), default=len(pattern))
    last = max(pattern.rfind("]"), pattern.rfind("}"))
    return f"{pattern[:first]}*{pattern[last + 1 :]}" if first < last else pattern


def chosen(pattern: str) -> set[str]:
    """
    Args:
        pattern: A glob as a file holds it.

    Returns:
        The pattern itself, whose braces may stand for themselves, and every
        glob a shell makes of its choices such as `{md,txt}`. Where they give
        more than MOST_CHOICES, lie deeper than that or the pattern is longer
        than LONGEST, what widened() gives instead.
    """
    globs = {pattern}
    for _ in range(MOST_CHOICES):
        groups = {current: choice(current) for current in globs}
        if not any(groups.values()):
            return globs | {pattern}
        if len(pattern) > LONGEST or sum(map(width, groups.values())) > MOST_CHOICES:
            break
        globs = {glob for current, group in groups.items() for glob in written_out(current, group)}
    return {pattern, widened(pattern)}


def starred(field: re.Match) -> str:
    """
    Returns:
        `*` for a variable, a placeholder or a sequence such as `{1..3}`;
        the text itself for a count such as the `{40}` of a regex.
    """
    return field[0] if field[0].strip("{}").isdigit() else "*"


def loosened(text: str) -> set[str]:
    """
    Args:
        text: A glob as a file holds it.

    Returns:
        What it can mean where fnmatch reads less than a shell: a class such
        as `[^a]` or `[[:alpha:]]`, a variable and a sequence are loose, and
        what stands before the last `../` or is a leading variable names a
        folder nobody knows here; nothing for a text that is no glob without
        its variables, and one of nothing but wildcards only where a variable
        is the suffix behind one, as in `*.$EXT`.
    """
    text = NAMED_CLASS.sub("*", text).replace("[^", "[!")
    if not WILD.search(FIELD.sub("", text)) and ".." not in text:
        return set()
    loose = FIELD.sub(starred, text)
    globs = {loose, loose.removeprefix("*/")} if text.startswith(("$", "{")) else {loose}
    _, found, tail = loose.rpartition(ABOVE)
    if found:
        globs |= {tail, f"*/{tail}"}
    return {glob for glob in globs if (glob.strip(WITHOUT_NAME) or SUFFIXED.search(text)) and WILD.search(glob)}


def ends_like_a_document(text: str) -> bool:
    """
    Returns:
        Whether what follows the last wildcard, class or choice of text can
        end the name of a document, or text holds a variable.
    """
    text = text.replace(GLOBSTAR, "*")
    literal = text[max(map(text.rfind, "*?]}")) + 1 :].lower()
    return "$" in text or literal in ENDS or literal.endswith(tuple(DOCS))


def spelled(text: str, quoted: bool) -> set[str]:
    """
    Args:
        text: A piece of a line that may be a glob.
        quoted: Whether it stood between two quotes.

    Returns:
        Every glob chosen() makes of it and of loosened(), relative to the
        root and without a leading ./ or /; nothing for one without a glob
        character, for one outside quotes that holds nothing else and for
        one no document can match.
    """
    if not MARKED.search(text) or not ends_like_a_document(text):
        return set()
    pattern = text.removeprefix("./").removeprefix("/")
    literal = {pattern} if WILD.search(pattern) and (quoted or pattern.strip(GLOB_ONLY)) else set()
    return {glob.removeprefix("./").removeprefix("/") for one in literal | loosened(pattern) for glob in chosen(one)}


def plain(line: str) -> str:
    """
    Returns:
        The line without the quotes and the backslash before a character,
        each extended glob, up to MOST_CHOICES deep, as `*`.
    """
    line, count = ESCAPE.sub(r"\1", line), 1
    for _ in range(MOST_CHOICES):
        if not count:
            break
        line, count = EXTENDED.subn("*", line)
    return line.translate(UNQUOTED)


def globs_in(line: str) -> set[str]:
    """
    Args:
        line: A line of a file; a byte that is no UTF-8 is a surrogate.

    Returns:
        Every glob spelled() finds in it: in what stands between two quotes
        and in each word and what CUTS make of it, also as plain() has the
        line. A byte that is no UTF-8 counts as `?`.
    """
    line = UNREAD.sub("?", line)
    found = {glob for quote in QUOTES for piece in line.split(quote)[1:-1] for glob in spelled(piece, True)}
    for text in {line, plain(line)}:
        for word in {part for word in WORD.findall(text) for cut in CUTS for part in cut.split(word)}:
            found |= spelled(word, False)
    return found
