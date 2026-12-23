from __future__ import annotations

import argparse
import math
import re

DASH = "-"
NEW = "new"
UNKNOWN = "?"
ESTIMATE = "~"
METRICS = ("fix", "break", "tokens", "velocity", "security", "score")
BLOCK_EXTRAS = ("legal", "architecture", "ux", "branch", "history")
NOTED = (*METRICS, *BLOCK_EXTRAS)
QUOTIENT = re.compile(r"\d+(?:\.\d+)?:\d+(?:\.\d+)?")


def number(text: str) -> float:
    """
    Args:
        text: a command-line value meant as a number.

    Returns:
        The value as a float; argparse.ArgumentTypeError otherwise.
    """
    try:
        return float(text)
    except ValueError:
        message = f"{text!r} is not a number"
    raise argparse.ArgumentTypeError(message)


def percent(text: str) -> float:
    """
    Args:
        text: a command-line value meant as a percentage.

    Returns:
        The value as a float within 0..100; argparse.ArgumentTypeError otherwise.
    """
    value = number(text)
    if not 0 <= value <= 100:
        raise argparse.ArgumentTypeError(f"{text!r} is outside 0..100")
    return value


def cost(text: str) -> float | str:
    if text in (DASH, NEW):
        return text
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is neither a number, {DASH!r} nor {NEW!r}") from None
    if not math.isfinite(value) or value <= 0:
        raise argparse.ArgumentTypeError(f"{text!r} must be a positive number")
    return value


def estimate(text: str) -> tuple[float, str]:
    mark = ESTIMATE if text.startswith(ESTIMATE) else ""
    return percent(text.removeprefix(ESTIMATE)), mark


def legal(text: str) -> tuple[float, str] | None:
    """
    Args:
        text: `<n>`, `~<n>` or `-` from the command line.

    Returns:
        estimate() of it, None for `-`: not measured.
    """
    return None if text == DASH else estimate(text)


def architecture(text: str) -> tuple[float, str] | None:
    """
    Args:
        text: `<n>` or `-` from the command line.

    Returns:
        The percentage without a mark, None for `-`: not measured.
    """
    return None if text == DASH else (percent(text), "")


def worth(text: str) -> str:
    if text == UNKNOWN or QUOTIENT.fullmatch(text):
        return text
    raise argparse.ArgumentTypeError(f"{text!r} is neither n:n nor {UNKNOWN!r}")


def count(text: str) -> int:
    if not text.isdigit():
        raise argparse.ArgumentTypeError(f"{text!r} is not a count")
    return int(text)


def note(text: str) -> tuple[str, str]:
    key, sep, body = text.partition("=")
    if not sep or key not in NOTED or not body.strip() or not body.isprintable():
        raise argparse.ArgumentTypeError(f"{text!r} is not <metric>=<one line of text>, metric one of {', '.join(NOTED)}")
    return key, body.strip()
