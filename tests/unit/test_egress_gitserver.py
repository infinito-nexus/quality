import pytest

from tests.egress.gitserver import redirect_target

BASE = "https://canary.fixture.test"


def test_a_redirect_carries_the_requested_path_and_query():
    target = "/redirect/info/refs?service=git-upload-pack"
    assert redirect_target(BASE, target) == BASE + target


@pytest.mark.parametrize("target", ["/a\r\nSet-Cookie: x=1", "/a\nX: 1", "/a\rX: 1"], ids=["crlf", "lf", "cr"])
def test_a_request_target_with_a_line_break_never_reaches_the_location_header(target):
    with pytest.raises(ValueError, match="line break"):
        redirect_target(BASE, target)
