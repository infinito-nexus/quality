import pytest

from quality.limit.board import BOARD


@pytest.fixture(autouse=True)
def each_test_leaves_a_clear_board():
    yield
    BOARD.clear(None)
