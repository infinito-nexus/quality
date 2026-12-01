from collections import Counter
from collections.abc import Hashable

import yaml

from quality.ruledata import YAML_LOADER

MERGE_TAG = "tag:yaml.org,2002:merge"


class UniqueKeyLoader(YAML_LOADER):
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
        self.check_unique(node, set())
        return super().construct_mapping(node, deep=deep)

    def check_unique(self, node, seen: set) -> None:
        """
        Args:
            node: A YAML mapping node, before PyYAML flattens its merge keys
                into it; the merged mappings themselves never reach
                construct_mapping, so they are checked here.
            seen: Ids of the mapping nodes already checked.

        Raises:
            yaml.constructor.ConstructorError: See construct_mapping().
        """
        seen.add(id(node))
        keys = [self.construct_object(key, deep=True) for key, _value in node.value if key.tag != MERGE_TAG]
        counts = Counter(key for key in keys if isinstance(key, Hashable))
        repeated = [key for key, count in counts.items() if count > 1]
        if repeated:
            raise yaml.constructor.ConstructorError(None, None, f"found duplicate key {repeated[0]!r}", node.start_mark)
        for source in merge_sources(node):
            if id(source) not in seen:
                self.check_unique(source, seen)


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
