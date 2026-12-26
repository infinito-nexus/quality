import contextlib
import re
from collections import Counter
from collections.abc import Hashable

import yaml

from quality import QualityError
from quality.yamltree import height

MERGE_TAG = "tag:yaml.org,2002:merge"
VALUE_TAG = "tag:yaml.org,2002:value"
TEXT_TAG = "tag:yaml.org,2002:str"
MERGED_PAIRS = 1_000_000
NUMBER_TAGS = ("tag:yaml.org,2002:int", "tag:yaml.org,2002:float")
BASE_60 = ":"
BASE_60_CHARACTERS = 1_000
UNTAKEN = (ValueError, OverflowError)
YAML_LOADER = yaml.CSafeLoader if yaml.__with_libyaml__ else yaml.SafeLoader
DEEPEST = 100
INDICATORS = re.compile(rb"[\0 ?:-]+")


class TooDeep(yaml.YAMLError):
    pass


def too_deep(data) -> bool:
    """
    Args:
        data: YAML text or bytes.

    Returns:
        Whether it nests more than DEEPEST levels. A bracket opens at
        most two levels and so does a column of indentation, so most
        files need no parser; the events of the others are counted,
        which takes no stack. libyaml refuses some text that PyYAML
        reads, so the slower reader counts what the fast one refuses.
    """
    raw = data.encode("utf-8", "surrogatepass") if isinstance(data, str) else data
    column = max(map(len, INDICATORS.findall(raw)), default=0)
    if 2 * (raw.count(b"[") + raw.count(b"{") + column + 1) <= DEEPEST:
        return False
    for loader in (YAML_LOADER, yaml.SafeLoader):
        with contextlib.suppress(yaml.YAMLError):
            return passes_deepest(data, loader)
    return False


def passes_deepest(data, loader: type) -> bool:
    level = 0
    for event in yaml.parse(data, Loader=loader):
        if isinstance(event, yaml.CollectionStartEvent):
            level += 1
            if level > DEEPEST:
                return True
        elif isinstance(event, yaml.CollectionEndEvent):
            level -= 1
    return False


def guarded(read, data):
    """
    Args:
        read: Takes the data and parses it.
        data: YAML text or bytes.

    Returns:
        What read returns.

    Raises:
        TooDeep: The text nests more than DEEPEST levels.
        yaml.YAMLError: It is no valid YAML or holds a value no reader
            takes, such as an impossible date or escape.
    """
    try:
        if too_deep(data):
            raise TooDeep(f"nests more than {DEEPEST} levels")
        return read(data)
    except RecursionError:
        raise TooDeep("nests deeper than Python follows") from None
    except UNTAKEN as error:
        raise yaml.YAMLError(f"no reader takes it: {type(error).__name__}") from error


def by_either(read, data, loaders: tuple):
    """
    Args:
        read: Takes a text and the PyYAML loader to read it with.
        data: YAML text or bytes.
        loaders: The loaders to ask, one after the other. Each of PyYAML's
            two readers takes text the other refuses: libyaml a tab behind a
            value, PyYAML one that starts a block text.

    Returns:
        What read returns with the first loader that takes the text.

    Raises:
        TooDeep: See guarded().
        yaml.constructor.ConstructorError: A loader takes the text, but no
            document can be built from it; no other one is asked.
        yaml.YAMLError: None takes it.
    """

    def taken(text):
        for loader in loaders[:-1]:
            try:
                return read(text, loader)
            except yaml.constructor.ConstructorError:
                raise
            except yaml.YAMLError:
                continue
        return read(text, loaders[-1])

    return guarded(taken, data)


def roots_of(data, *loaders: type) -> list:
    """
    Args:
        data: YAML text or bytes.
        loaders: The PyYAML loaders that compose it, as for by_either().

    Returns:
        The root node of each document.

    Raises:
        TooDeep: The text, or its nodes once each alias stands for what it
            names, nest more than DEEPEST levels.
        yaml.YAMLError: See by_either() and height().
    """
    roots = by_either(lambda text, loader: list(yaml.compose_all(text, Loader=loader)), data, loaders)
    anchor = "&" if isinstance(data, str) else b"&"
    if anchor in data and height(roots) > DEEPEST:
        raise TooDeep(f"aliases nest more than {DEEPEST} levels")
    return roots


def read_roots(data) -> list:
    """
    Args:
        data: YAML text or bytes.

    Returns:
        roots_of() PyYAML's own reader or else libyaml, so every text the
        syntax rules accept has its nodes.

    Raises:
        yaml.YAMLError: See roots_of().
    """
    return roots_of(data, yaml.SafeLoader, YAML_LOADER)


