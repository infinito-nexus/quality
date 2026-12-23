import socket
import ssl
import time
from dataclasses import replace

import pytest

from quality.online.address import near, public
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
        "ftp://site.test/file",
        "file:///etc/passwd",
        "gopher://site.test/",
        "http://site.test:8080/",
        "https://site.test:22/",
        "http://site.test:0/",
        "https://reader:word@site.test/",
        "https://reader@site.test/",
        "https://site.test:port/",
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


@pytest.mark.parametrize("url", ["http://site.test/", "https://site.test/", "http://site.test:80/", "https://site.test:443/", "https://SITE.test./"])
def test_url_on_a_web_port_is_asked(serve, url: str):
    site = serve({})
    assert asked(network_to(site, {}), head(url), 5).status == 200
    assert site.asked == ["HEAD site.test/"]


@pytest.mark.parametrize("found", [["10.0.0.5"], ["169.254.169.254"], ["::1"], [OUTSIDE, "192.168.0.1"], []])
def test_name_that_leads_to_an_internal_address_is_never_asked(serve, found: list):
    site = serve({})
    with pytest.raises(Unanswered, match="not public"):
        asked(network_to(site, {"site.test": found}), head("http://site.test/"), 5)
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
        asked(replace(network_to(site, {}), public=public), head("http://site.test/"), 5)
    assert site.asked == []


def test_connection_that_ends_at_this_machine_is_never_used(serve):
    site = serve({})
    with pytest.raises(Unanswered, match="not public"):
        asked(replace(network_to(site, {}), near=near), head("http://site.test/"), 5)
    assert site.asked == []


def test_connection_goes_to_the_address_that_was_checked(serve):
    site = serve({})
    answers = iter([[OUTSIDE], ["10.0.0.5"]])
    dialled = []

    def dial(address: str, port: int, seconds: float):
        dialled.append((address, port))
        return socket.create_connection(site.server_address, seconds)

    asked(replace(network_to(site, {}), lookup=lambda _host, _port: next(answers), dial=dial), head("https://site.test/"), 5)
    assert dialled == [(OUTSIDE, 443)]


def test_next_address_is_tried_when_the_first_refuses(serve):
    site = serve({})
    dialled = []

    def dial(address: str, _port: int, seconds: float):
        dialled.append(address)
        if address == OUTSIDE:
            raise ConnectionRefusedError
        return socket.create_connection(site.server_address, seconds)

    reply = asked(replace(network_to(site, {"site.test": [OUTSIDE, "1.1.1.1"]}), dial=dial), head("http://site.test/"), 5)
    assert (reply.status, dialled) == (200, [OUTSIDE, "1.1.1.1"])


def test_name_with_many_addresses_gets_a_few_attempts(serve):
    dialled = []

    def dial(address: str, _port: int, _seconds: float):
        dialled.append(address)
        raise ConnectionRefusedError

    many = [f"93.184.{index // 250}.{index % 250 + 1}" for index in range(1000)]
    with pytest.raises(Unanswered):
        asked(replace(network_to(serve({}), {"site.test": many}), dial=dial), head("http://site.test/"), 5)
    assert 1 < len(dialled) < 10


def test_unknown_name_differs_from_a_lookup_that_failed(serve):
    site = serve({})
    network = network_to(site, {"gone.test": NO_ENTRY, "later.test": socket.gaierror(socket.EAI_AGAIN, "try again")})
    with pytest.raises(NoEntry):
        asked(network, head("http://gone.test/"), 5)
    with pytest.raises(Unanswered) as failure:
        asked(network, head("http://later.test/"), 5)
    assert not isinstance(failure.value, NoEntry)


def test_search_domain_of_the_machine_is_never_appended(monkeypatch):
    def resolver(host: str, port: int, **_kinds) -> list:
        if host.endswith("."):
            raise NO_ENTRY
        return [(socket.AF_INET, socket.SOCK_STREAM, 0, "", (OUTSIDE, port))]

    monkeypatch.setattr(socket, "getaddrinfo", resolver)
    with pytest.raises(socket.gaierror):
        addresses_of("wiki.internal", 443)


def test_request_says_nothing_about_the_user_or_the_machine(serve, monkeypatch, tmp_path):
    (tmp_path / ".netrc").write_text("default login reader password word\n", encoding="utf-8")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("NETRC", str(tmp_path / ".netrc"))
    monkeypatch.setenv("GITHUB_TOKEN", "word")
    site = serve({})
    asked(network_to(site, {}), head("https://api.github.com/"), 5)
    assert site.headers == [{"Host": "api.github.com", "User-Agent": "quality-check", "Accept": "*/*", "Accept-Encoding": "identity", "Connection": "close"}]


