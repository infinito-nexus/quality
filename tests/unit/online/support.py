import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from quality.online.address import public
from quality.online.client import Bounds, Client
from quality.online.network import Call, Network

RULES = Path(__file__).resolve().parents[3] / "rules"
LOCAL = "127.0.0.1"
OUTSIDE = "93.184.215.14"
ROOTS = ("/", "/v2/")
BOUNDS = Bounds(workers=4, timeout=5, seconds=60, requests=100, redirects=5, head_bytes=65536, body_bytes=65536, patience=3)


class Handler(BaseHTTPRequestHandler):
    def do_HEAD(self) -> None:
        self.server.answer(self)

    def do_GET(self) -> None:
        self.server.answer(self)

    def log_message(self, *_args) -> None:
        return


class Site(ThreadingHTTPServer):
    """
    Args:
        answers: "host/path" to a (status, headers, body) tuple or to a
            function that gets the handler of the request. The root of a
            host and of a registry answers 200, all else 404. The server on
            127.0.0.1 stands for every host a test names.
    """

    daemon_threads = True

    def __init__(self, answers: dict):
        super().__init__((LOCAL, 0), Handler)
        self.answers = answers
        self.asked = []
        self.headers = []

    def handle_error(self, _request, _client) -> None:
        return

    def answer(self, handler: Handler) -> None:
        key = f"{handler.headers['Host']}{handler.path}"
        self.asked.append(f"{handler.command} {key}")
        self.headers.append(dict(handler.headers.items()))
        found = self.answers[key] if key in self.answers else (200 if handler.path in ROOTS else 404, {}, b"")
        if callable(found):
            found(handler)
        else:
            respond(handler, *found)

    def beside_canaries(self) -> list:
        """
        Returns:
            The requests without those for the root of a host or registry.
        """
        return [line for line in self.asked if not line.endswith(tuple(f"{name}{root}" for name in canary_hosts(self.asked) for root in ROOTS))]


def canary_hosts(asked: list) -> set:
    return {line.split(" ")[1].split("/")[0] for line in asked}


def respond(handler: Handler, status: int, headers: dict, body: bytes) -> None:
    handler.send_response(status)
    for name, value in headers.items():
        handler.send_header(name, value)
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    if handler.command == "GET":
        handler.wfile.write(body)


def refusing_head(status: int, answer: tuple):
    """
    Args:
        status: Status a HEAD gets.
        answer: The (status, headers, body) a GET gets.

    Returns:
        An answer for Site.
    """
    return lambda handler: respond(handler, *((status, {}, b"") if handler.command == "HEAD" else answer))


class NoTls:
    def wrap_socket(self, sock, server_hostname: str):
        """
        Args:
            sock: A connected socket.
            server_hostname: Name of the host.

        Returns:
            The socket as it is, since the site speaks plain HTTP.
        """
        assert server_hostname
        return sock


def outside_or_local(address: str) -> bool:
    return address == LOCAL or public(address)


def network_to(site: Site, addresses: dict) -> Network:
    """
    Args:
        site: The server every connection ends at.
        addresses: Host to the addresses its lookup gives, a public one for
            every host not in it. An exception is raised instead.

    Returns:
        A network with the address check of the real one, which lets the
        site through as well, though it is on this machine.
    """

    def lookup(host: str, _port: int) -> list:
        found = addresses[host] if host in addresses else [OUTSIDE]
        if isinstance(found, Exception):
            raise found
        return found

    return Network(lookup, outside_or_local, lambda _address, _own: False, lambda _address, _port, seconds: socket.create_connection(site.server_address, seconds), NoTls())


def client_to(site: Site) -> Client:
    return Client(network_to(site, {}), BOUNDS)


def head(url: str) -> Call:
    return Call("HEAD", url, {}, 0)


NO_ENTRY = socket.gaierror(socket.EAI_NONAME, "Name or service not known")


@pytest.fixture
def serve():
    """
    Yields:
        A function from the answers of a Site to that site, running.
    """
    running = []

    def start(answers: dict) -> Site:
        site = Site(answers)
        threading.Thread(target=site.serve_forever, args=(0.01,), daemon=True).start()
        running.append(site)
        return site

    yield start
    for site in running:
        site.shutdown()
        site.server_close()
