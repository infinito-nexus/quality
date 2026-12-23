import json
import re
from dataclasses import dataclass
from urllib.parse import urlencode, urljoin, urlsplit

from quality.declared.pins import COMPOSE, DOCKER_SCHEME, USES, discover
from quality.online.client import GET, OK, Client, origin_of, served
from quality.online.links import Place
from quality.online.network import Call, Reply, Unanswered
from quality.ruledata import require
from quality.version.pinrules import IMAGE_ORIGINS, built_images

HUB = "registry-1.docker.io"
HUB_NAMES = frozenset({"docker.io", "index.docker.io", HUB})
OFFICIAL = "library/"
REGISTRY = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?(?::[0-9]{1,5})?")
REPOSITORY = re.compile(r"[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*(?:/[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*)*")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}|sha512:[0-9a-f]{128}")
REFERENCE = re.compile(rf"[A-Za-z0-9_][A-Za-z0-9._-]{{0,127}}|{DIGEST.pattern}")
MANIFESTS = ", ".join(
    f"application/vnd.{name}+json"
    for name in ("oci.image.index.v1", "oci.image.manifest.v1", "docker.distribution.manifest.list.v2", "docker.distribution.manifest.v2")
)
PARAMETER = re.compile(r'(?<!\w)(\w+)="([^"]*)"')
BEARER = "bearer "
TOKEN_KEYS = ("token", "access_token")
LONGEST_CHALLENGE = 4096
LONGEST_TOKEN = 16384
NEXT_PAGE = re.compile(r'<([^<>]+)>\s*;\s*rel="?next"?', re.IGNORECASE)
UNAUTHORIZED = 401
UNREADABLE = "an answer no registry gives"
MANIFEST_TYPES = ("application/vnd.oci.", "application/vnd.docker.", "application/json")


@dataclass(frozen=True)
class Image:
    """
    Args:
        host: Host of the registry's API.
        repository: Name below it.
        reference: The digest a pull asks for, or the tag without one.
    """

    host: str
    repository: str
    reference: str

    def well_formed(self) -> bool:
        shapes = ((REGISTRY, self.host), (REPOSITORY, self.repository), (REFERENCE, self.reference))
        return all(pattern.fullmatch(text) for pattern, text in shapes)


def image_of(pin) -> Image | None:
    """
    Args:
        pin: One Pin.

    Returns:
        What a pull asks which registry for, the digest where the pin holds
        one, also in place of the version; None for a pin that names no
        image or neither a tag nor a digest.
    """
    reference = pin.digest or pin.version
    if pin.name is None or reference is None:
        return None
    first, slash, rest = pin.name.partition("/")
    named = bool(slash) and (any(char in first for char in ".:") or first == "localhost")
    host, repository = (first, rest) if named else (HUB, pin.name)
    if host in HUB_NAMES:
        return Image(HUB, repository if "/" in repository else f"{OFFICIAL}{repository}", reference)
    return Image(host, repository, reference)


def names_image(pin, snapshot) -> bool:
    """
    Args:
        pin: One Pin.
        snapshot: Snapshot holding its file.

    Returns:
        True for a pin of an image, a step that `uses:` one included.
    """
    if pin.origin == USES:
        return DOCKER_SCHEME in snapshot.lines(pin.path)[pin.line - 1]
    return pin.origin in IMAGE_ORIGINS


def pinned_images(item, snapshot) -> list:
    """
    Args:
        item: Bound rule whose files are the files of the run and whose
            `local_tags` setting lists the tags no registry serves.
        snapshot: Snapshot holding the files of the run.

    Returns:
        (pin, Image) per image pin that names a tag or a digest, a waived
        one included, without the images a compose file builds itself.
    """
    local_tags = require(item.binding.settings, "local_tags", f"enforcer of {item.binding.rule.id}")
    built = {}
    found = []
    for pin in discover(snapshot, item.files):
        image = image_of(pin) if names_image(pin, snapshot) and pin.version not in local_tags else None
        if pin.origin == COMPOSE and pin.path not in built:
            built[pin.path] = built_images(snapshot.data(pin.path))
        if image is not None and not (pin.origin == COMPOSE and pin.name in built[pin.path]):
            found.append((pin, image))
    return found


def place_of(pin, image: Image) -> Place:
    return Place(pin.path, pin.line, image.host if image.well_formed() else "", image)


def image_places(item, snapshot) -> list:
    """
    Returns:
        One Place per image pin. The marker of .quality/pins.yml keeps a
        version as it is, which says nothing about an image that is gone.
    """
    return [place_of(pin, image) for pin, image in pinned_images(item, snapshot)]


def digest_places(item, snapshot) -> list:
    """
    Returns:
        One Place per unwaived image pinned by a digest without a tag
        beside it.
    """
    return [
        place_of(pin, image)
        for pin, image in pinned_images(item, snapshot)
        if not pin.waived and DIGEST.fullmatch(image.reference) and pin.version in (None, image.reference)
    ]