class Merges:
    def __init__(self, stream):
        """
        Args:
            stream: YAML text or bytes.
        """
        super().__init__(stream)
        self.flat = set()
        self.pairs = 0

    def construct_object(self, node, deep=False):
        """
        Args:
            node: A YAML node.
            deep: Construct nested values at once.

        Returns:
            Its value.

        Raises:
            yaml.constructor.ConstructorError: The text of a scalar is no
                value of its tag, such as `!!bool perhaps`.
        """
        try:
            return super().construct_object(node, deep=deep)
        except (LookupError, AttributeError):
            if not isinstance(node, yaml.ScalarNode):
                raise
            kind = node.tag.rpartition(":")[2]
            raise yaml.constructor.ConstructorError(None, None, f"the text in line {node.start_mark.line + 1} does not fit its tag !!{kind}", node.start_mark) from None

    def construct_scalar(self, node) -> str:
        text = super().construct_scalar(node)
        if node.tag in NUMBER_TAGS and BASE_60 in text and len(text) > BASE_60_CHARACTERS:
            raise yaml.constructor.ConstructorError(None, None, f"the number in line {node.start_mark.line + 1} is longer than {BASE_60_CHARACTERS} characters", node.start_mark)
        return text

    def flatten_mapping(self, node) -> None:
        """
        Args:
            node: A YAML mapping node, whose merge keys are resolved in
                place after those of the mappings they name. Each key they
                bring in keeps two pairs, the first for its place and the
                last for its value; PyYAML keeps all of them, twice as many
                with each line that merges the one before twice.

        Raises:
            yaml.constructor.ConstructorError: A merge key names no mapping,
                or see counted().
        """
        waiting = [(node, False)]
        while waiting:
            current, ready = waiting.pop()
            if ready:
                self.take_over(current)
            elif id(current) not in self.flat:
                self.flat.add(id(current))
                waiting.append((current, True))
                waiting += [(source, False) for source in self.counted(merged(current), current)]

    def counted(self, found: list, node) -> list:
        """
        Args:
            found: Mappings a merge key names, or pairs it brings in.
            node: The mapping that holds the key.

        Returns:
            The same list.

        Raises:
            yaml.constructor.ConstructorError: The merge keys read so far
                name and bring in more than MERGED_PAIRS of them.
        """
        self.pairs += len(found)
        if self.pairs > MERGED_PAIRS:
            raise yaml.constructor.ConstructorError(None, None, f"merge keys expand to more than {MERGED_PAIRS} pairs", node.start_mark)
        return found

    def take_over(self, node) -> None:
        inherited = []
        for source in merged(node):
            inherited += self.counted(own_pairs(source), node)
        first, last = {}, {}
        for position, (key, _value) in enumerate(inherited):
            written = (key.tag, key.value) if isinstance(key, yaml.ScalarNode) else id(key)
            first.setdefault(written, position)
            last[written] = position
        kept = {*first.values(), *last.values()}
        node.value = [*(pair for position, pair in enumerate(inherited) if position in kept), *own_pairs(node)]


class MergeLoader(Merges, yaml.SafeLoader):
    pass


class FastMergeLoader(Merges, YAML_LOADER):
    pass


MERGE_LOADERS = (MergeLoader, FastMergeLoader)


class UniqueKeyLoader(Merges, YAML_LOADER):
    def __init__(self, stream):
        """
        Args:
            stream: YAML text or bytes.
        """
        super().__init__(stream)
        self.checked = set()

    def construct_mapping(self, node, deep=False):
        """
        Args:
            node: A YAML mapping node.
            deep: Construct nested values at once.

        Returns:
            The mapping.

        Raises:
            yaml.constructor.ConstructorError: Two keys of the mapping, or of
                a mapping a merge key `<<` names, are equal; a merged key may
                still be overridden. Or the node is no mapping but carries
                the tag of one, such as `!!map [a]`.
        """
        if isinstance(node, yaml.MappingNode):
            self.check_unique(node)
        return super().construct_mapping(node, deep=deep)

    def check_unique(self, node) -> None:
        """
        Args:
            node: A YAML mapping node. Each node is checked once, before
                PyYAML flattens its merge keys into it in place: a flattened
                node holds inherited and overriding pairs side by side, which
                must not count as duplicates when another mapping merges it.
                Merged mappings never reach construct_mapping on their own,
                so they are checked here.

        Raises:
            yaml.constructor.ConstructorError: See construct_mapping().
        """
        waiting = [node]
        while waiting:
            current = waiting.pop()
            if id(current) not in self.checked:
                self.checked.add(id(current))
                self.refuse_repeated(current)
                waiting += reversed(self.counted(merge_sources(current), current))

    def refuse_repeated(self, node) -> None:
        keys = [self.construct_object(key, deep=True) for key, _value in node.value if key.tag != MERGE_TAG]
        counts = Counter(key for key in keys if isinstance(key, Hashable))
        repeated = [key for key, count in counts.items() if count > 1]
        if repeated:
            raise yaml.constructor.ConstructorError(None, None, f"found duplicate key {repeated[0]!r}", node.start_mark)


