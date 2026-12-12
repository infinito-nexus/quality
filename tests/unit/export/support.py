from dataclasses import replace
from pathlib import Path

from quality.export.render import drift_settings
from quality.ruledata import load

RULES = Path(__file__).resolve().parents[3] / "rules"
DATA = load(RULES)
SETTINGS = drift_settings(DATA)
ARGS_RETURNS = "args-returns"


def with_limits(limits: dict):
    """
    Args:
        limits: Rule id to the limit its metric gets.

    Returns:
        The catalogue's rule data with those limits.
    """
    rules = tuple(
        replace(rule, metric={**rule.metric, "limit": limits[rule.id]}) if rule.id in limits else rule
        for rule in DATA.rules
    )
    return replace(DATA, rules=rules)
