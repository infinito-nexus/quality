import contextlib
import http.client
import io
import ipaddress
import queue
import re
import socket
import ssl
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import SplitResult, quote, urlsplit

from quality.db import network_variables
from quality.legal.registry import CA_DIR, CA_FILES, PROXY_SUFFIX
from quality.online.address import public

AGENT = "quality-check"
PORTS = {"http": 80, "https": 443}
HOST = re.compile(r"[a-z0-9_](?:[a-z0-9._-]*[a-z0-9])?")
LONGEST_HOST = 253
RESPELLED = "\N{LATIN SMALL LETTER SHARP S}\N{GREEK SMALL LETTER FINAL SIGMA}\N{ZERO WIDTH NON-JOINER}\N{ZERO WIDTH JOINER}"
ADDRESSES = 4
SAFE = "/%:@!$&'()*+,;=~?[]"
UNPROXIED = "no_proxy"
MALFORMED = "a malformed address"
OVERSIZED = "an answer over the size limit"


class Unanswered(Exception):
    """Carries, as its text, why a request says nothing about its target."""


class NoEntry(Unanswered):
    """The DNS knows no such host."""


@dataclass(frozen=True)
class Network:
    """
    Args:
        lookup: Function (host, port) to the addresses of the host, raising
            socket.gaierror as socket.getaddrinfo does.
        public: Function from an address to whether a request may go there.
        dial: Function (address, port, seconds) to a connected socket.
        tls: The ssl.SSLContext that verifies an https host.
    """

    lookup: Callable
    public: Callable
    dial: Callable
    tls: ssl.SSLContext


