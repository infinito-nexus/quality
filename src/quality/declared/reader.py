import codecs
import contextlib
import re

import yaml

from quality import QualityError
from quality.repo import IGNORE_FILE
from quality.uniqueyaml import (
    MERGE_LOADERS,
    MERGE_TAG,
    NUMBER_TAGS,
    UNTAKEN,
    YAML_LOADER,
    UniqueKeyLoader,
    by_either,
    merge_sources,
)
from quality.yamltree import DEEPEST, TOO_DEEP, TooLarge, below, upwards

FILE_BYTES = 524_288
FILE_VALUES = 2_000
WAIVER_VALUES = 20_000
MAP_ENTRIES = 512
KEY_CHARACTERS = 1_024
DIRECTIVES = 10
DIRECTIVE = re.compile("(?:^\ufeff?|[\r\n\x85\u2028\u2029])%")
OPENING = (yaml.FlowSequenceStartToken, yaml.FlowMappingStartToken)
CLOSING = (yaml.FlowSequenceEndToken, yaml.FlowMappingEndToken)
SCALAR_TAGS = (*NUMBER_TAGS, *(f"tag:yaml.org,2002:{kind}" for kind in ("null", "bool", "binary", "timestamp", "str")))
HALVES = re.compile("[\ud800-\udfff]")
UNWRITABLE = r'a text holds a NUL character ("\0") or half of an escaped character such as "\ud83d"'


class Unfit(yaml.constructor.ConstructorError):
    """
    Args:
        node: The YAML node or event that breaks a bound of the settings
            files.
        problem: What is wrong with it.
    """

    def __init__(self, node, problem: str):
        super().__init__(None, None, problem)
        self.line = node.start_mark.line + 1


def loaded(data: bytes, path: str, repeats: bool):
    """
    Args:
        data: Content of a settings file of the checked repository.
        path: Its path, for the error.
        repeats: True lets a repeated key hold its last value.

    Returns:
        The loaded document, None for an empty one.

    Raises:
        QualityError: See read().
        yaml.YAMLError: See read().
    """
    return read(data, path, repeats, built)


def built(loader, root):
    return None if root is None else loader.construct_document(root)


def read(data: bytes, path: str, repeats: bool, take):
    """
    Args:
        data: Content of a settings file of the checked repository.
        path: Its path, for the error and the values it may hold.
        repeats: True lets a repeated key hold its last value.
        take: Given the loader and the root node, None for an empty file.

    Returns:
        What take returns.

    Raises:
        QualityError: The file is larger than FILE_BYTES, holds more than
            DIRECTIVES of them or breaks a bound of check().
        yaml.YAMLError: It is no valid YAML; the caller words the error.
    """
    if len(data) > FILE_BYTES:
        raise QualityError(f"{path} holds more than {FILE_BYTES} bytes, the most a settings file may hold")
    if overdirected(data):
        raise QualityError(f"{path} holds more than {DIRECTIVES} YAML directives, lines that start with %, the most a settings file may hold")
    most = WAIVER_VALUES if path == IGNORE_FILE else FILE_VALUES
    try:
        problem = surplus(data, most)
        if problem is not None:
            raise problem
        return by_either(lambda text, loader: taken(loader(text), most, take), data, MERGE_LOADERS if repeats else (UniqueKeyLoader,))
    except Unfit as error:
        raise QualityError(f"{path} line {error.line}: {error}") from None


def overdirected(data: bytes) -> bool:
    """
    Args:
        data: Content of a settings file.

    Returns:
        Whether libyaml meets more than DIRECTIVES of them in it. Only a file
        with more lines that start with `%` is scanned for them, since a
        text may hold such lines too.

    Raises:
        TooLarge: The brackets before the last of them nest more than
            DEEPEST levels, where libyaml's scan slows down with each.
    """
    marked = data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
    if len(DIRECTIVE.findall(data.decode("utf-16" if marked else "utf-8", "replace"))) <= DIRECTIVES:
        return False
    found = level = 0
    with contextlib.suppress(yaml.YAMLError, *UNTAKEN):
        for token in yaml.scan(data, Loader=YAML_LOADER):
            found += isinstance(token, yaml.DirectiveToken)
            level = max(level + isinstance(token, OPENING) - isinstance(token, CLOSING), 0)
            if found > DIRECTIVES or level > DEEPEST:
                break
    if level > DEEPEST:
        raise TooLarge(TOO_DEEP)
    return found > DIRECTIVES


