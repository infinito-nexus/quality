import pytest

from quality.online.client import Client
from quality.online.links import link_judge, link_places
from quality.online.network import Unanswered
from tests.unit.deep.support import bound_of, snapshot_of
from tests.unit.online.support import BOUNDS, NO_ENTRY, network_to

HOST = "site.dev"
GONE = "gone.dev"


def places(root, files: dict) -> list:
    return link_places(bound_of("clean.unreachable-url", "builtin", dict.fromkeys(files, "")), snapshot_of(root, files))


def judge_of(network):
    return link_judge(Client(network, BOUNDS), bound_of("clean.unreachable-url", "builtin", {}))


def links(root, text: str) -> list:
    return [place.target for place in places(root, {"a.md": text})]


@pytest.mark.parametrize(
    ("text", "url"),
    [
        (f"See https://{HOST}/a.", f"https://{HOST}/a"),
        (f"Did you read https://{HOST}/a?", f"https://{HOST}/a"),
        (f"[a](https://{HOST}/a_(b)) and", f"https://{HOST}/a_(b)"),
        (f"<https://{HOST}/a?b=c&d=e#part>", f"https://{HOST}/a?b=c&d=e"),
        (f'url = "http://{HOST}/a"', f"http://{HOST}/a"),
        (f"print('https://{HOST}/a\\n')", f"https://{HOST}/a"),
        (f"**https://{HOST}/a**", f"https://{HOST}/a"),
        (f"**See https://{HOST}/a**", f"https://{HOST}/a"),
        (f"* **See https://{HOST}/a**", f"https://{HOST}/a"),
        (f"<td>https://{HOST}/<br>b</td>", f"https://{HOST}/"),
        (f"<a>https://{HOST}/a</a>", f"https://{HOST}/a"),
        (f"<td>https://{HOST}/<strong>b</strong></td>", f"https://{HOST}/"),
        (f'https://{HOST}/<a href="b">b</a>', f"https://{HOST}/"),
        (f"| https://{HOST}/a| b |", f"https://{HOST}/a"),
        (f"https://{HOST}", f"https://{HOST}"),
        (f"https://web.archive.org/web/2020/https://{HOST}/a", f"https://web.archive.org/web/2020/https://{HOST}/a"),
        (f"https://{HOST}/a%20b", f"https://{HOST}/a%20b"),
        (f"See https://{HOST}/a!", f"https://{HOST}/a"),
        (f"_https://{HOST}/a_ and ~~https://{HOST}/a~~", f"https://{HOST}/a"),
        (f"\N{DOUBLE LOW-9 QUOTATION MARK}https://{HOST}/a.\N{LEFT DOUBLE QUOTATION MARK}, b", f"https://{HOST}/a"),
        (f"https://{HOST}/a\N{IDEOGRAPHIC FULL STOP}\N{HIRAGANA LETTER A}", f"https://{HOST}/a"),
        (f"https://{HOST}/L\N{RIGHT SINGLE QUOTATION MARK}a", f"https://{HOST}/L\N{RIGHT SINGLE QUOTATION MARK}a"),
        (f"&quot;https://{HOST}/a&quot; b", f"https://{HOST}/a"),
        (f"https://{HOST}/?a=1&amp;b=2", f"https://{HOST}/?a=1&b=2"),
        (f"https://{HOST}/?a=1&copy=2", f"https://{HOST}/?a=1&copy=2"),
    ],
)
def test_literal_url_is_read_without_what_surrounds_it(tmp_path, text: str, url: str):
    assert set(links(tmp_path, text)) == {url}


@pytest.mark.parametrize(
    "text",
    [
        "https://{{ domain }}/a",
        f"https://{HOST}/${{version}}/a",
        f"https://{HOST}/$1",
        f"https://{HOST}/%s",
        f"https://{HOST}/*",
        f"https://{HOST}/a*",
        f"https://{HOST}/(?:a|b",
        "https://example.com/a",
        "https://docs.example.org/a",
        "https://example.dev/a",
        "http://localhost/a",
        "http://service/a",
        "http://printer.local/a",
        "http://10.0.0.1/a",
        "http://169.254.169.254/latest",
        "http://[::1]/a",
        "https://<host>/a",
        f"https://{HOST}/\N{HORIZONTAL ELLIPSIS}",
        "https://1.2.3/a",
        "https://.../b",
        "https:///b",
        f"* https://{HOST}/a*",
        f" * all of https://{HOST}/a/*",
        f"https://{HOST}/v/<version>/a",
        f"https://{HOST}/v/<a>",
        f"https://{HOST}/v/<breed>",
        f"https://{HOST}/v/[id]/a",
        "https://:443/b",
        "https://reader@/b",
        "https://&quot;",
        f"ftp://{HOST}/a",
    ],
)
def test_placeholder_or_a_host_that_is_not_public_is_no_link(tmp_path, text: str):
    assert links(tmp_path, text) == []


def test_host_outside_ascii_is_asked_under_its_dns_name(tmp_path, serve):
    site = serve({"xn--mller-kva.dev/a": (200, {}, b"")})
    (place,) = places(tmp_path, {"a.md": "https://m\N{LATIN SMALL LETTER U WITH DIAERESIS}ller.dev/a\n"})
    assert place.host == "xn--mller-kva.dev"
    assert judge_of(network_to(site, {}))(place.target) is True


@pytest.mark.parametrize("url", ["https://a..dev/b", f"https://{HOST}/{'a' * 3000}", "https://stra\N{LATIN SMALL LETTER SHARP S}e.dev/a"])
def test_link_nobody_can_ask_for_is_named_and_never_asked(tmp_path, serve, url: str):
    site = serve({})
    (place,) = places(tmp_path, {"a.md": f"{url}\n"})
    with pytest.raises(Unanswered):
        judge_of(network_to(site, {}))(place.target)
    assert site.asked == []
    assert len(place.target) < 2100


def test_each_line_of_a_url_is_a_place(tmp_path):
    found = places(tmp_path, {"a.md": f"https://{HOST}/a https://{HOST}/a\n\nhttps://{HOST}/a\n", "b.py": f"'https://{HOST}/a'\n"})
    assert [(place.path, place.line, place.host) for place in found] == [("a.md", 1, HOST), ("a.md", 3, HOST), ("b.py", 1, HOST)]


def test_host_without_a_dns_entry_makes_a_link_dead(serve):
    judge = judge_of(network_to(serve({f"{HOST}/a": (200, {}, b"")}), {GONE: NO_ENTRY}))
    assert judge(f"https://{GONE}/a") is False
    assert judge(f"https://{HOST}/a") is True


def test_redirect_to_a_host_without_a_dns_entry_makes_a_link_dead(serve):
    site = serve({f"{HOST}/a": (301, {"Location": f"https://{GONE}/a"}, b"")})
    assert judge_of(network_to(site, {GONE: NO_ENTRY}))(f"https://{HOST}/a") is False


def test_host_nobody_answers_for_is_no_dead_link(serve):
    network = network_to(serve({}), {HOST: ["10.0.0.5"]})
    with pytest.raises(Unanswered):
        judge_of(network)(f"https://{HOST}/a")
