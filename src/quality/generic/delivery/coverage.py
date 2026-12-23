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
    paths = snapshot.paths() if config in item.files else item.files
    held = [(path, ecosystem) for path in paths for ecosystem in manifests.ecosystems(path)]
    gaps = dict.fromkeys(path for path, ecosystem in held if not manifests.covered(path, ecosystem, found))
    hits = [code_hit(rule, path, None, "", snapshot) for path in gaps]
    if config not in item.files:
        return hits
    idle = [
        update.line
        for ecosystem in manifests.beside
        for update in found.get(ecosystem, ())
        if not any(name == ecosystem and manifests.reached(path, ecosystem, update) for path, name in held)
    ]
    return hits + [code_hit(rule, config, row, "", snapshot) for row in idle]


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
    if key is None:
        return None if "${{" in named.value else [(named.start_mark.line + 1, word) for word in WORD.findall(named.value)]
    matrix = mapping_value(mapping_value(job, "strategy"), "matrix")
    if not mapping_items(matrix):
        return None
    listed = mapping_value(matrix, key[1])
    nodes = [*sequence_items(listed), *(mapping_value(entry, key[1]) for entry in sequence_items(mapping_value(matrix, "include")))]
    unknown = isinstance(listed, yaml.ScalarNode) or any("${{" in (scalar(node) or "") for node in nodes)
    return None if unknown else [(node.start_mark.line + 1, node.value) for node in nodes if isinstance(node, yaml.ScalarNode)]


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
        language of the repository is scanned by no workflow. A workflow
        whose languages CodeQL or an expression picks is not judged.
    """
    settings, where = item.binding.settings, f"enforcer of {item.binding.rule.id}"
    action = require(settings, "action", where)
    aliases = require(settings, "aliases", where)
    folder = ".github/workflows/"
    found = {path: scans(snapshot.data(path), action) for path in snapshot.paths() if path.startswith(folder) and action.encode() in snapshot.data(path)}
    listed = [languages for steps in found.values() for _, languages in steps]
    if not listed or None in listed:
        return []
    scanned = {aliases.get(name, name) for languages in listed for _, name in languages}
    skipped = gitignore_spec(require(settings, "skip", where))
    paths = [path for path in snapshot.paths() if not skipped.match_file(path)]
    held = {name for name, patterns in require(settings, "languages", where).items() if any(map(gitignore_spec(patterns).match_file, paths))}
    rows = {
        path: {line for start, languages in steps for line in [start] * bool(held - scanned) + [row for row, name in languages if aliases.get(name, name) not in held]}
        for path, steps in found.items()
        if path in item.files
    }
    return [code_hit(item.binding.rule, path, row, "", snapshot) for path, lines in rows.items() for row in sorted(lines)]


BUILTINS = {"dependabot-coverage": dependabot_coverage, "codeql-languages": codeql_languages}
