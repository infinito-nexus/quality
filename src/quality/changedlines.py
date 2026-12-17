from collections.abc import Callable

from quality.adapters.base import chunked_groups
from quality.patch import ALL_LINES


def changed_lines(changes: list, diff: Callable, hits: list, budget: int) -> dict:
    """
    Args:
        changes: Change records of the change under review.
        diff: Called with one list of paths, returns parse_added_lines of
            their patch.
        hits: Findings whose lines the caller weighs.
        budget: Byte cap of one git command line.

    Returns:
        Per changed file holding one of those findings or one half of their
        pairs the line numbers the change adds. The old side of a rename
        shares its command line, so git pairs the two. A file whose content
        the change alters but whose patch holds no header for it counts as
        added on every line, so a gap in the patch never drops a finding
        nor keeps a nocheck the base side lacks.
    """
    current = {change.path: change for change in changes if change.status != "deleted"}
    held = sorted(({hit.path for hit in hits} | {side[0] for hit in hits for side in hit.group}) & current.keys())
    groups = [[path, current[path].old_path] if current[path].old_path not in ("", path) else [path] for path in held]
    added = {}
    for chunk in chunked_groups(groups, budget):
        added |= diff(chunk)
    return {**{path: ALL_LINES for path in held if current[path].old_oid != current[path].oid}, **added}
