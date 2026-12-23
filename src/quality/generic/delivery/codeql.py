import re
from itertools import chain

import yaml

from quality.embedded.workflow import scalar, sequence_items
from quality.gate import code_hit
from quality.ruledata import gitignore_spec, require
from quality.uniqueyaml import Merged, document

EXPRESSION = "${{"
WORKFLOWS = ".github/workflows/"
MATRIX_VALUE = re.compile(r"\$\{\{\s*matrix\.([\w-]+)\s*\}\}")
WORD = re.compile(r"[^\s,]+")
MOST_MATRICES = 10_000
MOST_VALUES = 1000


def started(steps, action: str, nodes: Merged) -> list:
    """
    Args:
        steps: Node of the steps of a workflow job.
        action: Name of the action that starts CodeQL.
        nodes: Reads the mappings of the workflow.

    Returns:
        (node of the `uses:`, node of the `languages`) per step that runs
        it.
    """
    single = {id(step): step for step in sequence_items(steps)}.values()
    found = [(nodes.value(step, "uses"), nodes.value(nodes.value(step, "with"), "languages")) for step in single]
    return [(used, named) for used, named in found if (scalar(used) or "").startswith(f"{action}@")]


def matrix_values(job, key: str, nodes: Merged) -> list | None:
    """
    Args:
        job: Node of a workflow job.
        key: Name of a key of its matrix.
        nodes: Reads the mappings of the workflow.

    Returns:
        The nodes the matrix gives the key, None where an expression builds
        them, the job has no matrix or it lists more than MOST_VALUES.
    """
    matrix = nodes.value(nodes.value(job, "strategy"), "matrix")
    listed = nodes.value(matrix, key)
    included = sequence_items(nodes.value(matrix, "include"))
    if not nodes.keyed(matrix) or isinstance(listed, yaml.ScalarNode) or len(sequence_items(listed)) + len(included) > MOST_VALUES:
        return None
    return [*sequence_items(listed), *(nodes.value(entry, key) for entry in included)]


def all_matrix_values(jobs: list, nodes: Merged) -> dict | None:
    """
    Args:
        jobs: (node of a job, keys of its matrix it scans) per job.
        nodes: Reads the mappings of the workflow.

    Returns:
        Id to node of each of their matrix_values(), None where one of them
        is None or the jobs scan more than MOST_MATRICES keys.
    """
    if sum(len(keys) for _, keys in jobs) > MOST_MATRICES:
        return None
    found = {}
    for job, keys in jobs:
        for key in keys:
            values = matrix_values(job, key, nodes)
            if values is None:
                return None
            found.update({id(node): node for node in values if isinstance(node, yaml.ScalarNode)})
    return found


def started_by_list(jobs: list, action: str, nodes: Merged) -> dict:
    """
    Args:
        jobs: (node of a job, node of its steps) per job.
        action: Name of the action that starts CodeQL.
        nodes: Reads the mappings of the workflow.

    Returns:
        Id of each list of steps to its started(), a shared one read once.
    """
    return {place: started(steps, action, nodes) for place, steps in {id(steps): steps for _, steps in jobs}.items()}


def matrix_keys(named: dict) -> dict:
    """
    Args:
        named: Id to node of each `languages`.

    Returns:
        Id of each that reads a matrix value to its key.
    """
    found = {place: MATRIX_VALUE.fullmatch(node.value.strip()) for place, node in named.items()}
    return {place: match[1] for place, match in found.items() if match}


def wanted_keys(lists: dict, keys: dict) -> dict:
    """
    Args:
        lists: The started_by_list() of a workflow.
        keys: The matrix_keys() of their `languages`.

    Returns:
        Id of each list of steps to the matrix keys its steps read.
    """
    return {place: {keys[id(node)] for _, node in found if id(node) in keys} for place, found in lists.items()}


def read_languages(plain: list, values: list) -> set | None:
    """
    Args:
        plain: Nodes of `languages` that list them.
        values: Nodes of matrix values, each one language.

    Returns:
        (line, language) per language, None where an expression builds one.
    """
    written = [(node, WORD.findall(node.value)) for node in plain] + [(node, [node.value]) for node in values]
    if any(EXPRESSION in node.value for node, _ in written):
        return None
    return {(node.start_mark.line + 1, language) for node, languages in written for language in languages}


