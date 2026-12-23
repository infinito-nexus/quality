import threading
import time
from dataclasses import replace

import pytest

from quality.online.client import ALIVE, Client, Cut, served, sweep
from quality.online.network import Call, NoEntry, Unanswered
from tests.unit.online.support import (
    BOUNDS,
    NO_ENTRY,
    client_to,
    head,
    network_to,
    refusing_head,
    respond,
)

FOUND = (200, {}, b"")


def moved(place: str) -> tuple:
    return 302, {"Location": place}, b""


def chain(length: int) -> dict:
    """
    Args:
        length: Number of redirects.

    Returns:
        Answers of site.test that lead from /0 to a page after them.
    """
    return {**{f"site.test/{index}": moved(f"/{index + 1}") for index in range(length)}, f"site.test/{length}": FOUND}


def judge_of(client: Client):
    return lambda url: served(lambda method: client.follow(Call(method, url, {}, 0)), ALIVE)


def test_five_redirects_are_followed_and_a_sixth_is_not(serve):
    assert client_to(serve(chain(5))).follow(head("https://site.test/0")).status == 200
    site = serve(chain(6))
    with pytest.raises(Unanswered, match="redirects"):
        client_to(site).follow(head("https://site.test/0"))
    assert "HEAD site.test/6" not in site.asked


@pytest.mark.parametrize(
    "place",
    [
        "http://inside.test/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "//10.0.0.5/",
        "https://site.test:8443/",
        "file:///etc/passwd",
        "https://reader:word@other.test/",
        "http://[broken/",
    ],
)
def test_every_redirect_is_checked_like_the_first_request(serve, place: str):
    site = serve({"site.test/away": moved(place)})
    addresses = {"inside.test": ["10.0.0.5"], "169.254.169.254": ["169.254.169.254"], "::1": ["::1"], "10.0.0.5": ["10.0.0.5"]}
    with pytest.raises(Unanswered):
        Client(network_to(site, addresses), BOUNDS).follow(head("https://site.test/away"))
    assert site.asked == ["HEAD site.test/away"]


def test_header_of_a_call_stays_with_its_host(serve):
    site = serve({"one.test/a": moved("https://one.test/b"), "one.test/b": moved("https://two.test/c"), "two.test/c": moved("https://one.test/d"), "one.test/d": FOUND})
    client_to(site).follow(Call("GET", "https://one.test/a", {"Authorization": "Bearer word"}, 0))
    assert ["Authorization" in headers for headers in site.headers] == [True, True, False, False]


@pytest.mark.parametrize("host", ["one.test", "one.test:443"])
def test_header_of_a_call_never_goes_over_plain_http(serve, host: str):
    site = serve({"one.test/a": moved(f"http://{host}/b"), f"{host}/b": FOUND})
    client_to(site).follow(Call("GET", "https://one.test/a", {"Authorization": "Bearer word"}, 0))
    assert ["Authorization" in headers for headers in site.headers] == [True, False]


def test_cookie_of_an_answer_is_never_sent_back(serve):
    site = serve({"site.test/a": (302, {"Location": "/b", "Set-Cookie": "session=1"}, b""), "site.test/b": FOUND})
    client_to(site).follow(head("https://site.test/a"))
    assert not any("Cookie" in headers for headers in site.headers)


def test_host_gets_one_request_at_a_time_also_through_redirects(serve):
    pair = threading.Barrier(2)
    overlaps = []

    def together(handler) -> None:
        try:
            pair.wait(0.2)
            overlaps.append(handler.path)
        except threading.BrokenBarrierError:
            pair.reset()
        respond(handler, *FOUND)

    site = serve({"site.test/a": together, "one.test/a": moved("https://site.test/a"), "two.test/a": moved("https://site.test/a")})
    client = client_to(site)
    answers = sweep(client, {host: [f"https://{host}/a"] for host in ("site.test", "one.test", "two.test")}, judge_of(client))
    assert set(answers.values()) == {True}
    assert overlaps == []


def test_hosts_are_asked_side_by_side(serve):
    pair = threading.Barrier(2)

    def together(handler) -> None:
        pair.wait(10)
        respond(handler, *FOUND)

    site = serve({"one.test/a": together, "two.test/a": together})
    client = client_to(site)
    assert sweep(client, {host: [f"https://{host}/a"] for host in ("one.test", "two.test")}, judge_of(client)) == {"https://one.test/a": True, "https://two.test/a": True}


@pytest.mark.parametrize("status", [404, 410])
def test_answer_that_the_page_is_gone_counts_after_a_get(serve, status: int):
    site = serve({"site.test/a": (status, {}, b"")})
    assert judge_of(client_to(site))("https://site.test/a") is False
    assert site.asked == ["HEAD site.test/a", "GET site.test/a"]


