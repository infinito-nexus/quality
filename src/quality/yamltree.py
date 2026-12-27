import contextlib
import re

import yaml

YAML_LOADER = yaml.CSafeLoader if yaml.__with_libyaml__ else yaml.SafeLoader
DEEPEST = 100
TOO_DEEP = f"nests more than {DEEPEST} levels"
TAG_CHARACTERS = 5_000_000
INDICATORS = re.compile(rb"[\0 ?:-]+")
TAG_LINE = re.compile(rb"%\0?T\0?A\0?G")
STANDARD = "tag:yaml.org,2002:"


class TooLarge(yaml.YAMLError):
    pass


def oversize(data) -> str | None:
    """
    Args:
        data: YAML text or bytes.

    Returns:
        What makes it too large to compose: more than DEEPEST levels, or
        tags of more than TAG_CHARACTERS characters together, which a short
        text reaches where a `%TAG` line declares a long prefix or many
        nodes name a STANDARD tag as `!!`. None
        without either. A bracket opens at most two levels and so does a
        column of indentation, so most files need no parser; the events of
        the others are counted, which keeps none. libyaml refuses some text
        that PyYAML reads, so the slower reader counts what the fast one
        refuses.
    """
    raw = data.encode("utf-8", "surrogatepass") if isinstance(data, str) else data
    column = max(map(len, INDICATORS.findall(raw)), default=0)
    short = TAG_LINE.search(raw) is None and (b"!" not in raw or len(raw) + raw.count(b"!") * len(STANDARD) <= TAG_CHARACTERS)
    if short and 2 * (raw.count(b"[") + raw.count(b"{") + column + 1) <= DEEPEST:
        return None
    for loader in (YAML_LOADER, yaml.SafeLoader):
        with contextlib.suppress(yaml.YAMLError):
            return counted(yaml.parse(data, Loader=loader))
    return None


def counted(events) -> str | None:
    level = characters = 0
    for event in events:
        if isinstance(event, yaml.CollectionEndEvent):
            level -= 1
        elif isinstance(event, (yaml.ScalarEvent, yaml.CollectionStartEvent)):
            level += isinstance(event, yaml.CollectionStartEvent)
            characters += len(event.tag or "")
        if level > DEEPEST:
            return TOO_DEEP
        if characters > TAG_CHARACTERS:
            return f"names tags of more than {TAG_CHARACTERS} characters"
    return None


def height(roots: list) -> int:
    """
    Args:
        roots: Composed YAML nodes, aliases shared.

    Returns:
        The sequences and mappings on the longest way down from one of
        them.

    Raises:
        yaml.YAMLError: See upwards().
    """
    heights = {}
    for node in upwards(roots):
        heights[id(node)] = 0 if isinstance(node, yaml.ScalarNode) else 1 + max((heights[id(child)] for child in below(node)), default=0)
    return max(heights.values(), default=0)


def upwards(roots: list):
    """
    Args:
        roots: Composed YAML nodes, aliases shared.

    Yields:
        Each node once, after the nodes it holds.

    Raises:
        yaml.YAMLError: An alias names a node that holds it, a way without
            end.
    """
    done, above, waiting = set(), set(), [(root, False) for root in roots]
    while waiting:
        node, ready = waiting.pop()
        if ready:
            above.remove(id(node))
            done.add(id(node))
            yield node
        elif id(node) in above:
            raise yaml.YAMLError("an alias names a node that holds it")
        elif id(node) not in done:
            above.add(id(node))
            waiting.append((node, True))
            waiting += [(child, False) for child in below(node)]


def below(node) -> list:
    if isinstance(node, yaml.MappingNode):
        return [part for pair in node.value for part in pair]
    return node.value if isinstance(node, yaml.SequenceNode) else []
