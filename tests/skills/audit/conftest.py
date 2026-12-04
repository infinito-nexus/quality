import pytest

from tests.skills.audit.support import Target


@pytest.fixture
def target(tmp_path):
    return Target(tmp_path)