def scans(path: str, data: bytes, action: str) -> tuple | None:
    """
    Args:
        path: Path of a workflow.
        data: Its content.
        action: Name of the action that starts CodeQL.

    Returns:
        The lines of the steps that run it, and (line, language) per
        language they scan, those of the matrix of their job where they take
        them from there; None where a step names none, so CodeQL finds them
        itself, or see read_languages() and all_matrix_values().

    Raises:
        QualityError: See Merged.keyed().
    """
    nodes = Merged(path)
    jobs = [(job, nodes.value(job, "steps")) for job in nodes.entries(nodes.value(document(data), "jobs")).values()]
    lists = started_by_list(jobs, action, nodes)
    steps = list(chain.from_iterable(lists.values()))
    named = {id(node): node for _, node in steps}
    if not all(isinstance(node, yaml.ScalarNode) for node in named.values()):
        return None
    keys = matrix_keys(named)
    wanted = wanted_keys(lists, keys)
    values = all_matrix_values([(job, wanted[id(listed)]) for job, listed in jobs], nodes)
    languages = None if values is None else read_languages([named[place] for place in named.keys() - keys.keys()], list(values.values()))
    return None if languages is None else ({used.start_mark.line + 1 for used, _ in steps}, languages)


def workflow_scans(snapshot, action: str) -> dict | None:
    """
    Args:
        snapshot: Snapshot of the whole tree or index.
        action: Name of the action that starts CodeQL.

    Returns:
        Path of each workflow that names it to its scans(), None where one
        of them is None.
    """
    paths = [path for path in snapshot.paths() if path.startswith(WORKFLOWS) and action.encode() in snapshot.data(path)]
    found = {path: scans(path, snapshot.data(path), action) for path in paths}
    return None if None in found.values() else found


def held_languages(snapshot, languages: dict, skip: list) -> set:
    """
    Args:
        snapshot: Snapshot of the whole tree or index.
        languages: Language to the patterns of its files.
        skip: Patterns of the files that do not count.

    Returns:
        The languages a file of the repository is written in.
    """
    skipped = gitignore_spec(skip)
    paths = [path for path in snapshot.paths() if not skipped.match_file(path)]
    return {name for name, patterns in languages.items() if any(map(gitignore_spec(patterns).match_file, paths))}


def language_places(found: dict, held: set, aliases: dict) -> list:
    """
    Args:
        found: The workflow_scans().
        held: The held_languages().
        aliases: Other names of a language.

    Returns:
        (path, line) of each language scanned that is not held and, while
        one that is held is scanned nowhere, of each step.
    """
    named = [(path, row, aliases[name] if name in aliases else name) for path, (_, languages) in found.items() for row, name in languages]
    unscanned = held - {name for _, _, name in named}
    steps = {(path, start) for path, (starts, _) in found.items() for start in starts if unscanned}
    return sorted(steps | {(path, row) for path, row, name in named if name not in held})


def codeql_languages(item, snapshot) -> list:
    """
    Args:
        item: Bound rule with its workflows. Its settings name the CodeQL
            `action`, the `files` patterns of each language as `languages`,
            other names of a language as `aliases` and the paths to `skip`.
        snapshot: Snapshot of the whole tree or index.

    Returns:
        One finding per line of a language that no file of the repository
        is written in, and one on the step that starts CodeQL while a
        language of the repository is scanned by no workflow. Languages
        that CodeQL or an expression picks are not judged.
    """
    settings, where = item.binding.settings, f"enforcer of {item.binding.rule.id}"
    found = workflow_scans(snapshot, require(settings, "action", where))
    if found is None or not any(starts for starts, _ in found.values()):
        return []
    held = held_languages(snapshot, require(settings, "languages", where), require(settings, "skip", where))
    places = language_places(found, held, require(settings, "aliases", where))
    return [code_hit(item.binding.rule, path, row, "", snapshot) for path, row in places if path in item.files]


BUILTINS = {"codeql-languages": codeql_languages}
