import posixpath
import re

import yaml

from quality.declared.dependabot import CONFIGS, updates
from quality.embedded.workflow import (
    mapping_items,
    mapping_value,
    scalar,
    sequence_items,
)
from quality.gate import code_hit
from quality.ruledata import gitignore_spec, require

EXPRESSION = "${{"
WORKFLOWS = ".github/workflows/"
MATRIX_VALUE = re.compile(r"\$\{\{\s*matrix\.([\w-]+)\s*\}\}")
WORD = re.compile(r"[^\s,]+")
MOST_DIRECTORIES = 1000


class Manifests:
    """
    Args:
        settings: Settings of the enforcer of repo.bots.dependabot-coverage.
        where: What they belong to, for errors.
    """

    def __init__(self, settings: dict, where: str):
        self.specs = {name: gitignore_spec(patterns) for name, patterns in require(settings, "ecosystems", where).items()}
        self.beside = {name: gitignore_spec(patterns) for name, patterns in require(settings, "own_folder", where).items()}
        self.instead = require(settings, "instead", where)
        self.skipped = gitignore_spec(require(settings, "skip", where))

    def ecosystems(self, path: str) -> list:
        return [] if self.skipped.match_file(path) else [name for name, spec in self.specs.items() if spec.match_file(path)]

    def reached(self, path: str, ecosystem: str, update) -> bool:
        """
        Args:
            path: A manifest.
            ecosystem: Its package ecosystem.
            update: A declared.dependabot.Update of that ecosystem.

        Returns:
            Whether the update reads the manifest or excludes it on
            purpose. An ecosystem of `own_folder` reads only the folder it
            names and there also the named files of a child folder, every
            other one the folders below as well.
        """
        folder = posixpath.dirname(path)
        if update.excluded.match_file(path):
            return True
        if ecosystem not in self.beside:
            return update.folders.covers(folder)
        child = bool(folder) and self.beside[ecosystem].match_file(path) and update.folders.holds(posixpath.dirname(folder))
        return child or update.folders.holds(folder)

    def held(self, paths) -> list:
        """
        Args:
            paths: Paths of the tree.

        Returns:
            (path, ecosystem) per manifest among them.
        """
        return [(path, ecosystem) for path in paths for ecosystem in self.ecosystems(path)]

    def gaps(self, held: list, found: dict) -> list:
        """
        Args:
            held: The held() of the paths to judge.
            found: The updates() of the dependabot.yml.

        Returns:
            Each manifest no update covers for one of its ecosystems.
        """
        return list(dict.fromkeys(path for path, ecosystem in held if not self.covered(path, ecosystem, found)))

    def idle(self, held: list, found: dict) -> list:
        """
        Args:
            held: The held() of the whole tree.
            found: The updates() of its dependabot.yml.

        Returns:
            The line of each directory of an `own_folder` ecosystem that
            reads no manifest.
        """
        rows = []
        for ecosystem in self.beside:
            paths = [path for path, name in held if name == ecosystem]
            rows += [update.line for update in found.get(ecosystem, ()) if not any(self.reached(path, ecosystem, update) for path in paths)]
        return rows

    def covered(self, path: str, ecosystem: str, found: dict) -> bool:
        if any(self.reached(path, ecosystem, update) for update in found.get(ecosystem, ())):
            return True
        others = self.instead.get(ecosystem, ())
        return any(update.folders.covers(posixpath.dirname(path)) for other in others for update in found.get(other, ()))


def dependabot_coverage(item, snapshot) -> list:
    """
    Args:
        item: Bound rule whose files are the files of the run.
        snapshot: Snapshot of the whole tree or index.

    Returns:
        One finding per manifest of the run that no update of
        .github/dependabot.yml covers. A run that holds this file judges
        every manifest of the tree, and gives one finding on the line of
        each directory of an `own_folder` ecosystem that reads no manifest.
        Without the file there is none, repo.bots.missing-config reports it,
        nor with more than MOST_DIRECTORIES directories in it.
    """
    config = next((path for path in CONFIGS if path in snapshot.files), None)
    if config is None:
        return []
    manifests = Manifests(item.binding.settings, f"enforcer of {item.binding.rule.id}")
    found = updates(snapshot.data(config))
    if sum(map(len, found.values())) > MOST_DIRECTORIES:
        return []
    rule = item.binding.rule
    whole = config in item.files
    held = manifests.held(snapshot.paths() if whole else item.files)
    gaps = manifests.gaps(held, found)
    idle = manifests.idle(held, found) if whole else []
    places = [(path, None) for path in gaps] + [(config, row) for row in idle]
    return [code_hit(rule, path, row, "", snapshot) for path, row in places]


