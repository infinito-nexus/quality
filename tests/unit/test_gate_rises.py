import random
from collections import Counter
from itertools import chain, combinations, product

from quality.gate import Hit, baseline_of, new_hits
from quality.ruledata import Rule

RULE = Rule("coding.fixture", "low", "summary", {}, False, None, False, False, False, None, None, False, None, None, None, False, False)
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


def drawn(draw: random.Random) -> tuple:
    """
    Args:
        draw: Source of the numbers.

    Returns:
        The old and the new side as side() reads them, and the lines the
        change adds. What the change removes stands in a file and on a source
        line of its own, so it limits a rise and no single pair.
    """
    new = Counter({pair: draw.choice((0, 0, 1, 3)) for pair in product(SOURCES, FILES)})
    old = Counter({(source, GONE): draw.randrange(6) for source in SOURCES})
    old.update({(GONE, file): draw.randrange(6) for file in FILES})
    added = {}
    for hit in side(new):
        if draw.random() < 0.3:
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


def per_source(counts: Counter) -> dict:
    return {source: sum(counts[source, file] for file in FILES) for source in SOURCES}


def per_file(counts: Counter) -> dict:
    return {file: sum(counts[source, file] for source in SOURCES) for file in FILES}


def within(found: dict, allowed: dict) -> bool:
    return all(found[key] <= allowed[key] for key in allowed)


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


def test_the_gate_reports_as_many_findings_as_the_rises_allow_and_added_lines_first():
    draw = random.Random(20261223)
    for _ in range(300):
        old, new, added = drawn(draw)
        sources = {source: max(0, count - old[source, GONE]) for source, count in per_source(new).items()}
        files = {file: max(0, count - old[GONE, file]) for file, count in per_file(new).items()}
        head = side(new)
        found = new_hits(head, baseline_of(side(old), {}), added)
        reported = Counter((int(hit.source.removeprefix("line ")), int(hit.path.removesuffix(".py"))) for hit in found)
        assert len(found) == most_new(new, sources, files)
        assert within(reported, new)
        assert within(per_source(reported), sources)
        assert within(per_file(reported), files)
        assert added_lines_first(head, found, added)
