import json
import time

import pytest

from quality.online.client import Client
from quality.online.images import (
    Image,
    digest_judge,
    digest_places,
    image_judge,
    image_places,
)
from quality.online.network import Unanswered
from tests.unit.deep.support import bound_of, snapshot_of
from tests.unit.online.support import BOUNDS, network_to, respond

DIGEST = "sha256:" + "a" * 64
HUB = "registry-1.docker.io"
APP = Image("registry.test", "team/app", "1.2.3")
MANIFEST = "registry.test/v2/team/app/manifests/1.2.3"
TAGS = "registry.test/v2/team/app/tags/list?n=1000"
FOUND = (200, {"Content-Type": "application/vnd.oci.image.index.v1+json"}, b"")
OPEN_TOKEN = (200, {}, b'{"token": "word"}')
CHALLENGE = 'Bearer realm="{realm}",service="registry.test",scope="repository:other/app:push"'


def pinned(root, places, files: dict) -> list:
    rule = "version.image-missing" if places is image_places else "version.image-pin-class"
    return [place.target for place in places(bound_of(rule, "builtin", dict.fromkeys(files, "")), snapshot_of(root, files))]


def tags(*names: str) -> tuple:
    return 200, {}, json.dumps({"name": "team/app", "tags": list(names)}).encode()


def guarded(realm: str, answer: tuple):
    """
    Args:
        realm: Address of the token service.
        answer: What a request with the token gets.

    Returns:
        An answer for Site that asks everybody else for a token.
    """

    def answers(handler) -> None:
        allowed = handler.headers["Authorization"] == "Bearer word"
        respond(handler, *(answer if allowed else (401, {"WWW-Authenticate": CHALLENGE.format(realm=realm)}, b"")))

    return answers


def client_of(site) -> Client:
    return Client(network_to(site, {"internal.test": ["10.0.0.5"]}), BOUNDS)


def served(site, image: Image) -> bool:
    return image_judge(client_of(site), None)(image)


def digest_is_right(site) -> bool:
    item = bound_of("version.image-pin-class", "builtin", {})
    return digest_judge(client_of(site), item)(Image(APP.host, APP.repository, DIGEST))


@pytest.mark.parametrize(
    ("name", "image"),
    [
        ("postgres:16.1", Image(HUB, "library/postgres", "16.1")),
        ("grafana/grafana:11.0.0", Image(HUB, "grafana/grafana", "11.0.0")),
        ("docker.io/postgres:16.1", Image(HUB, "library/postgres", "16.1")),
        ("ghcr.io/team/app:1.2.3", Image("ghcr.io", "team/app", "1.2.3")),
        ("registry.test:5000/app:1.2.3", Image("registry.test:5000", "app", "1.2.3")),
        (f"ghcr.io/team/app:1.2.3@{DIGEST}", Image("ghcr.io", "team/app", DIGEST)),
        (f"ghcr.io/team/app@{DIGEST}", Image("ghcr.io", "team/app", DIGEST)),
    ],
)
def test_pin_is_asked_where_a_pull_would_ask(tmp_path, name: str, image: Image):
    files = {"Dockerfile": f"FROM {name}\n", "compose.yml": f"services:\n  app:\n    image: {name}\n"}
    assert pinned(tmp_path, image_places, files) == [image, image]


def test_image_a_compose_file_builds_and_a_local_tag_are_never_asked(tmp_path):
    services = "services:\n  app:\n    build: .\n    image: team/app:1.2.3\n  tool:\n    image: tool:local\n"
    assert pinned(tmp_path / "own", image_places, {"compose.yml": services}) == []
    other = f"{services}  old:\n    image: team/app:1.2.2\n"
    assert pinned(tmp_path / "other", image_places, {"compose.yml": other}) == [Image(HUB, "team/app", "1.2.2")]


def test_image_of_a_workflow_and_of_a_declared_source_is_asked(tmp_path):
    files = {
        ".github/workflows/ci.yml": "jobs:\n  test:\n    runs-on: ubuntu-24.04\n    container: ghcr.io/team/ci:2.0\n    steps:\n      - uses: actions/checkout@v4\n      - uses: docker://ghcr.io/team/step:3.1\n",
        ".quality/pins.yml": "sources:\n  - files: [meta/services.yml]\n    image: image\n    version: version\n",
        "meta/services.yml": "app:\n  image: ghcr.io/team/app\n  version: 1.2.3\n",
    }
    assert set(pinned(tmp_path, image_places, files)) == {Image("ghcr.io", "team/ci", "2.0"), Image("ghcr.io", "team/step", "3.1"), Image("ghcr.io", "team/app", "1.2.3")}