@pytest.mark.parametrize("status", [403, 404, 405, 500, 501])
def test_get_decides_where_a_host_refuses_head(serve, status: int):
    client = client_to(serve({"site.test/there": refusing_head(status, FOUND), "site.test/gone": refusing_head(status, (404, {}, b""))}))
    assert judge_of(client)("https://site.test/there") is True
    assert judge_of(client)("https://site.test/gone") is False


def test_head_that_answers_is_the_only_request(serve):
    site = serve({"site.test/a": FOUND})
    assert judge_of(client_to(site))("https://site.test/a") is True
    assert site.asked == ["HEAD site.test/a"]


@pytest.mark.parametrize("status", [401, 403, 429, 500, 502, 503])
def test_answer_that_says_nothing_about_the_page_is_no_verdict(serve, status: int):
    with pytest.raises(Unanswered, match=str(status)):
        judge_of(client_to(serve({"site.test/a": (status, {}, b"")})))("https://site.test/a")


def test_busy_host_is_not_asked_a_second_time_for_the_page(serve):
    site = serve({"site.test/a": (429, {}, b"")})
    with pytest.raises(Unanswered):
        judge_of(client_to(site))("https://site.test/a")
    assert site.asked == ["HEAD site.test/a"]


def test_number_of_requests_is_bounded(serve):
    site = serve({f"site.test/{index}": FOUND for index in range(9)})
    client = Client(network_to(site, {}), replace(BOUNDS, requests=4))
    urls = [f"https://site.test/{index}" for index in range(9)]
    answers = sweep(client, {"site.test": urls}, judge_of(client))
    assert len(site.asked) == 4
    assert [isinstance(answers[url], Cut) for url in urls] == [False] * 4 + [True] * 5


def test_time_of_the_run_is_bounded(serve):
    def slow(handler) -> None:
        time.sleep(0.1)
        respond(handler, *FOUND)

    urls = [f"https://site.test/{index}" for index in range(100)]
    site = serve({f"site.test/{index}": slow for index in range(100)})
    client = Client(network_to(site, {}), replace(BOUNDS, seconds=0.5))
    started = time.monotonic()
    answers = sweep(client, {"site.test": urls}, judge_of(client))
    assert time.monotonic() - started < 5
    assert isinstance(answers[urls[-1]], Cut)
    assert answers[urls[0]] is True


def test_request_under_way_ends_with_the_run(serve):
    site = serve({"site.test/a": lambda _handler: time.sleep(4)})
    started = time.monotonic()
    with pytest.raises(Cut):
        Client(network_to(site, {}), replace(BOUNDS, seconds=0.3)).send(head("https://site.test/a"))
    assert time.monotonic() - started < 3


def test_time_of_a_request_is_bounded(serve):
    site = serve({"site.test/a": lambda _handler: time.sleep(2)})
    with pytest.raises(Unanswered, match="in time") as failure:
        Client(network_to(site, {}), replace(BOUNDS, timeout=0.3)).send(head("https://site.test/a"))
    assert not isinstance(failure.value, Cut)


def test_host_that_keeps_failing_is_left_alone(serve):
    site = serve({f"site.test/{index}": (503, {}, b"") for index in range(9)})
    client = Client(network_to(site, {}), replace(BOUNDS, patience=2))
    answers = sweep(client, {"site.test": [f"https://site.test/{index}" for index in range(9)]}, judge_of(client))
    assert len(site.asked) == 2
    assert all(isinstance(answer, Unanswered) for answer in answers.values())


def test_answer_in_between_makes_a_host_start_anew(serve):
    site = serve({"site.test/0": (503, {}, b""), "site.test/1": FOUND, "site.test/2": (503, {}, b""), "site.test/3": FOUND})
    client = Client(network_to(site, {}), replace(BOUNDS, patience=2))
    answers = sweep(client, {"site.test": [f"https://site.test/{index}" for index in range(4)]}, judge_of(client))
    assert answers["https://site.test/3"] is True


def test_one_canary_that_answers_proves_a_network(serve):
    client = Client(network_to(serve({}), {"one.test": NO_ENTRY}), BOUNDS)
    assert client.connects(["https://one.test/", "https://two.test/"])
    assert not client.connects(["https://one.test/"])


def test_unknown_name_never_counts_as_a_failing_host(serve):
    client = Client(network_to(serve({}), {"gone.test": NO_ENTRY}), replace(BOUNDS, patience=1))
    for _ in range(3):
        with pytest.raises(NoEntry):
            client.send(head("https://gone.test/"))
