import socket
import ssl
import time
from dataclasses import replace

import pytest

from quality.online.address import public
from quality.online.network import (
    Call,
    NoEntry,
    Unanswered,
    addresses_of,
    exchange,
    proxied,
    system_network,
)
from tests.unit.online.support import LOCAL, NO_ENTRY, OUTSIDE, head, network_to

LIMIT = 65536
CHUNK = b"x" * 1024


def asked(network, call: Call, seconds: float):
    return exchange(network, call, LIMIT, time.monotonic() + seconds)


@pytest.mark.parametrize(
    "url",
    [
        "ftp://site.dev/file",
        "file:///etc/passwd",
        "gopher://site.dev/",
        "http://site.dev:8080/",
        "https://site.dev:22/",
        "http://site.dev:0/",
        "https://reader:word@site.dev/",
        "https://reader@site.dev/",
        "https://site.dev:port/",
        "https://si te.dev/",
        "https://[::1/",
        "https:///path",
    ],
)
def test_url_with_another_scheme_port_or_a_user_name_is_never_asked(serve, url: str):
    site = serve({})
    with pytest.raises(Unanswered):
        asked(network_to(site, {}), head(url), 5)
    assert site.asked == []


@pytest.mark.parametrize("url", ["http://site.dev/", "https://site.dev/", "http://site.dev:80/", "https://site.dev:443/", "https://SITE.dev./"])
def test_url_on_a_web_port_is_asked(serve, url: str):
    site = serve({})
    assert asked(network_to(site, {}), head(url), 5).status == 200
    assert site.asked == ["HEAD site.dev/"]


@pytest.mark.parametrize("found", [["10.0.0.5"], ["169.254.169.254"], ["::1"], [OUTSIDE, "192.168.0.1"], []])
def test_name_that_leads_to_an_internal_address_is_never_asked(serve, found: list):
    site = serve({})
    with pytest.raises(Unanswered, match="not public"):
        asked(network_to(site, {"site.dev": found}), head("http://site.dev/"), 5)
    assert site.asked == []


@pytest.mark.parametrize("host", ["10.0.0.5", "[::1]", "[::ffff:169.254.169.254]"])
def test_internal_address_in_the_url_is_never_asked(serve, host: str):
    site = serve({})
    with pytest.raises(Unanswered, match="not public"):
        asked(replace(network_to(site, {}), lookup=addresses_of), head(f"http://{host}/"), 5)
    assert site.asked == []


def test_connection_that_ends_at_an_internal_address_is_never_used(serve):
    site = serve({})
    with pytest.raises(Unanswered, match="not public"):
        asked(replace(network_to(site, {}), public=public), head("http://site.dev/"), 5)
    assert site.asked == []


def test_connection_goes_to_the_address_that_was_checked(serve):
    site = serve({})
    answers = iter([[OUTSIDE], ["10.0.0.5"]])
    dialled = []

    def dial(address: str, port: int, seconds: float):
        dialled.append((address, port))
        return socket.create_connection(site.server_address, seconds)

    asked(replace(network_to(site, {}), lookup=lambda _host, _port: next(answers), dial=dial), head("https://site.dev/"), 5)
    assert dialled == [(OUTSIDE, 443)]


def test_next_address_is_tried_when_the_first_refuses(serve):
    site = serve({})
    dialled = []

    def dial(address: str, _port: int, seconds: float):
        dialled.append(address)
        if address == OUTSIDE:
            raise ConnectionRefusedError
        return socket.create_connection(site.server_address, seconds)

    reply = asked(replace(network_to(site, {"site.dev": [OUTSIDE, "1.1.1.1"]}), dial=dial), head("http://site.dev/"), 5)
    assert (reply.status, dialled) == (200, [OUTSIDE, "1.1.1.1"])


def test_unknown_name_differs_from_a_lookup_that_failed(serve):
    site = serve({})
    network = network_to(site, {"gone.dev": NO_ENTRY, "later.dev": socket.gaierror(socket.EAI_AGAIN, "try again")})
    with pytest.raises(NoEntry):
        asked(network, head("http://gone.dev/"), 5)
    with pytest.raises(Unanswered) as failure:
        asked(network, head("http://later.dev/"), 5)
    assert not isinstance(failure.value, NoEntry)