class Registry:
    """
    Args:
        client: The client of the run.
    """

    def __init__(self, client: Client):
        self.client = client
        self.tokens = {}

    def ask(self, method: str, image: Image, path: str, body_bytes: int) -> Reply:
        """
        Args:
            method: HEAD or GET.
            image: An image of the registry.
            path: Path below the image's repository, with its query.
            body_bytes: The most bytes of the body to read.

        Returns:
            The registry's answer. Where it asks for a token, the one its
            token service hands to anybody is sent, never one of the user,
            and never for the challenge of a host it redirects to.

        Raises:
            Unanswered: The image reference is malformed, or see
                Client.follow().
        """
        if not image.well_formed():
            raise Unanswered("a malformed image reference")
        url = f"https://{image.host}/v2/{image.repository}/{path}"
        key = (image.host, image.repository)
        reply = self.client.follow(Call(method, url, self.headers(key), body_bytes))
        if reply.status == UNAUTHORIZED and key not in self.tokens and origin_of(reply.url) == origin_of(url):
            token = self.token(reply.headers.get("WWW-Authenticate"), image.repository)
            if token is not None:
                self.tokens[key] = token
                return self.client.follow(Call(method, url, self.headers(key), body_bytes))
        return reply

    def headers(self, key: tuple) -> dict:
        accepted = {"Accept": f"{MANIFESTS}, application/json"}
        return {**accepted, "Authorization": f"Bearer {self.tokens[key]}"} if key in self.tokens else accepted

    def token(self, challenge: str | None, repository: str) -> str | None:
        """
        Args:
            challenge: See token_address().
            repository: See token_address().

        Returns:
            The token its token service gives without credentials for pulling
            that image, or None.
        """
        url = token_address(challenge, repository)
        if url is None:
            return None
        reply = self.client.follow(Call(GET, url, {}, self.client.bounds.body_bytes))
        return token_in(document_of(reply.body)) if reply.status == OK else None

    def tag_pages(self, image: Image, most: int):
        """
        Args:
            image: An image of the registry.
            most: The most pages to read.

        Yields:
            The tags of the image, page by page.

        Raises:
            Unanswered: See tags_in() and next_path(); or the registry has
                more pages.
        """
        path = "tags/list?n=1000"
        for _page in range(most):
            reply = self.ask(GET, image, path, self.client.bounds.body_bytes)
            yield tags_in(reply)
            path = next_path(reply.headers.get("Link"), image)
            if path is None:
                return
        raise Unanswered(f"more than {most} pages of tags")


def token_address(challenge: str | None, repository: str) -> str | None:
    """
    Args:
        challenge: The registry's WWW-Authenticate header.
        repository: Name of the image below its registry.

    Returns:
        The https URL that hands out a token for pulling that image and for
        nothing else the challenge may name, or None for another challenge.
    """
    if challenge is None or len(challenge) > LONGEST_CHALLENGE or not challenge.lower().startswith(BEARER):
        return None
    named = dict(PARAMETER.findall(challenge))
    realm = named.get("realm")
    if realm is None or not realm.startswith("https://"):
        return None
    query = {"scope": f"repository:{repository}:pull", **{name: value for name, value in named.items() if name == "service"}}
    return f"{realm}{'&' if '?' in realm else '?'}{urlencode(query)}"


def token_in(document) -> str | None:
    """
    Args:
        document: The answer of a token service.

    Returns:
        The token in it, or None where it holds none a header can carry or
        one longer than any registry gives.
    """
    found = [document[name] for name in TOKEN_KEYS if name in document] if isinstance(document, dict) else []
    return next((token for token in found if isinstance(token, str) and len(token) <= LONGEST_TOKEN and token.isascii() and token.isprintable()), None)


def tags_in(reply: Reply) -> list:
    """
    Args:
        reply: A registry's answer to a request for a page of tags.

    Returns:
        The tags in it, none for an empty repository.

    Raises:
        Unanswered: It holds no list of tags.
    """
    if reply.status != OK:
        raise Unanswered(f"HTTP {reply.status} for the list of tags")
    document = document_of(reply.body)
    tags = document["tags"] if isinstance(document, dict) and "tags" in document else UNREADABLE
    if tags is None:
        return []
    if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
        raise Unanswered(UNREADABLE)
    return tags


def document_of(body: bytes):
    try:
        return json.loads(body)
    except (ValueError, RecursionError):
        return None


def next_path(link: str | None, image: Image) -> str | None:
    """
    Args:
        link: The Link header of a page of tags.
        image: The image.

    Returns:
        The next page as a path below the image's repository, or None for
        the last page.

    Raises:
        Unanswered: The next page lies elsewhere.
    """
    match = None if link is None else NEXT_PAGE.search(link)
    if match is None:
        return None
    base = f"https://{image.host}/v2/{image.repository}/"
    try:
        url = urljoin(f"{base}tags/list", match.group(1))
    except ValueError:
        raise Unanswered(UNREADABLE) from None
    if not url.startswith(f"{base}tags/list?"):
        raise Unanswered(UNREADABLE)
    parts = urlsplit(url)
    return f"tags/list?{parts.query}"


def image_judge(client: Client, _item):
    """
    Args:
        client: The client of the run.
        _item: Unused.

    Returns:
        A function from an Image to whether its registry serves it. Only a
        manifest shows that, not the page a redirect ends at.
    """
    registry = Registry(client)

    def judge(image: Image) -> bool:
        def ask(method: str) -> Reply:
            reply = registry.ask(method, image, f"manifests/{image.reference}", 0)
            if reply.status == OK and not reply.headers.get("Content-Type", "").lower().startswith(MANIFEST_TYPES):
                raise Unanswered(UNREADABLE)
            return reply

        return served(ask, frozenset())

    return judge


def digest_judge(client: Client, item):
    """
    Args:
        client: The client of the run.
        item: Bound rule whose `version_tag` setting matches in full what
            names a version, and whose `tag_pages` setting is the most
            pages of tags to read.

    Returns:
        A function from an Image pinned by digest to whether the digest is
        right: its registry lists no tag that names a version.
    """
    registry = Registry(client)
    where = f"enforcer of {item.binding.rule.id}"
    version = re.compile(require(item.binding.settings, "version_tag", where))
    most = require(item.binding.settings, "tag_pages", where)

    def judge(image: Image) -> bool:
        return not any(version.fullmatch(tag) for tags in registry.tag_pages(image, most) for tag in tags)

    return judge
