from collections import Counter
from collections.abc import Hashable

import yaml

from quality import QualityError

MERGE_TAG = "tag:yaml.org,2002:merge"
VALUE_TAG = "tag:yaml.org,2002:value"
TEXT_TAG = "tag:yaml.org,2002:str"
MERGED_PAIRS = 1_000_000
YAML_LOADER = yaml.CSafeLoader if yaml.__with_libyaml__ else yaml.SafeLoader


class Merges:
    """
    Gives a loader of PyYAML merge keys that keep two pairs per key, the
    first for its place and the last for its value, where PyYAML keeps every
    pair of every merged mapping, so their number doubles with each line that
    merges the one before twice.
    """

    def __init__(self, stream):
        """
        Args:
            stream: YAML text or bytes.
        """
        super().__init__(stream)
        self.flat = set()
        self.pairs = 0

    def flatten_mapping(self, node) -> None:
        """
        Args:
            node: A YAML mapping node, whose merge keys are resolved in
                place after those of the mappings they name.

        Raises:
            yaml.constructor.ConstructorError: A merge key names no mapping,
                or the merged mappings hold more than MERGED_PAIRS pairs.
        """
        waiting = [(node, False)]
        while waiting:
            current, ready = waiting.pop()
            if ready:
                self.take_over(current)
            elif id(current) not in self.flat:
                self.flat.add(id(current))
                waiting.append((current, True))
                waiting += [(source, False) for source in merged(current)]

    def take_over(self, node) -> None:
        inherited = []
        for source in merged(node):
            inherited += own_pairs(source)
            if self.pairs + len(inherited) > MERGED_PAIRS:
                raise yaml.constructor.ConstructorError(None, None, f"merge keys expand to more than {MERGED_PAIRS} pairs", node.start_mark)
        self.pairs += len(inherited)
        first, last = {}, {}
        for position, (key, _value) in enumerate(inherited):
            written = (key.tag, key.value) if isinstance(key, yaml.ScalarNode) else id(key)
            first.setdefault(written, position)
            last[written] = position
        kept = {*first.values(), *last.values()}
        node.value = [*(pair for position, pair in enumerate(inherited) if position in kept), *own_pairs(node)]


class MergeLoader(Merges, yaml.SafeLoader):
    pass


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
                still be overridden.
        """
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
                waiting += reversed(merge_sources(current))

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
        pairs: Pairs its merge keys brought into other mappings so far.
    """

    def __init__(self, path: str):
        self.path = path
        self.pairs = 0

    def children(self, node) -> list:
        if isinstance(node, yaml.MappingNode):
            return list(self.entries(node).items())
        if isinstance(node, yaml.SequenceNode):
            return list(enumerate(node.value))
        return []

    def entries(self, node: yaml.MappingNode) -> dict:
        """
        Args:
            node: A composed YAML mapping node.

        Returns:
            Key to value node of the mapping's effective entries by YAML merge
            precedence: its own keys win over merged ones, and of the mappings
            a `<<` key names, singly or as a sequence, the earlier one wins. A
            merge cycle, or a mapping merged twice, adds nothing again.

        Raises:
            QualityError: The merge keys of the file bring in more than
                MERGED_PAIRS pairs.
        """
        met, waiting, owned = set(), [node], []
        while waiting:
            source = waiting.pop()
            if id(source) not in met:
                met.add(id(source))
                owned.append({key.value: value for key, value in source.value if isinstance(key, yaml.ScalarNode) and key.tag != MERGE_TAG})
                waiting += reversed(merge_sources(source))
                self.pairs += len(owned[-1]) + 1 if source is not node else 0
                if self.pairs > MERGED_PAIRS:
                    raise QualityError(f"{self.path}: merge keys expand to more than {MERGED_PAIRS} pairs")
        found = {}
        for own in reversed(owned):
            found.update(own)
        return found


def load_yaml(data):
    """
    Args:
        data: YAML text or bytes, of which a repeated key may hold the last
            value.

    Returns:
        The loaded document.

    Raises:
        yaml.YAMLError: The text is no valid YAML, or see
            Merges.flatten_mapping().
    """
    return yaml.load(data, Loader=MergeLoader)


def load_unique(data):
    """
    Args:
        data: YAML text or bytes.

    Returns:
        The loaded document.

    Raises:
        yaml.YAMLError: The text is no valid YAML or a mapping at any level
            repeats a key.
    """
    loader = UniqueKeyLoader(data)
    try:
        return loader.get_single_data()
    finally:
        loader.dispose()
