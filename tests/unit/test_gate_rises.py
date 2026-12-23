import random
from collections import Counter
from itertools import chain, combinations, product

import pytest

from quality.gate import Hit, baseline_of, new_hits
from quality.ruledata import Rule

RULE = Rule("coding.fixture", "low", "summary", {}, False, None, False, False, False, None, None, False, None, None, None, False, False, None)
SOURCES = range(4)
FILES = range(4)
GONE = 4


def side(counts: Counter) -> list:
    """
    Args:
        counts: Pair of source line and file to how often the file holds it.

    Returns:
        One finding per occurrence, all with one message.
    """
    return [
        Hit(RULE, f"{file}.py", 10 * source + copy, "m", f"line {source}", None, "", None, False, frozenset(), ())
        for (source, file), count in counts.items()
        for copy in range(count)
    ]


def drawn(draw: random.Random, held: tuple, share: float) -> tuple:
    """
    Args:
        draw: Source of the numbers.
        held: How often the old side may hold a pair of the new side.
        share: How many of the new side's lines the change adds.

    Returns:
        The old and the new side as side() reads them, and the lines the
        change adds. The old side also holds a file and a source line of its
        own, so a rise has limits no single pair shows.
    """
    new = Counter({pair: draw.choice((0, 0, 0, 2, 5)) for pair in product(SOURCES, FILES)})
    old = Counter({pair: draw.choice(held) for pair in product(SOURCES, FILES)})
    old.update({(source, GONE): draw.randrange(6) for source in SOURCES})
    old.update({(GONE, file): draw.randrange(6) for file in FILES})
    added = {}
    for hit in side(new):
        if draw.random() < share:
            added.setdefault(hit.path, set()).add(hit.line)
    return old, new, added


def subsets(items) -> list:
    listed = list(items)
    return list(chain.from_iterable(combinations(listed, size) for size in range(len(listed) + 1)))


def most_new(pairs: Counter, sources: dict, files: dict) -> int:
    """
    Args:
        pairs: How far each source line rose in each file.
        sources: How far each source line rose in all files.
        files: How far each file rose over all source lines.

    Returns:
        How many findings the three allow together: the smallest cut of the
        flow from source lines over pairs to files.
    """
    return min(
        sum(sources[source] for source in SOURCES if source not in inside)
        + sum(files[file] for file in reached)
        + sum(pairs[source, file] for source in inside for file in FILES if file not in reached)
        for inside in subsets(SOURCES)
        for reached in subsets(FILES)
    )


def per_source(counts: Counter) -> Counter:
    return sum((Counter({source: count}) for (source, _), count in counts.items()), Counter())


def per_file(counts: Counter) -> Counter:
    return sum((Counter({file: count}) for (_, file), count in counts.items()), Counter())


def on_added(hit: Hit, added: dict) -> bool:
    return hit.line in added.get(hit.path, ())


def added_lines_first(head: list, found: list, added: dict) -> bool:
    """
    Args:
        head: Findings of the new side.
        found: Those the gate reports.
        added: Per file the line numbers the change adds.

    Returns:
        Whether every reported finding on an old line has all equal findings
        of its file on added lines beside it.
    """
    reported = {id(hit) for hit in found}
    left_out = {(hit.source, hit.path) for hit in head if on_added(hit, added) and id(hit) not in reported}
    return not any((hit.source, hit.path) in left_out for hit in found if not on_added(hit, added))


@pytest.mark.parametrize(("held", "share"), [((0,), 0.3), ((0, 0, 1), 0.6)], ids=["new places only", "places with old findings"])
def test_the_gate_reports_as_many_findings_as_the_rises_allow_and_of_equal_ones_the_added(held, share):
    draw = random.Random(20261223)
    for _ in range(300):
        old, new, added = drawn(draw, held, share)
        rises = new - old, per_source(new) - per_source(old), per_file(new) - per_file(old)
        head = side(new)
        found = new_hits(head, baseline_of(side(old), {}), added)
        reported = Counter((int(hit.source.removeprefix("line ")), int(hit.path.removesuffix(".py"))) for hit in found)
        assert len(found) == most_new(*rises)
        assert (reported <= rises[0], per_source(reported) <= rises[1], per_file(reported) <= rises[2]) == (True, True, True)
        assert added_lines_first(head, found, added)
