import pytest

from tests.unit.needs import demand, lacking


@pytest.mark.needs("ruff")
@pytest.mark.parametrize("number", range(8))
def test_with_a_tool(number: int):
    assert number in range(8)


def test_with_a_tool_its_helper_asks_for():
    demand("ruff")


def test_ci_goes_without():
    lacking("medusa", "medusa is not on PATH")
