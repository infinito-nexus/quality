import re
from dataclasses import dataclass

from quality.gate import code_hit
from quality.kinds import JINJA_KIND, mask_jinja
from quality.ruledata import gitignore_spec, require

ENV_KIND = "env"
EXPORT = re.compile(r"^export[ \t]+")
KEY = re.compile(r"(?:export[ \t]+)?[A-Za-z_][A-Za-z0-9_.]*")
MAPPING = re.compile(r"[ \t]*[A-Za-z_][A-Za-z0-9_]*[ \t]*:(?:[ \t]|$)")
NOCHECK = re.compile(r"[ \t]*#[ \t]*nocheck\b")
LITERALS = re.compile(r"'[^']*(?:'|$)|\"[^\"]*(?:\"|$)")
STATEMENT = "{%"
EXPRESSION = "{{"
COMMENT = "#"
QUOTES = ("'", '"')
TEMPLATE = ".j2"
BLANK, TAG, NOTE, WAIVER, ENTRY, OTHER = "blank", "tag", "note", "waiver", "entry", "other"


@dataclass(frozen=True)
class Line:
    """
    Args:
        row: Its number, counted from 1.
        kind: BLANK, TAG for one only Jinja decides, NOTE for a comment,
            WAIVER for a nocheck comment, ENTRY for a line with a `=`, or
            OTHER.
        text: The line with its Jinja tags blanked.
        raw: The line as written.
    """

    row: int
    kind: str
    text: str
    raw: str

    @property
    def key(self) -> str:
        return self.text.partition("=")[0]

    @property
    def value(self) -> str:
        return self.text.partition("=")[2]


def kind_of(text: str, raw: str) -> str:
    if not text.strip():
        return TAG if raw.strip() else BLANK
    if text.lstrip().startswith(COMMENT):
        return WAIVER if NOCHECK.match(raw) else NOTE
    if "=" in text:
        return TAG if EXPRESSION in raw.partition("=")[0] else ENTRY
    return TAG if text != raw and MAPPING.match(text) is None else OTHER


def read_env(text: str, template: bool) -> list:
    """
    Args:
        text: Content of an env file.
        template: Whether it is a Jinja template.

    Returns:
        A Line per line of it, the lines a quoted value goes on to left out.
    """
    raws = text.split("\n")
    masked = mask_jinja(text).split("\n") if template else raws
    last = {quote: max((row for row, line in enumerate(masked) if quote in line), default=0) for quote in QUOTES}
    found, closing = [], None
    for index, (line, raw) in enumerate(zip(masked, raws, strict=True)):
        if closing is not None:
            closing = None if closing in line else closing
            continue
        entry = Line(index + 1, kind_of(line, raw), line.removesuffix("\r"), raw.removesuffix("\r"))
        found.append(entry)
        quote = open_quote(entry)
        closing = quote if quote is not None and last[quote] > index else None
    return found


def open_quote(entry: Line) -> str | None:
    """
    Args:
        entry: A line.

    Returns:
        The quote its value opens and does not close.
    """
    quote = entry.value.strip()[:1]
    return quote if entry.kind == ENTRY and quote in QUOTES and entry.value.count(quote) == 1 else None


def broken_lines(text: str, template: bool) -> list:
    """
    Args:
        text: Content of an env file.
        template: Whether it is a Jinja template.

    Returns:
        The row of each line the env parsers refuse or read apart: neither
        blank, comment nor KEY=value, such as `KEY: value`, a key that is no
        name, a `#` outside quotes in the value, and in a plain file blanks
        around the `=`, which coding.env-value-whitespace judges in a
        template.
    """
    return [line.row for line in read_env(text, template) if line.kind == OTHER or (line.kind == ENTRY and broken_entry(line, template))]


def broken_entry(line: Line, template: bool) -> bool:
    padded = line.key != line.key.rstrip() or (line.value.strip() and line.value != line.value.lstrip())
    return bool(KEY.fullmatch(line.key.strip()) is None or COMMENT in LITERALS.sub("", line.value) or (padded and not template))


def unsorted_keys(text: str, template: bool) -> list:
    """
    Args:
        text: Content of an env file.
        template: Whether it is a Jinja template.

    Returns:
        The row of each entry that stands behind one its key sorts before,
        an `export` in front of it not counted; none in a template with a Jinja statement, whose blocks set the
        order.
    """
    if template and STATEMENT in text:
        return []
    rows, highest = [], ""
    for line in read_env(text, template):
        if line.kind == ENTRY:
            key = EXPORT.sub("", line.key.strip())
            if key < highest:
                rows.append(line.row)
            highest = max(highest, key)
    return rows


def comment_gaps(text: str, template: bool, documented: bool, width: int) -> list:
    """
    Args:
        text: Content of an env file.
        template: Whether it is a Jinja template.
        documented: Whether every entry needs its comment.
        width: Most characters of a comment line.

    Returns:
        The row of each entry with more than one comment line directly above
        it, or in a documented file without one, waivers not counted, and of
        each comment line that is indented or, but for a waiver, longer than
        the width.
    """
    rows, notes = [], 0
    for line in read_env(text, template):
        if line.kind in (NOTE, WAIVER):
            notes += line.kind == NOTE
            if line.raw[:1] != COMMENT or (line.kind == NOTE and len(line.raw) > width):
                rows.append(line.row)
            continue
        if line.kind == ENTRY and (notes > 1 or (documented and not notes)):
            rows.append(line.row)
        notes = 0
    return rows


def env_check(rows_of):
    """
    Args:
        rows_of: Function from an env file's text and whether it is a
            template to the rows of its findings.

    Returns:
        The builtin that applies it to every env file of the rule; a file
        whose name gives it another kind too, such as `.env.json`, is none.
    """
    return env_paths(lambda text, template, _path, _settings, _where: rows_of(text, template))


def env_paths(rows_of):
    def check(item, snapshot) -> list:
        hits = []
        for path in item.files:
            data = snapshot.text(path)
            if data is None or snapshot.kinds_of(path) - {ENV_KIND, JINJA_KIND}:
                continue
            rows = rows_of(data.decode("utf-8", "replace"), path.endswith(TEMPLATE), path, item.binding.settings, f"enforcer of {item.binding.rule.id}")
            hits += [code_hit(item.binding.rule, path, row, "", snapshot) for row in rows]
        return hits

    return check


def comment_rows(text: str, template: bool, path: str, settings: dict, where: str) -> list:
    documented = gitignore_spec(require(settings, "documented", where)).match_file(path)
    return comment_gaps(text, template, documented, require(settings, "width", where))