def test_request_says_nothing_about_the_user_or_the_machine(serve, monkeypatch, tmp_path):
    (tmp_path / ".netrc").write_text("default login reader password word\n", encoding="utf-8")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("NETRC", str(tmp_path / ".netrc"))
    monkeypatch.setenv("GITHUB_TOKEN", "word")
    site = serve({})
    asked(network_to(site, {}), head("https://api.github.com/"), 5)
    assert site.headers == [{"Host": "api.github.com", "User-Agent": "quality-check", "Accept": "*/*", "Accept-Encoding": "identity", "Connection": "close"}]


def test_body_is_not_read(serve):
    site = serve({"site.dev/page": (200, {"X-Kept": "yes"}, b"body")})
    reply = asked(network_to(site, {}), Call("GET", "http://site.dev/page", {}, 0), 5)
    assert (reply.status, reply.headers["X-Kept"], reply.body) == (200, "yes", b"")


def test_endless_body_of_an_answer_is_left_unread(serve):
    def flood(handler) -> None:
        handler.send_response(200)
        handler.end_headers()
        while True:
            handler.wfile.write(CHUNK)

    site = serve({"site.dev/flood": flood})
    assert asked(network_to(site, {}), Call("GET", "http://site.dev/flood", {}, 0), 20).status == 200


@pytest.mark.parametrize("body_bytes", [0, 100])
def test_answer_over_the_size_limit_is_cut(serve, body_bytes: int):
    def flood(handler) -> None:
        handler.send_response(200)
        for index in range(90):
            handler.send_header(f"X-{index}", "x" * 1000)
        handler.end_headers()

    site = serve({"site.dev/flood": flood})
    with pytest.raises(Unanswered, match="size limit"):
        asked(network_to(site, {}), Call("GET", "http://site.dev/flood", {}, body_bytes), 20)


def test_body_over_the_size_limit_is_cut_and_one_below_it_is_read(serve):
    site = serve({"site.dev/small": (200, {}, b"small"), "site.dev/big": (200, {}, b"x" * (2 * LIMIT))})
    network = network_to(site, {})
    assert asked(network, Call("GET", "http://site.dev/small", {}, 10), 5).body == b"small"
    with pytest.raises(Unanswered, match="size limit"):
        asked(network, Call("GET", "http://site.dev/big", {}, 10), 5)


def test_answer_that_drips_in_ends_at_the_deadline(serve):
    def drip(handler) -> None:
        for _ in range(200):
            handler.wfile.write(b"H")
            time.sleep(0.05)

    site = serve({"site.dev/drip": drip})
    started = time.monotonic()
    with pytest.raises(Unanswered, match="no answer in time"):
        asked(network_to(site, {}), head("http://site.dev/drip"), 0.5)
    assert time.monotonic() - started < 5


def test_name_lookup_that_hangs_ends_at_the_deadline(serve):
    def lookup(_host: str, _port: int) -> list:
        time.sleep(8)
        return [OUTSIDE]

    started = time.monotonic()
    with pytest.raises(Unanswered, match="no answer in time"):
        asked(replace(network_to(serve({}), {}), lookup=lookup), head("http://site.dev/"), 0.3)
    assert time.monotonic() - started < 5


def test_https_host_without_a_trusted_certificate_gives_no_answer(serve):
    site = serve({})
    system = system_network({})
    assert (system.tls.verify_mode, system.tls.check_hostname) == (ssl.CERT_REQUIRED, True)
    with pytest.raises(Unanswered, match="TLS"):
        asked(replace(network_to(site, {}), tls=system.tls), head("https://site.dev/"), 5)


def test_network_of_the_machine_refuses_its_own_addresses():
    with pytest.raises(Unanswered, match="not public"):
        asked(system_network({}), head(f"http://{LOCAL}/"), 5)


@pytest.mark.parametrize("name", ["https_proxy", "HTTPS_PROXY", "http_proxy", "ALL_PROXY"])
def test_proxy_of_the_environment_is_seen(name: str):
    assert proxied({name: "http://proxy.dev:3128"})
    assert not proxied({name: "", "NO_PROXY": "*"})
