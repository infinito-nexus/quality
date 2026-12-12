from dataclasses import dataclass

from quality.embedded.markup import (
    SCRIPT,
    STYLE,
    block_size,
    declarations,
    elements,
    handler,
    measured,
    structure,
)
from quality.gate import code_hit, metric_hit
from quality.ruledata import require
from quality.suppress import waived_row

PROSE_KINDS = frozenset({"markdown", "mdx"})
TEMPLATE_KINDS = frozenset({"markup-template"})
UNITS = ("lines", "characters")
STYLE_ATTRIBUTE = "style attribute"


@dataclass(frozen=True)
class Markup:
    """
    Args:
        blocks: (name, line, (lines, characters)) per measured script or
            style element, see measured() and block_size().
        styles: (line, declarations) per `style` attribute with a value.
        handlers: (line, name) per `on*=` event handler attribute.
    """

    blocks: tuple
    styles: tuple
    handlers: tuple


def markup_of(snapshot, path: str) -> Markup:
    """
    Args:
        snapshot: Snapshot holding the file.
        path: A markup file.

    Returns:
        What the markup builtins read of it, parsed once per snapshot.
    """
    if path not in snapshot.markup_cache:
        found = markup_elements(snapshot, path)
        attributes = [attribute for element in found for attribute in element.attributes]
        snapshot.markup_cache[path] = Markup(sized_blocks(found), style_declarations(attributes), event_handlers(attributes))
    return snapshot.markup_cache[path]


def sized_blocks(found: list) -> tuple:
    return tuple((element.name, element.line, block_size(element)) for element in found if measured(element))


def style_declarations(attributes: list) -> tuple:
    return tuple(
        (attribute.line, declarations(attribute.value))
        for attribute in attributes
        if attribute.name == STYLE and attribute.value is not None
    )


def event_handlers(attributes: list) -> tuple:
    return tuple((attribute.line, attribute.name) for attribute in attributes if handler(attribute))


def markup_elements(snapshot, path: str) -> list:
    """
    Args:
        snapshot: Snapshot holding the file.
        path: A markup file.

    Returns:
        Its Element entries; a file holding a NUL has none. A Jinja file
        and a `markup-template` file are parsed with their template tags
        blanked, Markdown with its code blocks and spans blanked.
    """
    data = snapshot.text(path)
    if data is None:
        return []
    text = data.decode("utf-8", "replace")
    kinds = snapshot.kinds_of(path)
    template = bool(kinds & (TEMPLATE_KINDS | frozenset(snapshot.kind_map.templates)))
    return elements(text, structure(text, template, bool(kinds & PROSE_KINDS)))


def oversized(rule, markup: Markup, name: str) -> list:
    """
    Args:
        rule: Rule whose metric sets `limit`, the logical lines, and
            `characters`.
        markup: What the builtins read of one file.
        name: `script` or `style`.

    Returns:
        (line, value, entity) per measured element of that name over
        either limit, its lines where they are over, else its characters.
    """
    limits = (rule.metric["limit"], require(rule.metric, "characters", f"metric of {rule.id}"))
    hits = []
    for element, line, size in markup.blocks:
        if element == name:
            over = [
                (value, f"{name} {unit}")
                for value, limit, unit in zip(size, limits, UNITS, strict=True)
                if value > limit
            ]
            hits += [(line, *over[0])] if over else []
    return hits


def placed(rule, snapshot, path: str, found: list) -> list:
    taken = {row for row, _, _ in found}
    return [
        metric_hit(rule, path, waived_row(snapshot, path, row, rule.id, taken), value, entity)
        for row, value, entity in found
    ]


def markup_scripts(item, snapshot) -> list:
    """
    Args:
        item: Bound rule with its markup files.
        snapshot: Snapshot holding the files.

    Returns:
        One metric finding per executable script element over the line or
        the character limit, on its opening tag; see waived_row() for a
        nocheck on the line above.
    """
    rule = item.binding.rule
    hits = []
    for path in item.files:
        hits += placed(rule, snapshot, path, oversized(rule, markup_of(snapshot, path), SCRIPT))
    return hits


def inline_styles(item, snapshot) -> list:
    """
    Args:
        item: Bound rule with its markup files; its metric also sets
            `declarations`, the most a `style` attribute may hold.
        snapshot: Snapshot holding the files.

    Returns:
        One metric finding per style element over the line or the
        character limit, on its opening tag, and per `style` attribute
        with more declarations than allowed, on its name.
    """
    rule = item.binding.rule
    most = require(rule.metric, "declarations", f"metric of {rule.id}")
    hits = []
    for path in item.files:
        markup = markup_of(snapshot, path)
        crowded = [(line, count, STYLE_ATTRIBUTE) for line, count in markup.styles if count > most]
        hits += placed(rule, snapshot, path, oversized(rule, markup, STYLE) + crowded)
    return hits


def inline_handlers(item, snapshot) -> list:
    """
    Args:
        item: Bound rule with its markup files.
        snapshot: Snapshot holding the files.

    Returns:
        One finding per `on*=` event handler attribute, on its name.
    """
    rule = item.binding.rule
    hits = []
    for path in item.files:
        found = markup_of(snapshot, path).handlers
        taken = {row for row, _ in found}
        hits += [
            code_hit(rule, path, waived_row(snapshot, path, row, rule.id, taken), name, snapshot)
            for row, name in found
        ]
    return hits
