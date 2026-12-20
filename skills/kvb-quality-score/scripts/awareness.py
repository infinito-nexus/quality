from __future__ import annotations

import argparse

AWARE_MIN = 80
FIELDS = ("branch", "history")


def branch_match(text: str) -> str:
    """
    Args:
        text: `<branch>:<path>` from the command line.

    Returns:
        `<path> on <branch>`; argparse.ArgumentTypeError when either part is empty.
    """
    ref, sep, path = text.partition(":")
    if not sep or not ref.strip() or not path.strip() or not text.isprintable():
        raise argparse.ArgumentTypeError(f"{text!r} is not <branch>:<path>")
    return f"{path.strip()} on {ref.strip()}"


def history_match(text: str) -> str:
    """
    Args:
        text: `<sha> <why>` from the command line.

    Returns:
        The text trimmed; argparse.ArgumentTypeError without a sha and a reason.
    """
    sha, _, why = text.strip().partition(" ")
    if not sha or not why.strip() or not text.isprintable():
        raise argparse.ArgumentTypeError(f"{text!r} is not '<sha> <why>'")
    return text.strip()


def below(name: str, value: float | None, match: str | None) -> str | None:
    """
    Args:
        name: the lower-case label of the field.
        value: its percentage, None when the flag was left out.
        match: the text of its match flag, None when left out.

    Returns:
        The gate cause naming the match when value is under AWARE_MIN, else None.
    """
    if value is None or value >= AWARE_MIN:
        return None
    named = f" ({match})" if match else ""
    return f"{name} {value:g} % < {AWARE_MIN}{named}"


def shown(value: float | None) -> str:
    """
    Args:
        value: the percentage of a field, None when its flag was left out.

    Returns:
        `<n> %`, or `–` when left out.
    """
    return "–" if value is None else f"{value:g} %"


def attach(args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    """
    Args:
        args: the parsed arguments; a match joins args.note as the note of its field.
        parser: the parser that reports a match given without its value.
    """
    for key in FIELDS:
        matched = getattr(args, f"{key}_match")
        if matched and getattr(args, key) is None:
            parser.error(f"--{key}-match needs --{key}")
        if matched:
            args.note.append((key, matched))
