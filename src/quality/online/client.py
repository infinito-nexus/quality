import threading
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, fields, replace
from urllib.parse import urljoin

from quality.limit.board import BOARD
from quality.online.network import (
    Call,
    Network,
    NoEntry,
    Reply,
    Unanswered,
    exchange,
    target_of,
)
from quality.ruledata import require

MOVED = frozenset({301, 302, 303, 307, 308})
GONE = frozenset({404, 410})
ALIVE = frozenset({405, 406, 415})
BUSY = frozenset({429, 503})
OK = 200
REFUSED = 400
HEAD = "HEAD"
GET = "GET"
CREDENTIAL = "Authorization"
CLOSING_SECONDS = 30


class Cut(Unanswered):
    """
    Args:
        reason: The bound of the run that left the request out.
    """


@dataclass(frozen=True)
class Bounds:
    """
    Args:
        workers: Hosts asked at the same time.
        timeout: Seconds one request may take, name lookup included.
        seconds: Seconds the whole run of a rule may take.
        requests: Requests the whole run of a rule may send.
        redirects: Redirects one question may follow.
        head_bytes: Bytes of status and headers to read at most.
        body_bytes: Bytes of a registry's answer to read at most.
        patience: Failures in a row after which a host is left alone.
    """

    workers: int
    timeout: float
    seconds: float
    requests: int
    redirects: int
    head_bytes: int
    body_bytes: int
    patience: int


def bounds_of(settings: dict, where: str) -> Bounds:
    return Bounds(**{field.name: require(settings, field.name, where) for field in fields(Bounds)})


class Client:
    """
    Args:
        network: The network the requests go through.
        bounds: The bounds of this run; its time starts now. It ends
            CLOSING_SECONDS before the limit of the whole check, so the
            findings are still printed.
    """

    def __init__(self, network: Network, bounds: Bounds):
        self.network = network
        self.bounds = bounds
        self.deadline = time.monotonic() + min(bounds.seconds, BOARD.left() - CLOSING_SECONDS)
        self.left = bounds.requests
        self.lock = threading.Lock()
        self.gates = {}
        self.failures = Counter()

    def stop(self) -> None:
        with self.lock:
            self.left = 0

    def gate(self, host: str) -> threading.Lock:
        with self.lock:
            return self.gates.setdefault(host, threading.Lock())

    def in_time(self) -> None:
        if time.monotonic() >= self.deadline:
            raise Cut("the run took all the time it may")

    def spend(self, host: str) -> None:
        """
        Args:
            host: The host the next request goes to.

        Raises:
            Cut: The run has no time or no request left.
            Unanswered: The host failed too often in a row.
        """
        with self.lock:
            if self.left <= 0:
                raise Cut("the run sent all the requests it may")
            self.in_time()
            if self.failures[host] >= self.bounds.patience:
                raise Unanswered(f"not asked after {self.bounds.patience} failures in a row")
            self.left -= 1

    def record(self, host: str, failed: bool) -> None:
        with self.lock:
            self.failures[host] = self.failures[host] + 1 if failed else 0

    def send(self, call: Call) -> Reply:
        """
        Args:
            call: One request.

        Returns:
            Its answer, a redirect not followed. No other request is under
            way to the same host meanwhile.

        Raises:
            Unanswered: See exchange() and spend().
        """
        host = target_of(call.url).host
        with self.gate(host):
            self.spend(host)
            deadline = min(self.deadline, time.monotonic() + self.bounds.timeout)
            try:
                reply = exchange(self.network, call, self.bounds.head_bytes, deadline)
            except NoEntry:
                raise
            except Unanswered:
                self.record(host, True)
                self.in_time()
                raise
            self.record(host, reply.status in BUSY)
            return reply

    def follow(self, call: Call) -> Reply:
        """
        Args:
            call: One request.

        Returns:
            The answer at the end of its redirects, each checked like the
            first request and sent without the credential of the call once
            it leaves the first host.

        Raises:
            Unanswered: See send(); or it was redirected too often.
        """
        first = origin_of(call.url)
        for _hop in range(self.bounds.redirects + 1):
            reply = self.send(call)
            place = reply.headers.get("Location")
            if reply.status not in MOVED or place is None:
                return reply
            url = moved_to(call.url, place)
            headers = call.headers if origin_of(url) == first else {name: value for name, value in call.headers.items() if name != CREDENTIAL}
            call = replace(call, url=url, headers=headers)
        raise Unanswered(f"more than {self.bounds.redirects} redirects")

    def connects(self, canaries: list) -> bool:
        """
        Args:
            canaries: URLs of well-known hosts.

        Returns:
            True when one of them answers, so the machine has a network and
            a name the DNS does not know is missing for everybody. Also True
            when a bound of the run is reached, which every target then names.
        """
        for url in canaries:
            try:
                self.follow(Call(HEAD, url, {}, 0))
            except Cut:
                return True
            except Unanswered:
                continue
            return True
        return False


def origin_of(url: str) -> tuple:
    target = target_of(url)
    return target.scheme, target.host, target.port


def moved_to(url: str, place: str) -> str:
    """
    Args:
        url: The URL that was asked.
        place: Its Location header, which http.client decodes as Latin-1.

    Returns:
        The absolute URL it names.

    Raises:
        Unanswered: It names none.
    """
    try:
        return urljoin(url, place.encode("latin-1").decode("utf-8", "replace").strip())
    except ValueError:
        raise Unanswered("a malformed redirect") from None


def served(ask: Callable, alive: frozenset) -> bool:
    """
    Args:
        ask: Sends one request with the method it is given, HEAD or GET,
            and returns the Reply.
        alive: Codes of a refusal that still prove the target is there.

    Returns:
        True when the target is there, False when it is gone. A HEAD that
        is refused or finds nothing is asked again with GET, whose answer
        counts, since some hosts answer HEAD wrongly.

    Raises:
        Unanswered: The answer says nothing about the target.
    """
    status = ask(HEAD).status
    if status >= REFUSED and status not in BUSY:
        status = ask(GET).status
    if status in GONE:
        return False
    if OK <= status < REFUSED or status in alive:
        return True
    raise Unanswered(f"HTTP {status}")


def sweep(client: Client, targets: dict, judge: Callable) -> dict:
    """
    Args:
        client: The client of the run.
        targets: Host to its targets.
        judge: Function from a target to True or False, or raising
            Unanswered.

    Returns:
        Target to that answer, or to the Unanswered. A host's targets are
        asked one after another, the longest list first.
    """
    pool = ThreadPoolExecutor(client.bounds.workers)
    try:
        queues = sorted(targets.values(), key=len, reverse=True)
        return dict(pair for answers in pool.map(lambda queue: [(target, judged(judge, target)) for target in queue], queues) for pair in answers)
    finally:
        client.stop()
        pool.shutdown()


def judged(judge: Callable, target):
    try:
        return judge(target)
    except Unanswered as reason:
        return reason
