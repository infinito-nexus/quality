import time

import pytest

from quality.generic.naming import shown_names
from quality.generic.workflows import composed

COUNT = 5000
BUDGET = 3.0
KEYS = "".join(f"    k{index}: 1\n" for index in range(COUNT))


@pytest.mark.parametrize(
    "text",
    [
        "jobs:\n  a: &a\n    name: One\n" + KEYS + "".join(f"  b{index}: *a\n" for index in range(COUNT)),
        "jobs:\n  a:\n   steps:\n   - &a\n    name: One\n" + KEYS + "   - *a\n" * COUNT,
        "on:\n workflow_dispatch:\n  inputs:\n   a: &a\n    description: One\n" + KEYS + "".join(f"   b{index}: *a\n" for index in range(COUNT)),
    ],
    ids=["jobs", "steps", "inputs"],
)
def test_a_node_many_aliases_name_is_read_once(text):
    root = composed(text.encode())
    start = time.process_time()
    assert [node.value for node in shown_names(root)] == ["One"]
    assert time.process_time() - start < BUDGET
