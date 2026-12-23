import re
from dataclasses import dataclass
from functools import partial

import yaml

from quality import QualityError
from quality.declared import pinfile

DOCKERFILE = "dockerfile"
COMPOSE = "compose"
CONTAINER = "workflow-container"
USES = "workflow-uses"
DECLARED = "declared"
UPDATED = "declared-updated"
DOCKERFILE_KIND = "dockerfile"
WORKFLOW_KIND = "workflow"
SCRATCH = "scratch"
TEMPLATED = re.compile(r"[${}]")
LOCAL = "./"
DOCKER_SCHEME = "docker://"
NULL_TAG = "tag:yaml.org,2002:null"
FROM = re.compile(r"^[ \t]*FROM[ \t]+(?:--\S+[ \t]+)*(?P<ref>\S+)", re.IGNORECASE)
STAGE = re.compile(r"[ \t]AS[ \t]+(?P<stage>\S+)\s*$", re.IGNORECASE)
HEREDOC = re.compile(r"(?<!\S)\d*<<(?P<dash>-?)(?P<quote>[\"']?)(?P<word>[^\s<\"']+)(?P=quote)(?!\S)")
HEREDOC_INSTRUCTION = re.compile(r"^\s*(?:ONBUILD\s+)?(?:RUN|COPY|ADD)(?:\s|$)", re.IGNORECASE)
MERGE_TAG = "tag:yaml.org,2002:merge"
COMMENT = re.compile(r"^\s*#")
CONTINUED = re.compile(r"\\\s*$")
COMPOSE_NAME = re.compile(r"(?:docker-)?compose(?:\.[^/]+)?\.ya?ml", re.IGNORECASE)
WORKFLOW_KEYS = {
    ("jobs", None, "container"): CONTAINER,
    ("jobs", None, "container", "image"): CONTAINER,
    ("jobs", None, "uses"): USES,
    ("jobs", None, "steps", None, "uses"): USES,
}
COMPOSE_KEYS = {("services", None, "image"): COMPOSE}


@dataclass(frozen=True)
class Pin:
    """
    Args:
        path: File holding the pin, relative to the repository root.
        line: Line of the pinned value.
        origin: dockerfile, compose, workflow-container, workflow-uses,
            declared for a key .quality/pins.yml names, or declared-updated
            with a key of the source's `updater` beside it.
        name: The image or action, or None for a declared version alone.
        version: Its tag or ref, or None when the reference names none.
        digest: The digest after an image's `@`, or None.
        waived: True when the waiver marker of .quality/pins.yml sits on the
            pin's line or on the nearest non-blank line above it.
    """

    path: str
    line: int
    origin: str
    name: str | None
    version: str | None
    digest: str | None
    waived: bool


@dataclass(frozen=True)
class Scanned:
    """
    Args:
        path: File relative to the repository root.
        original: Its decoded text.
        masked: The text its parsers read, Jinja masked in a template.
        lines: The original text split at LF.
        waiver: The declared waiver marker, or None.
    """

    path: str
    original: str
    masked: str
    lines: list
    waiver: re.Pattern | None

    def literal(self, start: int, end: int) -> bool:
        """
        Args:
            start: Offset of a value in the text.
            end: Offset just past it.

        Returns:
            True when masking touched neither the value nor a character
            next to it, so no Jinja tag builds any part of it.
        """
        low = max(start - 1, 0)
        return self.original[low : end + 1] == self.masked[low : end + 1]

    def waived(self, row: int) -> bool:
        if self.waiver is None:
            return False
        above = next((text for text in reversed(self.lines[: row - 1]) if text.strip()), "")
        return bool(self.waiver.search(self.lines[row - 1]) or self.waiver.search(above))

    def pin(self, row: int, origin: str, parts: tuple) -> Pin:
        return Pin(self.path, row, origin, *parts, self.waived(row))


def image_parts(reference: str) -> tuple:
    """
    Args:
        reference: An image reference such as `registry.example:443/app:1.2@sha256:...`.

    Returns:
        (name, tag or None, digest or None).
    """
    name, _, digest = reference.partition("@")
    colon = name.rfind(":")
    if colon > name.rfind("/"):
        return name[:colon], name[colon + 1 :] or None, digest or None
    return name, None, digest or None