def matrix_languages(job, key: str) -> list | None:
    """
    Args:
        job: Node of a workflow job.
        key: Name of a key of its matrix.

    Returns:
        (line, value) per value the matrix gives the key, None where an
        expression builds one or the job has no such matrix.
    """
    matrix = mapping_value(mapping_value(job, "strategy"), "matrix")
    if not mapping_items(matrix):
        return None
    listed = mapping_value(matrix, key)
    included = [mapping_value(entry, key) for entry in sequence_items(mapping_value(matrix, "include"))]
    nodes = [node for node in [*sequence_items(listed), *included] if isinstance(node, yaml.ScalarNode)]
    if isinstance(listed, yaml.ScalarNode) or any(EXPRESSION in node.value for node in nodes):
        return None
    return [(node.start_mark.line + 1, node.value) for node in nodes]


def job_languages(job, step) -> list | None:
    """
    Args:
        job: Node of a workflow job.
        step: Node of its step that starts CodeQL.

    Returns:
        (line, language) per language the step scans, those of its matrix
        where it takes them from there; None where the step names none, so
        CodeQL finds them itself, or an expression builds them.
    """
    named = mapping_value(mapping_value(step, "with"), "languages")
    if not isinstance(named, yaml.ScalarNode):
        return None
    key = MATRIX_VALUE.fullmatch(named.value.strip())
    if key is not None:
        return matrix_languages(job, key[1])
    row = named.start_mark.line + 1
    return None if EXPRESSION in named.value else [(row, word) for word in WORD.findall(named.value)]


def scans(data: bytes, action: str) -> list:
    """
    Args:
        data: Content of a workflow.
        action: Name of the action that starts CodeQL.

    Returns:
        (line of the `uses:`, job_languages()) per step that runs it.
    """
    try:
        jobs = mapping_items(mapping_value(yaml.compose(data, Loader=yaml.SafeLoader), "jobs"))
    except (yaml.YAMLError, RecursionError):
        return []
    found, seen = [], set()
    for _, job in jobs:
        steps = mapping_value(job, "steps")
        if id(steps) in seen:
            continue
        seen.add(id(steps))
        for step in sequence_items(steps):
            used = mapping_value(step, "uses")
            if (scalar(used) or "").startswith(f"{action}@"):
                found.append((used.start_mark.line + 1, job_languages(job, step)))
    return found


def workflow_scans(snapshot, action: str) -> list:
    """
    Args:
        snapshot: Snapshot of the whole tree or index.
        action: Name of the action that starts CodeQL.

    Returns:
        (path, line, languages) per step of a workflow that runs it, see
        scans().
    """
    paths = [path for path in snapshot.paths() if path.startswith(WORKFLOWS)]
    return [(path, *found) for path in paths if action.encode() in snapshot.data(path) for found in scans(snapshot.data(path), action)]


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


def language_places(found: list, held: set, aliases: dict) -> list:
    """
    Args:
        found: The workflow_scans(), each with a list of languages.
        held: The held_languages().
        aliases: Other names of a language.

    Returns:
        (path, line) of each language scanned that is not held and, while
        one that is held is scanned nowhere, of each step.
    """
    named = [(path, row, aliases[name] if name in aliases else name) for path, _, languages in found for row, name in languages]
    unscanned = held - {name for _, _, name in named}
    steps = {(path, start) for path, start, _ in found if unscanned}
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
    if not found or any(languages is None for _, _, languages in found):
        return []
    held = held_languages(snapshot, require(settings, "languages", where), require(settings, "skip", where))
    places = language_places(found, held, require(settings, "aliases", where))
    return [code_hit(item.binding.rule, path, row, "", snapshot) for path, row in places if path in item.files]


BUILTINS = {"dependabot-coverage": dependabot_coverage, "codeql-languages": codeql_languages}
