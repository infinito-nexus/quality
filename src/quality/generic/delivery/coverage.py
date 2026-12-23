import posixpath
from dataclasses import replace

from quality.declared.dependabot import CONFIGS, updates
from quality.gate import code_hit
from quality.ruledata import gitignore_spec, require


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

    def read_from(self, path: str, ecosystem: str) -> list:
        """
        Args:
            path: A manifest.
            ecosystem: An ecosystem of `own_folder`, whose update reads only
                the folder it names and there also the named files of a
                child folder.

        Returns:
            The folders an update may name to read the manifest.
        """
        folder = posixpath.dirname(path)
        return [folder, posixpath.dirname(folder)] if folder and self.beside[ecosystem].match_file(path) else [folder]

    def reached(self, path: str, ecosystem: str, update) -> bool:
        """
        Args:
            path: A manifest.
            ecosystem: Its package ecosystem.
            update: The declared.dependabot.Update of that ecosystem.

        Returns:
            Whether the update reads the manifest or excludes it on
            purpose. One of no `own_folder` ecosystem reads the folders
            below those it names as well.
        """
        if update.excluded.match_file(path):
            return True
        if ecosystem in self.beside:
            return any(map(update.folders.holds, self.read_from(path, ecosystem)))
        return update.folders.covers(posixpath.dirname(path))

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
            holds no manifest an update of it reads.
        """
        rows = []
        for ecosystem in self.beside.keys() & found.keys():
            folders = {folder for path, name in held if name == ecosystem for folder in self.read_from(path, ecosystem)}
            rows += found[ecosystem].folders.unheld(folders)
        return sorted(set(rows))

    def covered(self, path: str, ecosystem: str, found: dict) -> bool:
        if ecosystem in found and self.reached(path, ecosystem, found[ecosystem]):
            return True
        others = found.keys() & self.instead.get(ecosystem, ())
        return any(found[other].folders.covers(posixpath.dirname(path)) for other in others)


def dependabot_coverage(item, snapshot) -> list:
    """
    Args:
        item: Bound rule whose files are the files of the run.
        snapshot: Snapshot of the whole tree or index.

    Returns:
        One finding per manifest of the run that no update of
        .github/dependabot.yml covers. A run that holds this file judges
        every manifest of the tree, and gives one finding on the line of
        each directory of an `own_folder` ecosystem that reads no manifest,
        or a single one on the file where it is too large for updates().
        Without the file there is none, repo.bots.missing-config reports it.
    """
    rule = item.binding.rule
    config = next((path for path in CONFIGS if path in snapshot.files), None)
    if config is None:
        return []
    whole = config in item.files
    found = updates(snapshot.data(config))
    if found is None:
        return [code_hit(rule, config, None, "", snapshot)] if whole else []
    manifests = Manifests(item.binding.settings, f"enforcer of {rule.id}")
    held = manifests.held(snapshot.paths() if whole else item.files)
    gaps = [replace(code_hit(rule, path, None, "", snapshot), source=path) for path in manifests.gaps(held, found)]
    return gaps + [code_hit(rule, config, row, "", snapshot) for row in (manifests.idle(held, found) if whole else ())]


BUILTINS = {"dependabot-coverage": dependabot_coverage}