def uses_parts(value: str) -> tuple | None:
    """
    Args:
        value: A workflow `uses:` value.

    Returns:
        (action, ref or None, None), the image_parts of a `docker://`
        reference, or None for a local `./` path, which pins nothing.
    """
    if value.startswith(LOCAL):
        return None
    if value.startswith(DOCKER_SCHEME):
        return image_parts(value.removeprefix(DOCKER_SCHEME))
    name, _, ref = value.partition("@")
    return name, ref or None, None


def dockerfile_pins(scanned: Scanned) -> list:
    """
    Args:
        scanned: A Dockerfile or Containerfile, a template's Jinja masked.

    Returns:
        One pin per FROM whose image is literal: no build argument, no
        earlier stage, not scratch, and no Jinja tag inside or next to it.
        Heredoc bodies are file content, never instructions.
    """
    stages = {SCRATCH}
    found = []
    for located in instructions(scanned.masked):
        found += from_pins(scanned, located, stages)
    return found


def instructions(masked: str) -> list:
    """
    Args:
        masked: Text of a Dockerfile.

    Returns:
        (row of its first line, text, offset of its first character) per
        instruction. Lines a trailing backslash continues form one text in
        which that backslash, the line break and comment lines inside the
        instruction are blanked, so every character keeps its offset.
        Comment lines outside an instruction and heredoc bodies are left out.
    """
    found = []
    bodies = []
    pending = None
    offset = 0
    for row, line in enumerate(masked.split("\n"), start=1):
        bodies, pending, done = next_line(bodies, pending, (row, line, offset))
        found += done
        offset += len(line) + 1
    return found + ([] if pending is None else [pending])


def next_line(bodies: list, pending: tuple | None, located: tuple) -> tuple:
    """
    Args:
        bodies: (delimiter, tab-stripping) of the heredocs still open, the
            next one first.
        pending: (row, text, offset) of an instruction a backslash continues,
            or None.
        located: (row, line, offset of the line in the text).

    Returns:
        (bodies, pending, finished instructions) after the line.
    """
    row, line, offset = located
    if bodies:
        return (bodies[1:] if closes(line, *bodies[0]) else bodies), pending, []
    if COMMENT.match(line):
        blanked = None if pending is None else (pending[0], pending[1] + " " * (len(line) + 1), pending[2])
        return bodies, blanked, []
    first, text, start = (row, "", offset) if pending is None else pending
    tail = CONTINUED.search(line)
    if tail is not None:
        return bodies, (first, text + line[: tail.start()] + " " * (len(tail.group()) + 1), start), []
    text += line
    return heredocs(text), None, [(first, text, start)]


def heredocs(text: str) -> list:
    """
    Args:
        text: One whole instruction.

    Returns:
        (delimiter, tab-stripping) of the heredocs it opens, in order,
        tab-stripping true for `<<-`. Only RUN, COPY and ADD take heredocs,
        also under ONBUILD; `<<EOF` in any other instruction is text.
    """
    if HEREDOC_INSTRUCTION.match(text) is None:
        return []
    return [(match["word"], match["dash"] == "-") for match in HEREDOC.finditer(text)]


def closes(line: str, delimiter: str, strip_tabs: bool) -> bool:
    """
    Args:
        line: A line inside a heredoc body.
        delimiter: The heredoc's delimiter.
        strip_tabs: Whether the heredoc opened with `<<-`.

    Returns:
        Whether the line ends the body: the delimiter exactly, after leading
        tabs only for `<<-` and a CRLF line end's carriage return; an
        indented delimiter is body text.
    """
    text = line.removesuffix("\r")
    return (text.lstrip("\t") if strip_tabs else text) == delimiter


def from_pins(scanned: Scanned, located: tuple, stages: set) -> list:
    """
    Args:
        scanned: The Dockerfile.
        located: (row, masked instruction, offset of the instruction in the
            text), as instructions() returns it.
        stages: Stage names seen so far; a FROM's `AS` alias joins them.

    Returns:
        The pin of the line's FROM image, or nothing. A FROM whose image
        masking blanked still names its stage.
    """
    row, line, offset = located
    match = FROM.match(line)
    stage = None if match is None else STAGE.search(line)
    image = match is not None and (stage is None or stage.start() >= match.end("ref"))
    found = [scanned.pin(row, DOCKERFILE, image_parts(match["ref"]))] if image and usable(scanned, match, offset, stages) else []
    if stage is not None:
        stages.add(stage["stage"].lower())
    return found