def own_pairs(node) -> list:
    """
    Args:
        node: A YAML mapping node.

    Returns:
        Its pairs but the merge keys, a `=` key read as text.
    """
    for key, _value in node.value:
        key.tag = TEXT_TAG if key.tag == VALUE_TAG else key.tag
    return [pair for pair in node.value if pair[0].tag != MERGE_TAG]


def merged(node) -> list:
    """
    Args:
        node: A YAML mapping node.

    Returns:
        The mappings its merge keys name, the one that wins last.

    Raises:
        yaml.constructor.ConstructorError: A merge key names something else.
    """
    found = []
    for key, value in node.value:
        if key.tag == MERGE_TAG:
            found += reversed(value.value) if isinstance(value, yaml.SequenceNode) else [value]
    for source in found:
        if not isinstance(source, yaml.MappingNode):
            raise yaml.constructor.ConstructorError("while constructing a mapping", node.start_mark, f"expected a mapping for merging, but found {source.id}", source.start_mark)
    return found


def merge_sources(node) -> list:
    """
    Args:
        node: A YAML mapping node.

    Returns:
        The mapping nodes its merge keys name, singly or as a sequence.
    """
    found = []
    for key, value in node.value:
        if key.tag == MERGE_TAG:
            found += value.value if isinstance(value, yaml.SequenceNode) else [value]
    return [source for source in found if isinstance(source, yaml.MappingNode)]


class Merged:
    """
    Args:
        path: The file whose mappings are read.

    Attributes:
        pairs: Pairs its merge keys brought into other mappings so far, and
            the mappings they named, a repeated one counted each time.
        known: Id of a node to the node and what keyed() returned for it, so
            a mapping is read once however many aliases name it.
    """

    def __init__(self, path: str):
        self.path = path
        self.pairs = 0
        self.known = {}

    def children(self, node) -> list:
        if isinstance(node, yaml.MappingNode):
            return list(self.entries(node).items())
        if isinstance(node, yaml.SequenceNode):
            return list(enumerate(node.value))
        return []

    def entries(self, node) -> dict:
        return {name: value for name, (_key, value) in self.keyed(node).items()}

    def value(self, node, name: str):
        """
        Args:
            node: A composed YAML node, or None.
            name: Text of a key.

        Returns:
            The value node the mapping holds under it, None without one.
        """
        found = self.keyed(node).get(name)
        return None if found is None else found[1]

    def keyed(self, node) -> dict:
        """
        Args:
            node: A composed YAML node, or None.

        Returns:
            Key text to key node and value node of a mapping's effective
            entries by YAML merge precedence: its own keys win over merged
            ones, and of the mappings a `<<` key names, singly or as a
            sequence, the earlier one wins. A merge cycle, or a mapping
            merged twice, adds nothing again. Empty for any other node.

        Raises:
            QualityError: The merge keys of the file bring in more than
                MERGED_PAIRS pairs.
        """
        if not isinstance(node, yaml.MappingNode):
            return {}
        if id(node) not in self.known:
            found = {}
            for own in reversed(self.layers(node)):
                found.update(own)
            self.known[id(node)] = (node, found)
        return self.known[id(node)][1]

    def layers(self, node: yaml.MappingNode) -> list:
        met, waiting, owned = set(), [node], []
        while waiting:
            source = waiting.pop()
            if id(source) not in met:
                met.add(id(source))
                sources = merge_sources(source)
                own = {key.value: (key, value) for key, value in source.value if isinstance(key, yaml.ScalarNode) and key.tag != MERGE_TAG}
                self.pairs += len(sources) + (len(own) if owned else 0)
                if self.pairs > MERGED_PAIRS:
                    raise QualityError(f"{self.path}: merge keys expand to more than {MERGED_PAIRS} pairs")
                owned.append(own)
                waiting += reversed(sources)
        return owned


def composed(text) -> list:
    """
    Args:
        text: YAML text or bytes.

    Returns:
        The root node of each document, none where read_roots() refuses the
        text.
    """
    try:
        return read_roots(text)
    except yaml.YAMLError:
        return []


def document(text):
    """
    Args:
        text: As for composed().

    Returns:
        The root node of the one document it holds, None for any other text.
    """
    roots = composed(text)
    return roots[0] if len(roots) == 1 else None


def load_yaml(data):
    """
    Args:
        data: YAML text or bytes, of which a repeated key may hold the last
            value.

    Returns:
        The loaded document.

    Raises:
        yaml.YAMLError: See by_either() and Merges.flatten_mapping().
    """
    return by_either(lambda text, loader: yaml.load(text, Loader=loader), data, MERGE_LOADERS)


def load_unique(data):
    """
    Args:
        data: YAML text or bytes.

    Returns:
        The loaded document.

    Raises:
        yaml.YAMLError: See guarded(), or a mapping at any level repeats a
            key.
    """
    return guarded(lambda text: yaml.load(text, Loader=UniqueKeyLoader), data)
