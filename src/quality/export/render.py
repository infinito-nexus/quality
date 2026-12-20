import json

import yaml

from quality import QualityError
from quality.ruledata import BUILTIN, require

DRIFT = "tool-config-drift"
CODACY = "codacy"
WHERE = f"settings of builtin {DRIFT}"


def drift_settings(data) -> dict:
    """
    Args:
        data: Loaded rule data.

    Returns:
        The enforcer settings of the one rule naming the tool-config-drift
        builtin, which hold every export.

    Raises:
        QualityError: No rule or more than one names it.
    """
    found = [
        settings
        for rule in data.rules
        if isinstance(rule.enforcer, dict)
        for settings in rule.enforcer.values()
        if settings.get(BUILTIN) == DRIFT
    ]
    if len(found) != 1:
        raise QualityError(f"rule data: exactly one rule must name builtin {DRIFT!r}")
    return found[0]


def export_settings(settings: dict, name: str) -> dict:
    """
    Args:
        settings: Settings of the tool-config-drift builtin.
        name: Export name, such as ruff.

    Returns:
        The settings of that export.

    Raises:
        QualityError: The rule data knows no export of that name.
    """
    exports = require(settings, "exports", WHERE)
    if name not in exports:
        message = f"quality export knows no tool {name!r}; choose from {', '.join(sorted(exports))}"
        raise QualityError(message)
    return exports[name]


def limit_of(data, rule_id: str) -> int:
    """
    Args:
        data: Loaded rule data.
        rule_id: Id of a catalogue rule with a metric.

    Returns:
        That rule's limit.

    Raises:
        QualityError: No metric rule has that id.
    """
    found = [rule for rule in data.rules if rule.id == rule_id and rule.metric is not None]
    if len(found) != 1:
        raise QualityError(f"rule data: an export names {rule_id!r}, which is no metric rule")
    return found[0].metric["limit"]


def style_of(settings: dict, style: str | None) -> dict | None:
    """
    Args:
        settings: Settings of the tool-config-drift builtin.
        style: Name of the repository's docstring style, or None.

    Returns:
        The `select` and `ignore` codes of that style, or None without one.

    Raises:
        QualityError: The rule data knows no style of that name.
    """
    if style is None:
        return None
    styles = require(settings, "docstring_styles", WHERE)
    if style not in styles:
        message = f"docstring style {style!r} is none of {', '.join(sorted(styles))}"
        raise QualityError(message)
    return styles[style]


def exempt_pairs(export: dict, test_dirs: list) -> list:
    return [(export["tests_key"], list(test_dirs))] if "tests_key" in export else []


def select_pairs(export: dict, style: dict | None) -> list:
    """
    Args:
        export: Settings of one export.
        style: Codes of the declared docstring style, or None.

    Returns:
        The selected codes under the export's `select_key`, the style's
        selection added; nothing for an export without one.
    """
    if "select_key" not in export:
        return []
    codes = list(require(export, "select", WHERE))
    if style is not None:
        codes += require(style, "select", WHERE)
    return [(export["select_key"], codes)]


def ignore_pairs(export: dict, style: dict | None) -> list:
    if style is None or "ignore_key" not in export:
        return []
    return [(export["ignore_key"], list(require(style, "ignore", WHERE)))]


def limit_pairs(export: dict, data) -> list:
    limits = require(export, "limits", WHERE)
    return [(key, limit_of(data, limits[key])) for key in sorted(limits)]


def nested(pairs: list) -> dict:
    """
    Args:
        pairs: (dotted key, value) in output order.

    Returns:
        The values in mappings nested along each key's dots.
    """
    document = {}
    for key, value in pairs:
        *parents, leaf = key.split(".")
        table = document
        for part in parents:
            table = table.setdefault(part, {})
        table[leaf] = value
    return document


def toml_value(value) -> str:
    if isinstance(value, list):
        return f"[{', '.join(toml_value(item) for item in value)}]"
    return json.dumps(value)


def toml_lines(table: dict, path: tuple) -> list:
    """
    Args:
        table: Mapping of one TOML table.
        path: Its dotted name as parts, empty for the root.

    Returns:
        Its header, its values and a blank line, then each subtable the same way.
    """
    values = [(key, value) for key, value in table.items() if not isinstance(value, dict)]
    lines = []
    if values:
        lines += [f"[{'.'.join(path)}]"] if path else []
        lines += [f"{key} = {toml_value(value)}" for key, value in values]
        lines.append("")
    for key, value in table.items():
        if isinstance(value, dict):
            lines += toml_lines(value, (*path, key))
    return lines


def toml_text(pairs: list) -> str:
    return "\n".join(toml_lines(nested(pairs), ()))


def yaml_text(pairs: list) -> str:
    return yaml_document(nested(pairs))


def yaml_document(document: dict) -> str:
    return yaml.safe_dump(document, sort_keys=False, explicit_start=True, default_flow_style=False)


def argument_text(pairs: list) -> str:
    return "".join(f"{key}={value}\n" for key, value in pairs)


FORMATS = {"toml": toml_text, "yaml": yaml_text, "arguments": argument_text}


def codacy_document(export: dict, data, test_dirs: list) -> dict:
    """
    Args:
        export: Settings of the codacy export.
        data: Loaded rule data.
        test_dirs: Folders exempt from the test engines.

    Returns:
        `engines` with the test folders excluded from each test engine and
        every engine whose tool quality runs switched off, by name.

    Raises:
        QualityError: A covered engine names a tool outside tools.yml.
    """
    pattern = require(export, "test_pattern", WHERE)
    engines = {
        engine: {"exclude_paths": [pattern.format(folder=folder) for folder in test_dirs]}
        for engine in require(export, "test_engines", WHERE)
    }
    for engine, tool in require(export, "covered_engines", WHERE).items():
        data.tool(tool)
        engines[engine] = {"enabled": False}
    return {"engines": dict(sorted(engines.items()))}


def render(name: str, settings: dict, data, style: str | None) -> str:
    """
    Args:
        name: Export name, such as ruff.
        settings: Settings of the tool-config-drift builtin.
        data: Loaded rule data, whose metric rules give every number.
        style: Name of the repository's docstring style, or None.

    Returns:
        The text of the export's config file.

    Raises:
        QualityError: See export_settings, limit_of, style_of and
            codacy_document, or the export names an unknown format.
    """
    export = export_settings(settings, name)
    test_dirs = require(settings, "test_dirs", WHERE)
    form = require(export, "format", WHERE)
    if form == CODACY:
        return yaml_document(codacy_document(export, data, test_dirs))
    if form not in FORMATS:
        raise QualityError(f"rule data: export {name} names unknown format {form!r}")
    codes = style_of(settings, style)
    pairs = exempt_pairs(export, test_dirs) + select_pairs(export, codes) + ignore_pairs(export, codes)
    return FORMATS[form](pairs + limit_pairs(export, data))


def operator_steps(name: str, settings: dict, data) -> list:
    """
    Args:
        name: Export name.
        settings: Settings of the tool-config-drift builtin.
        data: Loaded rule data.

    Returns:
        The settings the export cannot carry, each as one line for the
        operator, with the limit of the rule it names filled in.
    """
    export = export_settings(settings, name)
    if "ui_steps" not in export:
        return []
    return [
        step["text"].format(limit=limit_of(data, step["rule"])) if "rule" in step else step["text"]
        for step in export["ui_steps"]
    ]