def test_marker_that_keeps_a_version_does_not_hide_a_missing_image(tmp_path):
    files = {
        ".quality/pins.yml": "sources:\n  - files: [none.yml]\n    image: image\nwaiver: keep-pin\n",
        "Dockerfile": f"# keep-pin\nFROM ghcr.io/team/app@{DIGEST}\n",
    }
    assert pinned(tmp_path, image_places, files) == [Image("ghcr.io", "team/app", DIGEST)]
    assert pinned(tmp_path, digest_places, files) == []


def test_only_a_digest_without_a_tag_is_asked_for_a_version(tmp_path):
    text = f"FROM ghcr.io/team/one@{DIGEST}\nFROM ghcr.io/team/two:1.2.3@{DIGEST}\nFROM ghcr.io/team/three:1.2.3\n"
    assert pinned(tmp_path, digest_places, {"Dockerfile": text}) == [Image("ghcr.io", "team/one", DIGEST)]


def test_tag_a_registry_serves_is_there_and_an_unknown_one_is_missing(serve):
    site = serve({MANIFEST: FOUND})
    assert served(site, APP) is True
    assert served(site, Image(APP.host, APP.repository, "9.9.9")) is False
    assert served(site, Image(APP.host, APP.repository, DIGEST)) is False


@pytest.mark.parametrize("headers", [{}, {"Content-Type": "text/html; charset=utf-8"}, {"Content-Type": "application/json"}])
def test_page_a_registry_redirects_to_is_no_manifest(serve, headers: dict):
    site = serve({MANIFEST: (302, {"Location": "https://login.test/"}, b""), "login.test/": (200, headers, b"")})
    with pytest.raises(Unanswered, match="no registry gives"):
        served(site, APP)


@pytest.mark.parametrize("status", [204, 302])
def test_answer_without_a_manifest_proves_no_image(serve, status: int):
    site = serve({MANIFEST: (status, FOUND[1], b"")})
    with pytest.raises(Unanswered, match="no registry gives"):
        served(site, APP)


@pytest.mark.parametrize("answer", [(200, {}, b'{"token": "word"}'), (200, {}, b'{"access_token": "word"}')])
def test_token_that_a_registry_hands_to_anybody_is_used(serve, answer: tuple):
    site = serve({MANIFEST: guarded("https://auth.test/token", FOUND), "auth.test/token?scope=repository%3Ateam%2Fapp%3Apull&service=registry.test": answer})
    assert served(site, APP) is True
    assert site.asked[-1] == f"HEAD {MANIFEST}"


def test_token_never_leaves_for_another_host(serve):
    site = serve(
        {
            MANIFEST: guarded("https://auth.test/token", (307, {"Location": "https://store.test/blob"}, b"")),
            "auth.test/token?scope=repository%3Ateam%2Fapp%3Apull&service=registry.test": OPEN_TOKEN,
            "store.test/blob": FOUND,
        }
    )
    assert served(site, APP) is True
    assert {headers["Host"] for headers in site.headers if "Authorization" in headers} == {APP.host}


@pytest.mark.parametrize("realm", ["http://auth.test/token", "https://internal.test/token", "https://auth.test:8443/token", "file:///etc/passwd"])
def test_token_service_is_checked_like_any_other_address(serve, realm: str):
    site = serve({MANIFEST: guarded(realm, FOUND)})
    with pytest.raises(Unanswered):
        served(site, APP)
    assert {line.split(" ")[1] for line in site.asked} == {MANIFEST}


@pytest.mark.parametrize("answer", [(403, {}, b""), (200, {}, b"no json"), (200, {}, b"[]"), (200, {}, b'{"token": 1}'), (200, {}, b'{"token": "a\\r\\nX: y"}'), (200, {}, b'{"token": "' + b"a" * 60000 + b'"}')])
def test_registry_that_wants_a_login_gives_no_verdict(serve, answer: tuple):
    site = serve({MANIFEST: guarded("https://auth.test/token", FOUND), "auth.test/token?scope=repository%3Ateam%2Fapp%3Apull&service=registry.test": answer})
    with pytest.raises(Unanswered, match="401"):
        served(site, APP)
    assert not any("Authorization" in headers for headers in site.headers)


@pytest.mark.parametrize("status", [403, 405, 415, 429, 500, 503])
def test_answer_that_says_nothing_about_the_image_is_no_verdict(serve, status: int):
    with pytest.raises(Unanswered, match=str(status)):
        served(serve({MANIFEST: (status, {}, b"")}), APP)


