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


def oversized(rule, found: list, name: str) -> list:
    """
    Args:
        rule: Rule whose metric sets `limit`, the logical lines, and
            `characters`.
        found: Elements of one file.
        name: `script` or `style`.

    Returns:
        (line, value, entity) per measured element of that name over
        either limit, its lines where they are over, else its characters.
    """
    limits = (rule.metric["limit"], require(rule.metric, "characters", f"metric of {rule.id}"))
    hits = []
    for element in found:
        if element.name == name and measured(element):
            over = [
                (value, f"{name} {unit}")
                for value, limit, unit in zip(block_size(element), limits, UNITS, strict=True)
                if value > limit
            ]
            hits += [(element.line, *over[0])] if over else []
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
        hits += placed(rule, snapshot, path, oversized(rule, markup_elements(snapshot, path), SCRIPT))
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
        found = markup_elements(snapshot, path)
        counted = [
            (attribute.line, declarations(attribute.value), STYLE_ATTRIBUTE)
            for element in found
            for attribute in element.attributes
            if attribute.name == STYLE and attribute.value is not None
        ]
        crowded = [entry for entry in counted if entry[1] > most]
        hits += placed(rule, snapshot, path, oversized(rule, found, STYLE) + crowded)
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
        found = [
            (attribute.line, attribute.name)
            for element in markup_elements(snapshot, path)
            for attribute in element.attributes
            if handler(attribute)
        ]
        taken = {row for row, _ in found}
        hits += [
            code_hit(rule, path, waived_row(snapshot, path, row, rule.id, taken), name, snapshot)
            for row, name in found
        ]
    return hits
