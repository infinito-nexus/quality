from quality import QualityError
from quality.declared import document, known_keys

PATH = ".quality/conventions.yml"
PREFIX = "convention."
ENABLED = "enabled"
OFF = "disabled"
KEYS = (ENABLED, OFF)


def listed(value, conventions: frozenset) -> frozenset:
    """
    Args:
        value: The `disabled` value as read, or None without one.
        conventions: Every convention rule id of the catalogue.

    Returns:
        The ids it names.

    Raises:
        QualityError: It is no list of strings or names an id outside
            the catalogue's convention rules.
    """
    if value is None:
        return frozenset()
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise QualityError(f"{PATH}: {OFF} must be a list of rule ids")
    unknown = sorted(set(value) - conventions)
    if unknown:
        raise QualityError(f"{PATH}: {OFF} names no catalogue {PREFIX}* rule: {', '.join(unknown)}")
    return frozenset(value)


def silenced(declared: dict | None, rule_ids: list) -> frozenset:
    """
    Args:
        declared: Content of .quality/conventions.yml, or None without it.
        rule_ids: Every rule id of the catalogue.

    Returns:
        The convention rule ids the repository turns off: all of them under
        `enabled: false`, else the ids `disabled` lists.

    Raises:
        QualityError: The file holds another key, `enabled` other than true
            or false, or a malformed `disabled`.
    """
    if declared is None:
        return frozenset()
    known_keys(declared, KEYS, PATH)
    enabled = declared.get(ENABLED)
    if ENABLED in declared and type(enabled) is not bool:
        raise QualityError(f"{PATH}: {ENABLED} must be true or false")
    conventions = frozenset(rule_id for rule_id in rule_ids if rule_id.startswith(PREFIX))
    off = listed(declared.get(OFF), conventions)
    return conventions if enabled is False else off


def switched(snapshot, rules: tuple, predicate):
    """
    Args:
        snapshot: Snapshot whose .quality/conventions.yml decides; each side
            of a --base check reads its own.
        rules: Every catalogue rule.
        predicate: Selects the rules of this run.

    Returns:
        The predicate without the convention rules that file turns off.
    """
    off = silenced(document(snapshot, PATH), [rule.id for rule in rules])
    return lambda rule: rule.id not in off and predicate(rule)
