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
            yaml.constructor.ConstructorError: Two keys of the mapping are
                equal; a merge key `<<` may still be overridden.
        """
        keys = [self.construct_object(key, deep=True) for key, _value in node.value if key.tag != MERGE_TAG]
        counts = Counter(key for key in keys if isinstance(key, Hashable))
        repeated = [key for key, count in counts.items() if count > 1]
        if repeated:
            raise yaml.constructor.ConstructorError(None, None, f"found duplicate key {repeated[0]!r}", node.start_mark)
        return super().construct_mapping(node, deep=deep)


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
