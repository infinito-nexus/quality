import yaml

from quality.embedded.workflow import first_visit
from quality.gate import code_hit
from quality.ruledata import YAML_LOADER
from quality.uniqueyaml import MERGE_TAG

DUPLICATE_KEY = "coding.structural/duplicate-key"


def duplicate_keys(item, snapshot) -> list:
    """
    Args:
        item: Bound rule with its YAML files.
        snapshot: Snapshot holding the files.

    Returns:
        One finding per mapping key whose decoded value repeats an earlier
        key of the same mapping, on the later key's line.
    """
    rule = item.binding.rule
    return [
        code_hit(rule, path, row, DUPLICATE_KEY, snapshot)
        for path in item.files
        for row in repeated_rows(snapshot.data(path))
    ]


def repeated_rows(data: bytes) -> list:
    """
    Args:
        data: YAML file content, one or more documents.

    Returns:
        The line of every repeated key, sorted, from composing the file
        without constructing it; none where the file is no valid YAML. An
        anchored node an alias names again is visited once, and a merge key
        `<<` is neither compared nor flattened, since a merged key may be
        overridden.
    """
    try:
        roots = list(yaml.compose_all(data, Loader=YAML_LOADER))
    except yaml.YAMLError:
        return []
    rows = []
    seen = set()
    pending = [root for root in roots if root is not None]
    while pending:
        node = pending.pop()
        if not first_visit(seen, node):
            continue
        if isinstance(node, yaml.MappingNode):
            rows += mapping_repeats(node)
            pending += [part for pair in node.value for part in pair]
        elif isinstance(node, yaml.SequenceNode):
            pending += node.value
    return sorted(rows)


def mapping_repeats(node: yaml.MappingNode) -> list:
    """
    Args:
        node: A composed YAML mapping.

    Returns:
        The line of each scalar key whose tag and decoded value an earlier
        key of the mapping holds, so `"a \\"x\\""` and `'a "x"'` are one key
        while `1` and `"1"` are two.
    """
    keys = set()
    rows = []
    for key, _ in node.value:
        if not isinstance(key, yaml.ScalarNode) or key.tag == MERGE_TAG:
            continue
        decoded = (key.tag, key.value)
        if decoded in keys:
            rows.append(key.start_mark.line + 1)
        keys.add(decoded)
    return rows
