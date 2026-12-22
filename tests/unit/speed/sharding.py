import argparse


def shard(text: str) -> tuple:
    """
    Args:
        text: `<index>/<count>`, the index from 1 to the count.

    Returns:
        Index and count.

    Raises:
        argparse.ArgumentTypeError: The text names no such pair.
    """
    index, _, count = text.partition("/")
    if not (index.isdecimal() and count.isdecimal() and 1 <= int(index) <= int(count)):
        raise argparse.ArgumentTypeError(f"{text!r} is no shard: name it <index>/<count>, such as 1/3")
    return int(index), int(count)


def split(items: list, part: tuple) -> tuple:
    """
    Args:
        items: Every collected test, in the order each shard collects them.
        part: A shard() pair.

    Returns:
        The tests of that shard, every count-th from its index on, and the
        rest. Each test is in the shard of exactly one index.
    """
    index, count = part
    kept = items[index - 1 :: count]
    return kept, [item for position, item in enumerate(items) if position % count != index - 1]