def test_body_is_not_read(serve):
    site = serve({"site.test/page": (200, {"X-Kept": "yes"}, b"body")})
    reply = asked(network_to(site, {}), Call("GET", "http://site.test/page", {}, 0), 5)
    assert (reply.status, reply.headers["X-Kept"], reply.body) == (200, "yes", b"")


def test_endless_body_of_an_answer_is_left_unread(serve):
    def flood(handler) -> None:
        handler.send_response(200)
        handler.end_headers()
        while True:
            handler.wfile.write(CHUNK)

    site = serve({"site.test/flood": flood})
    assert asked(network_to(site, {}), Call("GET", "http://site.test/flood", {}, 0), 20).status == 200


@pytest.mark.parametrize("body_bytes", [0, 10 * LIMIT])
def test_headers_over_the_size_limit_are_cut(serve, body_bytes: int):
    def flood(handler) -> None:
        handler.send_response(200)
        for index in range(90):
            handler.send_header(f"X-{index}", "x" * 1000)
        handler.end_headers()

    site = serve({"site.test/flood": flood})
    with pytest.raises(Unanswered, match="size limit"):
        asked(network_to(site, {}), Call("GET", "http://site.test/flood", {}, body_bytes), 20)


def test_body_over_the_size_limit_is_cut_and_one_below_it_is_read(serve):
    site = serve({"site.test/small": (200, {}, b"small"), "site.test/big": (200, {}, b"x" * (2 * LIMIT))})
    network = network_to(site, {})
    assert asked(network, Call("GET", "http://site.test/small", {}, 10), 5).body == b"small"
    assert len(asked(network, Call("GET", "http://site.test/big", {}, 2 * LIMIT), 5).body) == 2 * LIMIT
    with pytest.raises(Unanswered, match="size limit"):
        asked(network, Call("GET", "http://site.test/big", {}, 10), 5)


def test_length_no_machine_can_hold_costs_no_more_than_the_limit(serve):
    def boast(handler) -> None:
        handler.send_response(200)
        handler.send_header("Content-Length", str(10**30))
        handler.end_headers()
        handler.wfile.write(b"small")

    site = serve({"site.test/boast": boast})
    assert asked(network_to(site, {}), Call("GET", "http://site.test/boast", {}, 10), 5).body == b"small"


def test_answer_that_drips_in_ends_at_the_deadline(serve):
    def drip(handler) -> None:
        for _ in range(200):
            handler.wfile.write(b"H")
            time.sleep(0.05)

    site = serve({"site.test/drip": drip})
    started = time.monotonic()
    with pytest.raises(Unanswered, match="no answer in time"):
        asked(network_to(site, {}), head("http://site.test/drip"), 0.5)
    assert time.monotonic() - started < 5


def test_name_lookup_that_hangs_ends_at_the_deadline(serve):
    def lookup(_host: str, _port: int) -> list:
        time.sleep(8)
        return [OUTSIDE]

    started = time.monotonic()
    with pytest.raises(Unanswered, match="no answer in time"):
        asked(replace(network_to(serve({}), {}), lookup=lookup), head("http://site.test/"), 0.3)
    assert time.monotonic() - started < 5


def test_https_host_without_a_trusted_certificate_gives_no_answer(serve):
    site = serve({})
    system = system_network({})
    assert (system.tls.verify_mode, system.tls.check_hostname) == (ssl.CERT_REQUIRED, True)
    with pytest.raises(Unanswered, match="TLS"):
        asked(replace(network_to(site, {}), tls=system.tls), head("https://site.test/"), 5)


def test_network_of_the_machine_refuses_its_own_addresses():
    with pytest.raises(Unanswered, match="not public"):
        asked(system_network({}), head(f"http://{LOCAL}/"), 5)


@pytest.mark.parametrize("name", ["https_proxy", "HTTPS_PROXY", "http_proxy", "ALL_PROXY"])
def test_proxy_of_the_environment_is_seen(name: str):
    assert proxied({name: "http://proxy.test:3128"})
    assert not proxied({name: "", "NO_PROXY": "*"})


def test_lookup_that_gets_no_thread_is_no_verdict(serve, monkeypatch):
    def refused(_thread) -> None:
        raise RuntimeError

    network = network_to(serve({}), {})
    monkeypatch.setattr("threading.Thread.start", refused)
    with pytest.raises(Unanswered, match="no thread"):
        asked(network, Call("GET", "http://site.test/a", {}, 0), 5)