def usable(scanned: Scanned, match: re.Match, offset: int, stages: set) -> bool:
    reference = match["ref"]
    start = offset + match.start("ref")
    return plain(reference) and reference.lower() not in stages and scanned.literal(start, start + len(reference))


def children(node) -> list:
    if isinstance(node, yaml.MappingNode):
        return list(entries(node, set()).items())
    if isinstance(node, yaml.SequenceNode):
        return list(enumerate(node.value))
    return []


def entries(node: yaml.MappingNode, merged: set) -> dict:
    """
    Args:
        node: A composed YAML mapping node.
        merged: Ids of the mappings already expanded into the result. A
            merge cycle, or a mapping merged twice, adds nothing again,
            since its keys are already there.

    Returns:
        Key to value node of the mapping's effective entries by YAML merge
        precedence: its own keys win over merged ones, and of the mappings
        a `<<` key names, singly or as a sequence, the earlier one wins.
    """
    merged.add(id(node))
    own = {key.value: value for key, value in node.value if isinstance(key, yaml.ScalarNode) and key.tag != MERGE_TAG}
    inherited = {}
    for source in merge_sources(node):
        if id(source) not in merged:
            inherited = entries(source, merged) | inherited
    return inherited | own


def merge_sources(node: yaml.MappingNode) -> list:
    found = []
    for key, value in node.value:
        if isinstance(key, yaml.ScalarNode) and key.tag == MERGE_TAG:
            found += value.value if isinstance(value, yaml.SequenceNode) else [value]
    return [source for source in found if isinstance(source, yaml.MappingNode)]


def context(keys: tuple, patterns: tuple) -> frozenset:
    """
    Args:
        keys: Mapping keys and sequence indexes leading to a node.
        patterns: Key paths, None matching any key or index.

    Returns:
        The prefixes of the patterns the keys can still lead into; empty
        where no pattern applies.
    """
    return frozenset(
        pattern[: len(keys)]
        for pattern in patterns
        if len(keys) <= len(pattern) and all(want is None or want == have for want, have in zip(pattern, keys, strict=False))
    )


def walked(node, keys: tuple, patterns: tuple, seen: set) -> list:
    """
    Args:
        node: A composed YAML node.
        keys: Mapping keys and sequence indexes leading to it.
        patterns: Key paths the caller matches; an aliased node is walked
            again under each pattern prefix it is reached by.
        seen: (id, context) pairs already walked. The contexts are finite,
            so an alias cycle or alias bomb is walked a bounded number of
            times.

    Returns:
        (keys, node) for the node and every node below it, a mapping's
        entries resolved through its merge keys as entries() does.
    """
    visit = (id(node), context(keys, patterns))
    if visit in seen:
        return []
    seen.add(visit)
    found = [(keys, node)]
    for key, child in children(node):
        found += walked(child, (*keys, key), patterns, seen)
    return found


def yaml_nodes(scanned: Scanned, patterns: tuple) -> list:
    """
    Args:
        scanned: A YAML file, a template's Jinja masked.
        patterns: Key paths the caller matches, as walked() takes them.

    Returns:
        walked() of every document; nothing for text no YAML parser reads,
        which the syntax rules report.

    Raises:
        QualityError: The file nests too deep to parse.
    """
    seen = set()
    try:
        documents = list(yaml.compose_all(scanned.masked, Loader=yaml.SafeLoader))
        return [found for document in documents for found in walked(document, (), patterns, seen)]
    except yaml.YAMLError:
        return []
    except RecursionError:
        raise QualityError(f"{scanned.path} nests too deep to parse") from None


def matches(keys: tuple, pattern: tuple) -> bool:
    return len(keys) == len(pattern) and all(want is None or want == have for want, have in zip(pattern, keys, strict=True))


def scalar_value(scanned: Scanned, node) -> str | None:
    """
    Args:
        scanned: The file the node is from.
        node: A composed YAML node.

    Returns:
        The node's text as written, `3.10` staying `3.10`, or None for a
        node that is no scalar, null, empty, a variable or built by Jinja,
        as Ansible files hold it without a template suffix.
    """
    if not isinstance(node, yaml.ScalarNode) or node.tag == NULL_TAG:
        return None
    value = node.value.strip()
    return value if plain(value) and scanned.literal(node.start_mark.index, node.end_mark.index) else None


def plain(value: str) -> bool:
    return bool(value) and TEMPLATED.search(value) is None


