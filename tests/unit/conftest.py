import pytest

from quality.limit.board import BOARD


@pytest.fixture(autouse=True)
def each_test_has_a_clear_board():
    BOARD.clear(None)
    yield
    BOARD.clear(None)
