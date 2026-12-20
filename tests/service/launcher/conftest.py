import pytest

from tests.service.support import Harness


@pytest.fixture
def harness(tmp_path):
    return Harness(tmp_path)
