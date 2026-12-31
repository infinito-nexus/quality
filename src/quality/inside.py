import os
from pathlib import Path


def places(path: str) -> set:
    """
    Args:
        path: An absolute path, `..` in it included.

    Returns:
        Where the system finds it, and where it and each folder above it lead
        once each `..` in its text has taken one name away.
    """
    short = Path(os.path.abspath(path))
    return {Path(os.path.realpath(place)) for place in (path, short, *short.parents)}


def leads_into(path: str, roots: list) -> bool:
    """
    Args:
        path: As for places().
        roots: Resolved directories.

    Returns:
        Whether one of its places() lies in one of roots.
    """
    return any(place.is_relative_to(root) for place in places(path) for root in roots)
