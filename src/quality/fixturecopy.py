import hashlib
from json.decoder import scanstring
from pathlib import PurePosixPath

import yaml

from quality.gate import code_hit
from quality.kinds import TEMPLATE_KIND, KindMap
from quality.limit.board import BOARD
from quality.ruledata import FIXTURE_COPY, RuleData
from quality.uniqueyaml import YAML_LOADER, roots_of

TEST_SEGMENTS = frozenset({"tests", "test", "__tests__"})
SHORTEST_COPY_BREAKS = 2
JSON_KIND = "json"
YAML_KIND = "yaml"
QUOTE = '"'
WHOLE_FILE_LINE = 1


def fixture_copies(data: RuleData, snapshot, changed: set | None) -> list:
    """
    Args:
        data: Rule data of the run.
        snapshot: Snapshot of a whole tree or index.
        changed: Paths of which a reported pair needs one, its test-data file
            or its static file, or None to report every pair.

    Returns:
        One finding per test-data file, and per string value of its JSON or
        YAML, equal to a static file of at least three lines once both are
        trimmed of whitespace at both ends; at the line of the value, a whole
        file at its first line, its message the copied static file. None
        when --rule leaves this check out.
    """
    rule = data.runner_rule(FIXTURE_COPY)
    if not data.runs(rule):
        return []
    with BOARD.rule(rule.id):
        return copies_of(rule, data.kinds, snapshot, changed)


def copies_of(rule, kind_map: KindMap, snapshot, changed: set | None) -> list:
    fixtures, statics = test_and_static_files(snapshot, kind_map)
    digests = static_digests(snapshot, hashed_statics(fixtures, statics, changed))
    if not digests:
        return []
    return [
        code_hit(rule, path, line, copied_path(changed, path, digests[digest]), snapshot)
        for path in fixtures
        for line, digest in fixture_values(snapshot, path)
        if digest in digests and counted(changed, path, digests[digest])
    ]


def copy_note(hit) -> str:
    return f"{hit.rule.id}: {hit.path}:{hit.line} copies {hit.message}"


def test_and_static_files(snapshot, kind_map: KindMap) -> tuple:
    """
    Args:
        snapshot: Snapshot of a whole tree or index.
        kind_map: File kind classification.

    Returns:
        The test-data files, below a TEST_SEGMENTS folder and of no code
        kind, and the static files, below none and without a template
        suffix; symlinks are neither.
    """
    fixtures = []
    statics = []
    code = frozenset(kind_map.code)
    for path in snapshot.paths():
        if path in snapshot.links:
            continue
        posix = PurePosixPath(path)
        tested = not TEST_SEGMENTS.isdisjoint(posix.parts[:-1])
        if tested and code.isdisjoint(snapshot.kinds_of(path)):
            fixtures.append(path)
        elif not tested and posix.suffix.lower() not in kind_map.known[TEMPLATE_KIND]:
            statics.append(path)
    return fixtures, statics


def hashed_statics(fixtures: list, statics: list, changed: set | None) -> list:
    """
    Args:
        fixtures: Test-data files.
        statics: Static files.
        changed: See fixture_copies().

    Returns:
        Every static file while a test-data file may pair with any, else
        only the changed static files.
    """
    if changed is None or not changed.isdisjoint(fixtures):
        return statics
    return [path for path in statics if path in changed]


def counted(changed: set | None, fixture: str, copied: list) -> bool:
    return changed is None or fixture in changed or not changed.isdisjoint(copied)


def copied_path(changed: set | None, fixture: str, copied: list) -> str:
    """
    Args:
        changed: See fixture_copies().
        fixture: A test-data file counted() accepted.
        copied: Static files holding its value, in path order.

    Returns:
        The first of them, or the first changed one when only the static
        side of the pair changed.
    """
    if changed is None or fixture in changed:
        return copied[0]
    return next(path for path in copied if path in changed)


def trimmed(data: bytes) -> str | None:
    try:
        return normalised(data.decode("utf-8-sig"))
    except UnicodeDecodeError:
        return None


def normalised(text: str) -> str:
    return text.replace("\r\n", "\n").strip()


def long_enough(text: str) -> bool:
    return text.count("\n") >= SHORTEST_COPY_BREAKS


def digest_of(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def static_digests(snapshot, paths: list) -> dict:
    """
    Args:
        snapshot: Snapshot holding the files.
        paths: Static files to hash.

    Returns:
        Per digest of a trimmed UTF-8 file of at least three lines the
        files holding it, in path order.
    """
    snapshot.export(paths)
    found = {}
    for path in paths:
        text = trimmed(snapshot.data(path))
        if text is not None and long_enough(text):
            found.setdefault(digest_of(text), []).append(path)
    return found


def fixture_values(snapshot, path: str) -> list:
    """
    Args:
        snapshot: Snapshot holding the file.
        path: A test-data file.

    Returns:
        (line, digest) for the trimmed file and for each trimmed string
        value of its JSON or YAML, those of fewer than three lines left out.
    """
    data = snapshot.data(path)
    whole = trimmed(data)
    if whole is None:
        return []
    kinds = snapshot.kinds_of(path)
    values = [(WHOLE_FILE_LINE, whole)]
    if JSON_KIND in kinds:
        values += json_strings(data.decode("utf-8-sig"))
    elif YAML_KIND in kinds:
        values += yaml_strings(data)
    texts = ((line, normalised(text)) for line, text in values)
    return list(dict.fromkeys((line, digest_of(text)) for line, text in texts if long_enough(text)))


def json_strings(text: str) -> list:
    """
    Args:
        text: Content of a JSON file.

    Returns:
        (line, value) per string, keys included, up to the first string
        that does not decode.
    """
    found = []
    line = 1
    start = 0
    index = text.find(QUOTE)
    while index != -1:
        try:
            value, end = scanstring(text, index + 1)
        except ValueError:
            return found
        line += text.count("\n", start, index)
        start = index
        found.append((line, value))
        index = text.find(QUOTE, end)
    return found


def yaml_strings(data: bytes) -> list:
    """
    Args:
        data: Content of a YAML file.

    Returns:
        (line, value) per scalar of every document, each node once; none
        for content that is not YAML.
    """
    try:
        stack = roots_of(data, YAML_LOADER)
    except yaml.YAMLError:
        return []
    found = []
    seen = set()
    while stack:
        node = stack.pop()
        if node is None or id(node) in seen:
            continue
        seen.add(id(node))
        if isinstance(node, yaml.ScalarNode):
            found.append((node.start_mark.line + 1, node.value))
        elif isinstance(node, yaml.SequenceNode):
            stack.extend(node.value)
        elif isinstance(node, yaml.MappingNode):
            stack.extend(item for pair in node.value for item in pair)
    return found