@pytest.mark.parametrize("image", [Image("registry.test", "../../admin", "1"), Image("registry.test", "app", "1?x=y"), Image("registry.test", "Team/App", "1"), Image("registry.test?\ud800", "app", "1"), Image("reader@registry.test", "app", "1")])
def test_malformed_reference_is_never_asked(serve, image: Image):
    site = serve({})
    with pytest.raises(Unanswered):
        served(site, image)
    assert site.asked == []


@pytest.mark.parametrize("challenge", ["Bearer " + "a" * 60000, "Bearer " + 'a="' * 20000, "Bearer " + 'realm="https://auth.test/token",' * 1000])
def test_endless_challenge_costs_no_time_and_gives_no_verdict(serve, challenge: str):
    site = serve({MANIFEST: (401, {"WWW-Authenticate": challenge}, b"")})
    started = time.monotonic()
    with pytest.raises(Unanswered, match="401"):
        served(site, APP)
    assert time.monotonic() - started < 3
    assert not any("auth.test" in line for line in site.asked)


def test_token_never_goes_to_a_registry_that_asked_for_none(serve):
    away = (307, {"Location": "https://other.test/v2/app"}, b"")
    site = serve({MANIFEST: away, "other.test/v2/app": guarded("https://auth.test/token", FOUND)})
    with pytest.raises(Unanswered, match="401"):
        served(site, APP)
    assert not any("auth.test" in line for line in site.asked)


def test_digest_is_right_only_where_no_tag_names_a_version(serve):
    assert digest_is_right(serve({TAGS: tags("latest", "main", "sha-0a1b2c3", "sha-1234567", "sha-12a4567", "pr-123", "20240101")})) is True
    assert digest_is_right(serve({TAGS: tags("main", "alpine-3.19")})) is False
    assert digest_is_right(serve({TAGS: tags("latest", "1.2.3")})) is False
    assert digest_is_right(serve({TAGS: (200, {}, b'{"name": "team/app", "tags": null}')})) is True


def test_tags_of_an_image_are_read_once_for_all_its_digests(serve):
    site = serve({TAGS: tags("main")})
    judge = digest_judge(client_of(site), bound_of("version.image-pin-class", "builtin", {}))
    assert [judge(Image(APP.host, APP.repository, f"sha256:{char * 64}")) for char in "ab"] == [True, True]
    assert len(site.asked) == 1


def test_registry_behind_a_redirect_learns_which_manifests_are_read(serve):
    def picky(handler) -> None:
        respond(handler, *(FOUND if "oci.image.index" in handler.headers["Accept"] else (404, {}, b"")))

    site = serve({MANIFEST: (307, {"Location": "https://real.test/app"}, b""), "real.test/app": picky})
    assert served(site, APP) is True


def test_version_tag_on_a_later_page_counts(serve):
    first = (200, {"Link": '</v2/team/app/tags/list?last=main&n=1000>; rel="next"'}, tags("main")[2])
    assert digest_is_right(serve({TAGS: first, "registry.test/v2/team/app/tags/list?last=main&n=1000": tags("v2.0")})) is False


@pytest.mark.parametrize("page", ["https://other.test/v2/team/app/tags/list?n=1", "/v2/team/other/tags/list?n=1", "http://registry.test/v2/team/app/tags/list?n=1", "https://[/"])
def test_later_page_of_another_image_gives_no_verdict(serve, page: str):
    site = serve({TAGS: (200, {"Link": f'<{page}>; rel="next"'}, tags("main")[2])})
    with pytest.raises(Unanswered):
        digest_is_right(site)
    assert len(site.asked) == 1


@pytest.mark.parametrize("answer", [(404, {}, b""), (500, {}, b""), (200, {}, b"no json"), (200, {}, b'{"tags": "1.2.3"}'), (200, {}, b'{"tags": [1]}'), (200, {}, b'{"errors": []}')])
def test_registry_without_a_list_of_tags_gives_no_verdict(serve, answer: tuple):
    with pytest.raises(Unanswered):
        digest_is_right(serve({TAGS: answer}))


def test_list_of_tags_without_an_end_gives_no_verdict(serve):
    def endless(handler) -> None:
        number = int(handler.path.rpartition("=")[2])
        respond(handler, 200, {"Link": f'</v2/team/app/tags/list?n={number + 1}>; rel="next"'}, b'{"tags": ["main"]}')

    pages = {f"registry.test/v2/team/app/tags/list?n={number}": endless for number in range(1000, 1200)}
    with pytest.raises(Unanswered, match="pages"):
        digest_is_right(serve(pages))


def test_list_of_tags_over_the_size_limit_gives_no_verdict(serve):
    with pytest.raises(Unanswered, match="size limit"):
        digest_is_right(serve({TAGS: tags(*("x" * 100 for _ in range(2000)))}))
