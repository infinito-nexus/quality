import re

HIGHEST = 65535
EXPOSE = re.compile(r"^\s*EXPOSE\s+(?P<rest>.*)", re.I)
EXPOSED = re.compile(r"(?<![\w$])(?P<port>\d{2,5})(?:/(?:tcp|udp))?(?![\w.])")
VARIABLE = r"\$\{[^}\n]{0,256}\}"
DEFAULT = re.compile(r"\$\{(\w{1,64}):?[-=?+][^}\n]{0,256}\}")
IMAGE_URL = re.compile(r"docker(?:-image)?://[^\s'\"]{0,512}", re.I)
CREDENTIALS = re.compile(r"(?<=://)[^\s/?#@'\"]{0,256}@")
HOST_PORT = rf"(?:[\d.]+:)?(?:(?P<host>\d{{2,5}})|{VARIABLE}):(?P<container>\d{{2,5}})"
PUBLISH = re.compile(rf"(?:^|\s)(?:-p|--publish)(?:\s+|=)[\"']?{HOST_PORT}(?!\d)")
PORT_ITEM = re.compile(rf"^\s*-\s*[\"']?{HOST_PORT}(?:/(?:tcp|udp))?[\"']?\s*(?:#.*)?$")
PORT_KEY = re.compile(
    r"(?<![\w.-])(?:(?:[\w.-]*[_.-])?(?:port|Port|PORT)|[A-Za-z][A-Za-z0-9]*Port|--[ds]port|published|target|listen|Listen)"
    r"[\"']?(?:\s*(?:::=|[:?+]=|[:=,])\s*|\s+)[\"']?(?P<port>\d{2,5})(?![\w.])"
)
COMMENT = re.compile(r"(?:^|\s)#.*")
VALUE = re.compile(r"^\s*(?:-\s+)?[\"']?[\w.-]{1,128}[\"']?\s*[:=]\s*[\"']?(?P<port>\d{2,5})[\"']?\s*$")
URL_HOST = re.compile(
    r"(?:(?<![a-z0-9+.-])[a-z][a-z0-9+.-]*://[^\s/:@'\"]+"
    r"|(?<![\w.-])(?:localhost|\d{1,3}(?:\.\d{1,3}){3}|\[[0-9a-f:]*\])):(?P<port>\d{2,5})(?![\w.@%~+-])",
    re.I,
)
GROUPS = ("port", "host", "container")


def line_ports(line: str) -> list:
    """
    Args:
        line: One line of a config or build file.

    Returns:
        Each port number, sorted, the line names in a port context: an `EXPOSE`
        list, `-p` or `--publish A:B`, a compose `ports:` item `A:B`, a key or
        flag ending in `port`, a `published`, `target` or `listen` key, each
        followed by `:`, `=`, a Make assignment, a comma or a space, and the
        port of a URL or of localhost or an IP address; each number 10 to
        65535. A `#` comment, whole or trailing, a line that is a `;` comment,
        the default of a `${NAME:-default}` expansion, URL credentials and a
        `docker://` or `docker-image://` image reference name none.
    """
    code = COMMENT.sub("", line)
    if code.lstrip().startswith(";"):
        return []
    code = CREDENTIALS.sub("", IMAGE_URL.sub(" ", DEFAULT.sub(r"${\1}", code)))
    return sorted({int(port) for port in context_ports(code) if 0 < int(port) <= HIGHEST})


def context_ports(line: str) -> list:
    expose = EXPOSE.match(line)
    found = [] if expose is None else [match.group("port") for match in EXPOSED.finditer(expose.group("rest"))]
    for pattern in (PUBLISH, PORT_ITEM, PORT_KEY, URL_HOST):
        found += [match.group(name) for match in pattern.finditer(line) for name in GROUPS if name in pattern.groupindex]
    return [port for port in found if port is not None]


def source_ports(line: str) -> list:
    """
    Args:
        line: One line of a port source the repository declares.

    Returns:
        The ports of line_ports, plus the number a key assigns as its whole
        value, such as `http: 8080` under the `ports:` of `meta/services.yml`,
        sorted; each number 10 to 65535.
    """
    value = VALUE.match(COMMENT.sub("", line))
    assigned = set() if value is None else {int(value.group("port"))}
    return sorted({port for port in assigned if 0 < port <= HIGHEST} | set(line_ports(line)))


def port_places(snapshot, paths: list, declared) -> dict:
    """
    Args:
        snapshot: Snapshot holding the files.
        paths: Config and build files and declared port sources to read.
        declared: Spec of the port sources the repository declares, whose
            lines source_ports reads; line_ports reads every other file.

    Returns:
        Port number to each file naming it, to its lines there.
    """
    snapshot.export(paths)
    places = {}
    for path in paths:
        ports = source_ports if declared.match_file(path) else line_ports
        for row, line in enumerate(snapshot.lines(path), 1):
            for port in ports(line):
                places.setdefault(port, {}).setdefault(path, []).append(row)
    return places
