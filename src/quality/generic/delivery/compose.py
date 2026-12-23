import re
from dataclasses import dataclass

import yaml

from quality.embedded.workflow import scalar, sequence_items
from quality.uniqueyaml import Merged, composed

SERVICES = "services"
SERVICES_KEY = re.compile(r"^[\"']?services[\"']?[ \t]*:", re.MULTILINE)
DEFINING = ("image", "build", "extends", "provider")
SOURCE_TOKEN = re.compile(r"\$\{|[}:]")
DOLLAR = re.compile(r"\$\$|\$(?![A-Za-z_{])")
COMMENT = re.compile(r"(?:^|\s)#")
QUOTES = "\"'"


@dataclass(frozen=True)
class Service:
    """
    Args:
        name: Its key under `services`.
        line: Line of that key, counted from 1.
        body: Its composed YAML node.
        merged: Reads the mappings of its document.
    """

    name: str
    line: int
    body: yaml.Node
    merged: Merged

    def value(self, key: str):
        return self.merged.value(self.body, key)

    def defined(self) -> bool:
        return any(self.value(key) is not None for key in DEFINING)


def services(path: str, text: str) -> list:
    """
    Args:
        path: Path of a YAML file, for errors.
        text: Its content, a template's Jinja masked.

    Returns:
        Each Service below a top-level `services` mapping; none where the
        text is no valid YAML or holds no such mapping.

    Raises:
        QualityError: See Merged.keyed().
    """
    found = []
    for root in composed(text) if SERVICES_KEY.search(text) else ():
        merged = Merged(path)
        named = merged.keyed(merged.value(root, SERVICES))
        found += [Service(name, key.start_mark.line + 1, body, merged) for name, (key, body) in named.items()]
    return found


def host_network_builds(path: str, text: str) -> list:
    """
    Args:
        path: As for services().
        text: As for services().

    Returns:
        The line of each `network: host` in the build of a service.
    """
    networks = [service.merged.value(service.value("build"), "network") for service in services(path, text)]
    return sorted({node.start_mark.line + 1 for node in networks if scalar(node) == "host"})


def bind_sources(path: str, text: str) -> list:
    """
    Args:
        path: As for services().
        text: As for services().

    Returns:
        (line, source) per bind mount of a service as the file writes it.
        The source of the short syntax counts only where it starts with a
        dot, since any other relative name there is a named volume. A node
        is read once however many aliases name it.
    """
    listed = services(path, text)
    volumes = {id(node): (node, service.merged) for service in listed if (node := service.value("volumes")) is not None}
    entries = {id(entry): (entry, merged) for node, merged in volumes.values() for entry in sequence_items(node)}
    sources = {id(source): (source, entry) for entry, merged in entries.values() if (source := mount_source(entry, merged)) is not None}
    found = dict.fromkeys((source.start_mark.line + 1, bind_path(source, entry)) for source, entry in sources.values())
    return [(row, bound) for row, bound in found if bound]


def mount_source(entry, merged: Merged):
    if isinstance(entry, yaml.ScalarNode):
        return entry
    source = merged.value(entry, "source") or merged.value(entry, "src")
    return source if scalar(merged.value(entry, "type")) == "bind" and isinstance(source, yaml.ScalarNode) else None


def bind_path(source: yaml.ScalarNode, entry) -> str:
    """
    Args:
        source: The node mount_source() found.
        entry: The entry of `volumes` it is from.

    Returns:
        The path before the first colon outside a `${...}` of a short
        entry, or the source of a long one, opened by `./` where it names
        a relative path without it.
    """
    if source is not entry:
        return source.value if source.value.startswith((".", "/", "~", "$")) or not source.value else f"./{source.value}"
    depth = 0
    for token in SOURCE_TOKEN.finditer(source.value):
        if token.group() == ":" and not depth:
            return source.value[: token.start()]
        depth = max(0, depth + {"${": 1, "}": -1, ":": 0}[token.group()])
    return ""


def bare_dollars(text: str) -> list:
    """
    Args:
        text: Content of a compose file, a template's Jinja masked.

    Returns:
        The line of each `$` outside a comment that opens no variable and
        is not doubled.
    """
    return [row for row, line in enumerate(text.split("\n"), start=1) if any(found.group() == "$" for found in DOLLAR.finditer(uncommented(line)))]


def uncommented(line: str) -> str:
    """
    Args:
        line: A line of a YAML file.

    Returns:
        The text before its first `#` that opens a comment. One after an
        odd number of quotes is taken for text.
    """
    comment = COMMENT.search(line)
    if comment is None or any(line.count(quote, 0, comment.start()) % 2 for quote in QUOTES):
        return line
    return line[: comment.start()]
