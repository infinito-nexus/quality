import argparse

import pytest

from tests.unit.speed.sharding import shard, split


@pytest.mark.parametrize(("tests", "count"), [(10, 3), (2, 3), (9, 1), (0, 2)])
def test_the_shards_hold_every_test_once(tests, count):
    items = list(range(tests))
    parts = [split(items, (index, count)) for index in range(1, count + 1)]
    assert sorted(item for kept, _rest in parts for item in kept) == items
    assert all(sorted(kept + rest) == items for kept, rest in parts)


def test_a_shard_is_named_by_index_and_count():
    assert shard("2/3") == (2, 3)


@pytest.mark.parametrize("text", ["0/3", "4/3", "1", "1/", "/3", "a/b", "-1/3", "1/3/5", ""])
def test_anything_else_is_refused(text):
    with pytest.raises(argparse.ArgumentTypeError):
        shard(text)
