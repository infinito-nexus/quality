import http.client
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from quality import QualityError
from quality.ruledata import require

TOKEN_VARIABLES = ("GITHUB_TOKEN", "GH_TOKEN")
SLUG = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
SCP_LIKE = re.compile(r"^(?:[^@/:]+@)?([^@/:]+):")
GITHUB_HOST = "github.com"
READ = "GET"
API_WHERE = "bots.yml api"
UNREADABLE = (403, 404, 409)
PAGE_SIZE = 100


def github_url(url: str) -> bool:
    """
    Args:
        url: A git remote URL: https, ssh, scp-like `git@github.com:OWNER/NAME`
            or a local path.

    Returns:
        True when its host is github.com.
    """
    if "://" in url:
        try:
            return urllib.parse.urlsplit(url).hostname == GITHUB_HOST
        except ValueError:
            return False
    match = SCP_LIKE.match(url)
    return match is not None and match.group(1).lower() == GITHUB_HOST


def hosted(repo) -> bool:
    """
    Args:
        repo: The checked Repo.

    Returns:
        True when one of its remotes is on github.com, so the GitHub bots
        apply to it.
    """
    return any(github_url(url) for url in repo.remote_urls())


@dataclass(frozen=True)
class Response:
    status: int
    body: bytes

    def ok(self) -> bool:
        return 200 <= self.status < 300

    def document(self):
        return json.loads(self.body) if self.body else None


def token_of(environ: dict) -> str | None:
    """
    Args:
        environ: The caller's environment.

    Returns:
        The first non-empty token of TOKEN_VARIABLES, or None.
    """
    for name in TOKEN_VARIABLES:
        if environ.get(name):
            return environ[name]
    return None


def checked_slug(slug: str | None) -> str:
    if slug is None or not SLUG.match(slug):
        raise QualityError("a repository is named OWNER/NAME, by --repo or GITHUB_REPOSITORY")
    return slug


class GitHub:
    """
    Args:
        token: The API token; it leaves only in the Authorization header.
        transport: Function (method, url, headers, body) to (status, bytes).
        url: API root, such as https://api.github.com.
    """

    def __init__(self, token: str, transport, url: str):
        self.token = token
        self.transport = transport
        self.url = url.rstrip("/")
        self.writes = frozenset()
        self.log = []

    def allow(self, calls) -> None:
        """
        Args:
            calls: (method, path) pairs that send() may make; every other
                write is refused before it leaves.
        """
        self.writes = frozenset(calls)

    def request(self, method: str, path: str, document) -> Response:
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {self.token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "quality",
        }
        body = None
        if document is not None:
            body = json.dumps(document).encode("utf-8")
            headers["Content-Type"] = "application/json"
        self.log.append((method, path))
        status, data = self.transport(method, f"{self.url}{path}", headers, body)
        return Response(status, data)

    def get(self, path: str) -> Response:
        return self.request(READ, path, None)

    def json(self, path: str):
        """
        Args:
            path: API path below the root.

        Returns:
            The decoded body of a successful GET.

        Raises:
            QualityError: GitHub answered with another status.
        """
        response = self.get(path)
        if not response.ok():
            raise QualityError(f"GitHub answered {response.status} for GET {path.split('?', 1)[0]}")
        return response.document()

    def send(self, method: str, path: str, document) -> Response:
        """
        Args:
            method: PUT, PATCH or POST.
            path: API path below the root.
            document: JSON body, or None.

        Returns:
            The response.

        Raises:
            QualityError: The call is not one allow() named, or GitHub
                refused it.
        """
        if (method, path) not in self.writes:
            raise QualityError(f"quality bots apply refuses {method} {path}: not a planned call")
        response = self.request(method, path, document)
        if not response.ok():
            raise QualityError(f"GitHub answered {response.status} for {method} {path}")
        return response


def urllib_transport(api: dict, environ: dict):
    """
    Args:
        api: The `api` section of rules/bots.yml with the per-request
            `timeout` in seconds and the `max_bytes` of one response.
        environ: The caller's environment; only its network variables are read.

    Returns:
        A transport for GitHub that follows no redirect.
    """
    from quality.legal.registry import opener

    timeout = require(api, "timeout", API_WHERE)
    limit = require(api, "max_bytes", API_WHERE)
    open_url = opener(environ).open

    def send(method: str, url: str, headers: dict, body: bytes | None) -> tuple:
        request = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with open_url(request, timeout=timeout) as response:
                status, data = response.status, response.read(limit + 1)
        except urllib.error.HTTPError as error:
            status, data = error.code, error.read(limit + 1)
        except (OSError, http.client.HTTPException):
            raise QualityError(f"GitHub API unreachable for {method} {url.split('?', 1)[0]}") from None
        if len(data) > limit:
            raise QualityError(f"GitHub answered more than {limit} bytes for {method} {url.split('?', 1)[0]}")
        return status, data

    return send


def client(api: dict, environ: dict) -> GitHub | None:
    """
    Args:
        api: The `api` section of rules/bots.yml.
        environ: The caller's environment.

    Returns:
        A client with the token of the environment, or None without one.
    """
    token = token_of(environ)
    if token is None:
        return None
    url = require(api, "url", API_WHERE)
    if not str(url).startswith("https://"):
        raise QualityError(f"{API_WHERE} url must be https, so the token never travels in clear text")
    return GitHub(token, urllib_transport(api, environ), url)


def read(github, path: str) -> tuple:
    """
    Args:
        github: The GitHub client.
        path: API path below the root.

    Returns:
        (document, None) on success, or (None, reason) when GitHub answers
        with a status of UNREADABLE, so the caller reports not_covered and
        never a pass.

    Raises:
        QualityError: GitHub answered with another failure.
    """
    return readable(github.get(path), path)


def readable(response: Response, path: str) -> tuple:
    """
    Args:
        response: The answer to a GET.
        path: Its API path.

    Returns:
        What read() returns for that answer.
    """
    failure = f"GitHub answered {response.status} for GET {path.split('?', 1)[0]}"
    if response.status in UNREADABLE:
        return None, failure
    if not response.ok():
        raise QualityError(failure)
    return response.document(), None


def read_all(github, path: str, items) -> tuple:
    """
    Args:
        github: The GitHub client.
        path: API path below the root, without a query.
        items: Function from one page to its list.

    Returns:
        (every item of every page, None), or (None, reason) as read() does.
    """
    found = []
    page = 1
    while True:
        document, reason = read(github, f"{path}?per_page={PAGE_SIZE}&page={page}")
        if reason:
            return None, reason
        batch = items(document)
        found += batch
        if len(batch) < PAGE_SIZE:
            return found, None
        page += 1
