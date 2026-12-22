import re
from dataclasses import dataclass

import yaml

from quality.declared.pins import merge_sources
from quality.embedded.workflow import scalar, sequence_items
from quality.ruledata import YAML_LOADER

SERVICES = "services"
SERVICES_KEY = re.compile(r"^[\"']?services[\"']?[ \t]*:", re.MULTILINE)
MERGE_KEY = "<<"
MERGE_LIMIT = 64
DEFINING = ("image", "build", "extends", "provider")
SOURCE_TOKEN = re.compile(r"\$\{|[}:]")
DOLLAR = re.compile(r"\$\$|\$(?![A-Za-z_{])")
COMMENT = re.compile(r"(?:^|\s)#")
QUOTES = "\"'"


class Mappings:
    """Mappings of one document, each read once however often a merge key names it."""

    def __init__(self):
        self.read = {}

    def own(self, node) -> tuple:
        if id(node) not in self.read:
            mapping = isinstance(node, yaml.MappingNode)
            pairs = [(key, value) for key, value in node.value if isinstance(key, yaml.ScalarNode)] if mapping else []
            self.read[id(node)] = ({key.value: (key, value) for key, value in pairs}, merge_sources(node) if mapping else [])
        return self.read[id(node)]

    def layers(self, node):
        """
        Args:
            node: A composed YAML node, or None.

        Yields:
            The own entries of the mapping and of each mapping it merges,
            key text to key and value node, the one that wins first. It
            stops after MERGE_LIMIT of them, so a merge cycle or bomb costs
            a fixed number of steps.
        """
        pending = [node]
        for _ in range(MERGE_LIMIT):
            if not pending:
                return
            entries, sources = self.own(pending.pop())
            pending += reversed(sources)
            yield entries

    def value(self, node, key: str):
        return next((entries[key][1] for entries in self.layers(node) if key in entries), None)


@dataclass(frozen=True)
class Service:
    """
    Args:
        name: Its key under `services`.
        line: Line of that key, counted from 1.
        body: Its composed YAML node.
        mappings: The Mappings of its document.
    """

    name: str
    line: int
    body: yaml.Node
    mappings: Mappings

    def value(self, key: str):
        return self.mappings.value(self.body, key)

    def defined(self) -> bool:
        return any(self.value(key) is not None for key in DEFINING)


def services(text: str) -> list:
    """
    Args:
        text: Content of a YAML file, a template's Jinja masked.

    Returns:
        Each Service below a top-level `services` mapping; none where the
        text is no valid YAML or holds no such mapping.
    """
    if SERVICES_KEY.search(text) is None:
        return []
    try:
        roots = list(yaml.compose_all(text, Loader=YAML_LOADER))
    except (yaml.YAMLError, RecursionError):
        return []
    found = []
    for root in roots:
        mappings = Mappings()
        named = {}
        for entries in mappings.layers(mappings.value(root, SERVICES)):
            named = {**entries, **named}
        found += [Service(name, key.start_mark.line + 1, body, mappings) for name, (key, body) in named.items() if name != MERGE_KEY]
    return found


def host_network_builds(text: str) -> list:
    """
    Args:
        text: As for services().

    Returns:
        The line of each `network: host` in the build of a service.
    """
    networks = [service.mappings.value(service.value("build"), "network") for service in services(text)]
    return sorted({node.start_mark.line + 1 for node in networks if scalar(node) == "host"})


def bind_sources(text: str) -> list:
    """
    Args:
        text: As for services().

    Returns:
        (line, source) per bind mount of a service as the file writes it.
        The source of the short syntax counts only where it starts with a
        dot, since any other relative name there is a named volume.
    """
    volumes = {id(node): (node, service.mappings) for service in services(text) if (node := service.value("volumes")) is not None}
    found = {}
    for node, mappings in volumes.values():
        for entry in sequence_items(node):
            source = mount_source(entry, mappings)
            found.update({} if source is None else {(source.start_mark.line + 1, bind_path(source, entry)): None})
    return [(row, path) for row, path in found if path]


def mount_source(entry, mappings: Mappings):
    if isinstance(entry, yaml.ScalarNode):
        return entry
    source = mappings.value(entry, "source") or mappings.value(entry, "src")
    return source if scalar(mappings.value(entry, "type")) == "bind" and isinstance(source, yaml.ScalarNode) else None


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