def surplus(data: bytes, most: int) -> Unfit | None:
    """
    Args:
        data: Content of a settings file.
        most: The values it may hold.

    Returns:
        What is wrong with the first value past a bound, None without one or
        where no reader takes the text. No value after it is read, since the
        reader for what libyaml refuses is slow, and none is kept, since a
        short tag can stand for a long one.
    """
    for loader in (YAML_LOADER, yaml.SafeLoader):
        with contextlib.suppress(yaml.YAMLError, *UNTAKEN):
            return first_surplus(yaml.parse(data, Loader=loader), most)
    return None


def first_surplus(events, most: int) -> Unfit | None:
    values = characters = 0
    for event in events:
        if isinstance(event, yaml.NodeEvent):
            values += 1
            characters += 0 if isinstance(event, yaml.AliasEvent) else len(event.tag or "")
            if values > most:
                return too_many(event, most)
            if characters > FILE_BYTES:
                return too_long(event)
    return None


def taken(loader, most: int, take):
    try:
        root = loader.get_single_node()
        if root is not None:
            check(root, most)
        return take(loader, root)
    finally:
        loader.dispose()


def check(root, most: int) -> None:
    """
    Args:
        root: The root node of a settings file, before anything is built from
            it.
        most: The values the file may hold.

    Raises:
        Unfit: It holds more of them or more than FILE_BYTES characters,
            each alias counted as all it names, or see check_text() and
            keys_of().
        yaml.YAMLError: See upwards().
    """
    values, characters, keys = {}, {}, {}
    for node in upwards([root]):
        values[id(node)] = 1 + sum(values[id(child)] for child in below(node))
        if values[id(node)] > most:
            raise too_many(node, most)
        own = len(node.value) if isinstance(node, yaml.ScalarNode) else 0
        characters[id(node)] = own + sum(characters[id(child)] for child in below(node))
        if characters[id(node)] > FILE_BYTES:
            raise too_long(node)
        if isinstance(node, yaml.ScalarNode):
            check_text(node)
        if isinstance(node, yaml.MappingNode):
            keys[id(node)] = keys_of(node, keys)


def too_many(node, most: int) -> Unfit:
    return Unfit(node, f"the file holds more than {most} keys and values, each alias counted as all it names")


def too_long(node) -> Unfit:
    return Unfit(node, f"the file holds more than {FILE_BYTES} characters, each alias counted as all it names")


def check_text(node) -> None:
    """
    Args:
        node: A YAML scalar node. A character its text holds as two escaped
            halves, as JSON writes it, is put together in place.

    Raises:
        Unfit: It is a number of more than KEY_CHARACTERS characters, or a
            text that no file name, command or report can hold.
    """
    if node.tag in NUMBER_TAGS:
        check_length(node, "number")
    if HALVES.search(node.value):
        node.value = whole(node)
    if "\0" in node.value:
        raise Unfit(node, UNWRITABLE)


def whole(node) -> str:
    try:
        return node.value.encode("utf-16", "surrogatepass").decode("utf-16")
    except UnicodeDecodeError:
        raise Unfit(node, UNWRITABLE) from None


def check_length(node, name: str) -> None:
    if len(node.value) > KEY_CHARACTERS:
        raise Unfit(node, f"a {name} of {len(node.value)} characters is longer than the {KEY_CHARACTERS} a settings file may hold")


def keys_of(node, keys: dict) -> set:
    """
    Args:
        node: A YAML mapping node.
        keys: Id of each mapping node below it to its keys.

    Returns:
        Its keys as written, those its merge keys bring in included.

    Raises:
        Unfit: They are more than MAP_ENTRIES, one is longer than
            KEY_CHARACTERS, or the node carries the tag of a text or a
            number: PyYAML then builds one from its key `=`, which
            check_text() has not judged as such.
    """
    if node.tag in SCALAR_TAGS:
        raise Unfit(node, f"a mapping carries the tag !!{node.tag.rpartition(':')[2]}, which only a text or a number may")
    found = set()
    for key, _value in node.value:
        if isinstance(key, yaml.ScalarNode):
            check_length(key, "key")
        if key.tag != MERGE_TAG:
            found.add((key.tag, key.value) if isinstance(key, yaml.ScalarNode) else id(key))
    found = found.union(*(keys[id(source)] for source in merge_sources(node)))
    if len(found) > MAP_ENTRIES:
        raise Unfit(node, f"a mapping holds {len(found)} entries, merged ones included, more than the {MAP_ENTRIES} it may hold")
    return found