@dataclass(frozen=True)
class Target:
    scheme: str
    host: str
    port: int
    path: str

    def authority(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        return host if self.port == PORTS[self.scheme] else f"{host}:{self.port}"


@dataclass(frozen=True)
class Call:
    """
    Args:
        method: HEAD or GET.
        url: Absolute URL.
        headers: Request headers beside those exchange() sets.
        body_bytes: The most bytes of the body to read, 0 to read none.
    """

    method: str
    url: str
    headers: dict
    body_bytes: int


@dataclass(frozen=True)
class Reply:
    """
    Args:
        url: The URL that gave the answer, after any redirect.
        status: Its status.
        headers: Its headers.
        body: Its body, empty where the call reads none.
    """

    url: str
    status: int
    headers: http.client.HTTPMessage
    body: bytes


def proxied(environ: dict) -> bool:
    """
    Args:
        environ: The caller's environment.

    Returns:
        True when a proxy is set. It would choose the address by itself, so
        nothing could check it, and going round it would break the rule the
        machine's owner set.
    """
    names = {name.lower() for name, value in network_variables(environ).items() if value}
    return any(name.endswith(PROXY_SUFFIX) and name != UNPROXIED for name in names)


def system_network(environ: dict) -> Network:
    """
    Args:
        environ: The caller's environment; only the variables naming its
            trusted certificates are read.

    Returns:
        The network of this machine: public addresses only.
    """
    passed = network_variables(environ)
    cafile = next((passed[name] for name in CA_FILES if passed.get(name)), None)
    tls = ssl.create_default_context(cafile=cafile, capath=passed.get(CA_DIR))
    return Network(addresses_of, public, lambda address, port, seconds: socket.create_connection((address, port), seconds), tls)


def literal(host: str) -> bool:
    """
    Args:
        host: Host of a URL.

    Returns:
        True for an address, not for one bound to an interface by a zone.
    """
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return "%" not in host


def addresses_of(host: str, port: int) -> list:
    """
    Args:
        host: Host name or address.
        port: Port to connect to.

    Returns:
        Its addresses. The name is looked up as absolute, so no search
        domain of this machine is appended.
    """
    if literal(host):
        return [host]
    return list(dict.fromkeys(found[4][0] for found in socket.getaddrinfo(f"{host}.", port, type=socket.SOCK_STREAM)))


def host_of(parts: SplitResult) -> str:
    """
    Args:
        parts: A split URL.

    Returns:
        Its host as the DNS spells it: lower case, ASCII, no dot at the end.

    Raises:
        Unanswered: The DNS can hold no such name, or the two versions of
            IDNA spell it differently, so it may name two hosts.
    """
    host = (parts.hostname or "").rstrip(".")
    if any(char in host for char in RESPELLED):
        raise Unanswered("a host name with two spellings in the DNS")
    try:
        name = host.encode("idna").decode("ascii") if len(host) <= LONGEST_HOST else ""
    except UnicodeError:
        name = ""
    if HOST.fullmatch(name) is None and not literal(name):
        raise Unanswered(MALFORMED)
    return name


def target_of(url: str) -> Target:
    """
    Args:
        url: An absolute URL out of a file or a Location header.

    Returns:
        What to connect to and to ask for, without the fragment.

    Raises:
        Unanswered: It is no http or https URL, names a user or a port
            other than 80 and 443, or see host_of().
    """
    try:
        parts = urlsplit(url)
        port, path = parts.port, request_path(parts)
    except ValueError:
        raise Unanswered(MALFORMED) from None
    if parts.scheme not in PORTS:
        raise Unanswered("a scheme other than http and https")
    if "@" in parts.netloc:
        raise Unanswered("a user name in the address")
    ports = {None: PORTS[parts.scheme], **{number: number for number in PORTS.values()}}
    if port not in ports:
        raise Unanswered("a port other than 80 and 443")
    return Target(parts.scheme, host_of(parts), ports[port], path)


def request_path(parts: SplitResult) -> str:
    query = f"?{parts.query}" if parts.query else ""
    return quote(f"/{parts.path.removeprefix('/')}{query}", safe=SAFE)


def seconds_left(deadline: float) -> float:
    left = deadline - time.monotonic()
    if left <= 0:
        raise TimeoutError
    return left


def within(seconds: float, call: Callable):
    """
    Args:
        seconds: How long to wait.
        call: A blocking call without a timeout of its own, such as a name
            lookup.

    Returns:
        What it returns.

    Raises:
        TimeoutError: It did not end in time; its thread is left behind and
            does not keep the process alive.
        Unanswered: The threads left behind are as many as the machine
            allows.
        OSError, ValueError: As the call raises them.
    """
    done = queue.SimpleQueue()

    def run() -> None:
        try:
            done.put((call(), None))
        except (OSError, ValueError) as error:
            done.put((None, error))

    try:
        threading.Thread(target=run, daemon=True).start()
    except RuntimeError:
        raise Unanswered("no thread left to look up a name") from None
    try:
        value, error = done.get(timeout=seconds)
    except queue.Empty:
        raise TimeoutError from None
    if error is not None:
        raise error
    return value


class Bounded(io.RawIOBase):
    """
    Args:
        sock: A connected socket.
        deadline: time.monotonic() value every read ends by, so an answer
            that drips in byte by byte is cut as well.
        limit: The most bytes to read.
    """

    def __init__(self, sock, deadline: float, limit: int):
        super().__init__()
        self.sock = sock
        self.deadline = deadline
        self.left = limit

    def readable(self) -> bool:
        return True

    def readinto(self, buffer) -> int:
        if self.left <= 0:
            raise Unanswered(OVERSIZED)
        self.sock.settimeout(seconds_left(self.deadline))
        count = self.sock.recv_into(memoryview(buffer)[: self.left])
        self.left -= count
        return count


class Wire:
    """
    A connected socket as http.client uses one, for one request.

    Args:
        sock: A connected socket.
        deadline: See Bounded.
        limit: See Bounded; it holds until allow() sets the next one.
    """

    def __init__(self, sock, deadline: float, limit: int):
        self.sock = sock
        self.deadline = deadline
        self.reader = Bounded(sock, deadline, limit)

    def allow(self, count: int) -> None:
        self.reader.left = count

    def sendall(self, data: bytes) -> None:
        self.sock.settimeout(seconds_left(self.deadline))
        self.sock.sendall(data)

    def makefile(self, _mode: str) -> io.BufferedReader:
        return io.BufferedReader(self.reader)

    def close(self) -> None:
        """Leaves the socket to exchange(), since http.client closes it before the answer is read."""


def checked_addresses(network: Network, target: Target, deadline: float) -> list:
    """
    Args:
        network: The network.
        target: What to connect to.
        deadline: time.monotonic() value the lookup ends by.

    Returns:
        The addresses of the host.

    Raises:
        NoEntry: The DNS has no such name.
        Unanswered: The lookup failed, or one of the addresses is not
            public.
    """
    try:
        found = within(seconds_left(deadline), lambda: network.lookup(target.host, target.port))
    except socket.gaierror as error:
        if error.errno == socket.EAI_NONAME:
            raise NoEntry("no DNS entry") from None
        raise Unanswered("the name lookup failed") from None
    if not found or not all(network.public(address) for address in found):
        raise Unanswered("an address that is not public")
    return found


def connected(network: Network, target: Target, deadline: float):
    """
    Args:
        network: The network.
        target: What to connect to.
        deadline: time.monotonic() value the connection stands by.

    Returns:
        A socket to one of the checked addresses, with TLS for https. The
        name is not looked up again, and the address the socket ended at is
        checked before a byte is sent.
    """
    found = checked_addresses(network, target, deadline)
    sock = dialled(network, found[:ADDRESSES], target.port, deadline)
    try:
        if not network.public(sock.getpeername()[0]):
            raise Unanswered("an address that is not public")
        if target.scheme == "http":
            return sock
        sock.settimeout(seconds_left(deadline))
        return network.tls.wrap_socket(sock, server_hostname=target.host)
    except BaseException:
        sock.close()
        raise


def dialled(network: Network, addresses: list, port: int, deadline: float):
    for index, address in enumerate(addresses, start=1):
        try:
            return network.dial(address, port, seconds_left(deadline) / (len(addresses) - index + 1))
        except OSError:
            if index == len(addresses):
                raise
    raise OSError


def exchange(network: Network, call: Call, head_bytes: int, deadline: float) -> Reply:
    """
    Args:
        network: The network.
        call: The request. It carries no cookie, no credential of the
            machine and nothing about it.
        head_bytes: The most bytes of status and headers to read.
        deadline: time.monotonic() value the whole exchange ends by.

    Returns:
        The answer to this one request; a redirect is not followed.

    Raises:
        Unanswered: No answer, or none this layer may ask for or read.
    """
    target = target_of(call.url)
    try:
        with contextlib.closing(connected(network, target, deadline)) as sock:
            return answer(Wire(sock, deadline, head_bytes), target, call)
    except TimeoutError:
        raise Unanswered("no answer in time") from None
    except ssl.SSLError:
        raise Unanswered("no trusted TLS connection") from None
    except (OSError, ValueError, http.client.HTTPException):
        raise Unanswered("no connection or no readable answer") from None


def answer(wire: Wire, target: Target, call: Call) -> Reply:
    """
    Args:
        wire: The connection.
        target: Where it leads.
        call: The request.

    Returns:
        The answer.

    Raises:
        Unanswered: It is over a size limit. The body is measured as well,
            since the part that came with the headers is in the buffer
            before its own limit holds.
    """
    connection = http.client.HTTPConnection(target.host, target.port)
    connection.sock = wire
    headers = {"Host": target.authority(), "User-Agent": AGENT, "Accept": "*/*", "Connection": "close"}
    connection.request(call.method, target.path, headers={**headers, **call.headers})
    with contextlib.closing(connection.getresponse()) as response:
        wire.allow(call.body_bytes)
        body = response.read() if call.body_bytes else b""
        if len(body) > call.body_bytes:
            raise Unanswered(OVERSIZED)
        return Reply(call.url, response.status, response.headers, body)
