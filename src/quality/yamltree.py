import yaml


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
