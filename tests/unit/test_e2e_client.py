from types import SimpleNamespace

import pytest

from tests.e2e.support import Client


class Core:
    """
    Attributes:
        ran: The command lines given to it, none of which it runs.
    """

    def __init__(self):
        self.ran = []

    def shell(self, line: str, _stdin: str | None) -> None:
        self.ran.append(line)


@pytest.fixture
def client() -> Client:
    return Client(SimpleNamespace(core=Core(), hosts=["quality.example", "auth.example"], curl_options=[]))


@pytest.mark.parametrize("url", ["https://quality.example/a?b=c", "https://auth.example/realms"])
def test_an_address_of_the_stack_is_asked_as_an_address(client, url):
    client.curl(url)
    [line] = client.stack.core.ran
    assert line.endswith(f'"--url" "{url}"')


@pytest.mark.parametrize(
    "url",
    [
        "--config=/etc/hostname",
        "-K/etc/hostname",
        "",
        "http://quality.example/",
        "file:///etc/hostname",
        "https://other.example/",
        "https://quality.example@other.example/",
        "https://quality.example:8443/",
        "//quality.example/",
    ],
)
def test_no_other_address_reaches_curl(client, url):
    with pytest.raises(ValueError, match="is no https address of quality.example or auth.example"):
        client.curl(url)
    assert client.stack.core.ran == []