def keyed_pins(patterns: dict, scanned: Scanned) -> list:
    """
    Args:
        patterns: Key paths, None matching any key or index, to the origin
            of the pin their scalar holds.
        scanned: A YAML file.

    Returns:
        One pin per literal value under such a key path.
    """
    found = []
    for keys, node in yaml_nodes(scanned, tuple(patterns)):
        origin = next((origin for pattern, origin in patterns.items() if matches(keys, pattern)), None)
        value = None if origin is None else scalar_value(scanned, node)
        parts = None if value is None else (uses_parts(value) if origin == USES else image_parts(value))
        if parts is not None:
            found.append(scanned.pin(node.start_mark.line + 1, origin, parts))
    return found


def declared_pins(sources: list, scanned: Scanned) -> list:
    held = [dict(children(node)) for _keys, node in yaml_nodes(scanned, ()) if isinstance(node, yaml.MappingNode)]
    found = [declared_pin(source, scanned, values) for values in held for source in sources]
    return [pin for pin in found if pin is not None]


def declared_pin(source: pinfile.Source, scanned: Scanned, values: dict) -> Pin | None:
    """
    Args:
        source: A source of .quality/pins.yml.
        scanned: A file it names.
        values: Key to value node of one mapping of that file.

    Returns:
        The pin on the version's line, a version key before a tag in the
        image, or None when the mapping holds neither key, a value is no
        literal, or the source's version key is missing and so is a tag.
    """
    present = [key for key in (source.image, source.version) if key in values]
    literal = {key: scalar_value(scanned, values[key]) for key in present}
    if not present or None in literal.values():
        return None
    image = literal.get(source.image)
    version = literal.get(source.version)
    name, tag, digest = (None, None, None) if image is None else image_parts(image)
    if source.version is not None and (version, tag, digest) == (None, None, None):
        return None
    anchor = values[source.version if source.version in values else source.image]
    origin = DECLARED if values.keys().isdisjoint(source.updater) else UPDATED
    return scanned.pin(anchor.start_mark.line + 1, origin, (name, tag if version is None else version, digest))


def finders(snapshot, path: str, sources: tuple) -> list:
    """
    Args:
        snapshot: Snapshot holding the file.
        path: One of its paths.
        sources: The sources .quality/pins.yml declares.

    Returns:
        The pin finders the file needs, given its Scanned: none for a link
        or an unread file.
    """
    if path not in snapshot.files or path in snapshot.links:
        return []
    kinds = snapshot.kinds_of(path)
    found = [dockerfile_pins] if DOCKERFILE_KIND in kinds else []
    if WORKFLOW_KIND in kinds:
        found.append(partial(keyed_pins, WORKFLOW_KEYS))
    if COMPOSE_NAME.fullmatch(snapshot.kind_map.layers(path)[-1].name):
        found.append(partial(keyed_pins, COMPOSE_KEYS))
    naming = [source for source in sources if source.files.match_file(path)]
    return [*found, partial(declared_pins, naming)] if naming else found


def scanned_file(snapshot, path: str, waiver: re.Pattern | None) -> Scanned | None:
    data = snapshot.text(path)
    if data is None:
        return None
    original = data.decode("utf-8", "replace")
    return Scanned(path, original, snapshot.kind_map.parser_text(path, original), original.split("\n"), waiver)


def discover(snapshot, paths: list) -> list:
    """
    Args:
        snapshot: Snapshot holding the files and, on its side, the
            optional .quality/pins.yml.
        paths: Files to look for pins in.

    Returns:
        Every pin, by path and line: built in, each Dockerfile FROM, compose
        `services.*.image`, workflow `jobs.*.container` and job or step
        `uses:`; with .quality/pins.yml also each mapping holding a key a
        source declares, in the files it names, and every pin marked waived
        where its marker sits.

    Raises:
        QualityError: .quality/pins.yml is malformed, or a YAML file nests
            too deep to parse.
    """
    declared = pinfile.read(snapshot)
    waiver = None if declared is None else declared.waiver
    sources = () if declared is None else declared.sources
    found = []
    for path in paths:
        wanted = finders(snapshot, path, sources)
        scanned = scanned_file(snapshot, path, waiver) if wanted else None
        if scanned is not None:
            found += [pin for find in wanted for pin in find(scanned)]
    return sorted(dict.fromkeys(found), key=lambda pin: (pin.path, pin.line))
