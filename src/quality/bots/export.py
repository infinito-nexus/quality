import contextlib
import functools
import json
import os
from pathlib import Path, PurePosixPath

import yaml

from quality import QualityError, printable
from quality.bots.catalogue import load_catalogue
from quality.generic.delivery.coverage import package_manifests
from quality.ruledata import load, locate, require
from quality.uniqueyaml import load_unique

SECURITY = "security"
VERSION = "version"
COVERAGE_RULE = "repo.bots.dependabot-coverage"
UPDATES = (SECURITY, VERSION)
COOLDOWN_DAYS = range(91)
INTERVALS = ("daily", "weekly", "monthly", "quarterly", "semiannually", "yearly")
ROOT_DIRECTORY = "/"
PARENT = ".."
FILE_MODE = 0o666
FOLDER_MODE = 0o777
WRITE_FLAGS = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW


@functools.cache
def manifests_of(rules_dir: Path):
    return package_manifests(load(rules_dir))


def render(catalogue, name: str, paths) -> tuple:
    """
    Args:
        catalogue: The bot Catalogue.
        name: An export name, such as coderabbit or dependabot.
        paths: Every tracked path of the repository, which the dependabot
            export reads its ecosystems and directories from.

    Returns:
        (path, text): where the file belongs and its content.

    Raises:
        QualityError: No export has that name, or its template is malformed.
    """
    spec = catalogue.export(name)
    where = f"bots.yml exports.{name}"
    if "document" in spec:
        return require(spec, "path", where), document_text(spec["document"])
    return require(spec, "path", where), dependabot_text(spec, manifests_of(catalogue.rules_dir), paths, where)


def document_text(document: dict) -> str:
    return "---\n" + yaml.safe_dump(document, sort_keys=False, default_flow_style=False)


def dependabot_text(spec: dict, manifests, paths, where: str) -> str:
    """
    Args:
        spec: The dependabot export: `interval`, the `grouped_update_types`
            a version group takes, the `cooldown_days` every version update
            waits after a release, 0 for none, since GitHub waits three
            days where the file names no number, the `updates` kind, and the `ecosystems`
            that differ from it or from one directory per folder with a
            manifest.
        manifests: The package_manifests(), whose order is the output's.
        paths: Tracked paths.
        where: The export, for errors.

    Returns:
        The dependabot.yml text: security updates only for each ecosystem of
        kind security, grouped version updates of the grouped update types
        for those of kind version, every other update type in a pull request
        of its own, and only ecosystems the repository holds a manifest of.

    Raises:
        QualityError: `cooldown_days` is no whole number from 0 to 90, the
            range GitHub accepts for `default-days`, or `ecosystems` is no
            mapping or names one the manifests do not know.
    """
    interval = require(spec, "interval", where)
    grouped = require(spec, "grouped_update_types", where)
    cooldown = require(spec, "cooldown_days", where)
    if type(cooldown) is not int or cooldown not in COOLDOWN_DAYS:
        raise QualityError(f"{where}: cooldown_days must be a whole number from 0 to 90, not {printable(repr(cooldown))}")
    apart = require(spec, "ecosystems", where)
    if not isinstance(apart, dict):
        raise QualityError(f"{where}: ecosystems must map an ecosystem of {COVERAGE_RULE} to its settings")
    unknown = sorted(apart.keys() - manifests.specs.keys())
    if unknown:
        raise QualityError(f"{where}: {printable(', '.join(unknown))} is no ecosystem of {COVERAGE_RULE}")
    blocks = []
    for name, folders in manifests.folders(paths).items():
        entry = {"name": name, "updates": require(spec, "updates", where), "directories": rooted(folders), **apart.get(name, {})}
        blocks.append(ecosystem_block(entry, (interval, grouped, cooldown), where))
    if not blocks:
        return "version: 2\n\nupdates: []\n"
    return "version: 2\n\nupdates:\n" + "\n".join(blocks)


def rooted(folders) -> list:
    return sorted(ROOT_DIRECTORY + folder for folder in folders)


def ecosystem_block(entry: dict, schedule: tuple, where: str) -> str:
    interval, grouped, cooldown = schedule
    name, updates = entry["name"], entry["updates"]
    if updates not in UPDATES:
        raise QualityError(f"{where} ecosystem {name}: updates must be one of {', '.join(UPDATES)}")
    lines = [f"  - package-ecosystem: {quoted(name)}", "    directories:"]
    lines += [f"      - {quoted(folder)}" for folder in entry["directories"]]
    if entry.get("exclude"):
        lines.append("    exclude-paths:")
        lines += [f"      - {quoted(pattern)}" for pattern in entry["exclude"]]
    lines += ["    schedule:", f"      interval: {quoted(interval)}"]
    if updates == SECURITY:
        lines.append("    open-pull-requests-limit: 0")
    else:
        lines += ["    cooldown:", f"      default-days: {cooldown}"]
    group = f"{name}-security" if updates == SECURITY else name
    lines += ["    groups:", f"      {group}:", f"        applies-to: {updates}-updates", '        patterns: ["*"]']
    if updates == VERSION:
        lines.append(f"        update-types: [{', '.join(quoted(kind) for kind in grouped)}]")
    return "\n".join(lines) + "\n"


def quoted(text: str) -> str:
    return json.dumps(str(text))


def drifted(text: str, data: bytes) -> bool:
    """
    Args:
        text: The export's text.
        data: The repository's file.

    Returns:
        True when the two parse to different YAML; formatting and comments
        alone are no drift, nor an update that looks for versions more often,
        and a file that does not parse or repeats a key drifts.
    """
    try:
        held, wanted = load_unique(data), load_unique(text)
    except yaml.YAMLError:
        return True
    return held != wanted and slowed(held, wanted) != wanted


def slowed(held, wanted):
    """
    Args:
        held: A parsed file.
        wanted: The parsed export.

    Returns:
        The file with the interval of the export in each of its updates that
        names one of INTERVALS that is more frequent, unchanged where the two
        are not both a mapping with as many updates.
    """
    lists = [document.get("updates") if isinstance(document, dict) else None for document in (held, wanted)]
    if not all(isinstance(updates, list) for updates in lists) or len(lists[0]) != len(lists[1]):
        return held
    return {**held, "updates": [paced(*pair) for pair in zip(*lists, strict=True)]}


def paced(update, wanted: dict):
    schedule = update.get("schedule") if isinstance(update, dict) else None
    often, asked = (found.get("interval") if isinstance(found, dict) else None for found in (schedule, wanted["schedule"]))
    if often not in INTERVALS or INTERVALS.index(often) > INTERVALS.index(asked):
        return update
    return {**update, "schedule": {**schedule, "interval": asked}}


def execute_export(name: str, write: bool, rules: str | None, cwd: str) -> int:
    """
    Args:
        name: The export to render.
        write: True writes the file into the work tree, False prints it.
        rules: The --rules value, or None for the packaged rule data.
        cwd: Directory inside the repository.

    Returns:
        0 once rendered.
    """
    from quality.environment import open_repository, validated_path

    rules_dir = locate(rules)
    repo = open_repository(cwd, load(rules_dir).limit("git_timeout"), validated_path(os.environ), os.environ)
    path, text = render(load_catalogue(rules_dir.resolve()), name, [entry.path for entry in repo.index_entries()])
    if not write:
        print(text, end="")
        return 0
    write_in_tree(repo.root, path, text.encode("utf-8"))
    print(printable(f"quality: wrote {path}"))
    return 0


def write_in_tree(root: str, path: str, data: bytes) -> None:
    """
    Args:
        root: The repository root.
        path: Relative path of the file below the root.
        data: The file's new content.

    Raises:
        QualityError: The path leaves the root, or a folder or the file
            on it is a symlink or no folder, so the write could land outside
            the repository.
    """
    parts = PurePosixPath(path).parts
    if not parts or PurePosixPath(path).is_absolute() or PARENT in parts:
        raise QualityError(f"quality export writes only below the repository root, not {path}")
    *folders, name = parts
    try:
        directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
        for folder in folders:
            directory = entered(directory, folder)
        try:
            descriptor = os.open(name, WRITE_FLAGS, FILE_MODE, dir_fd=directory)
        finally:
            os.close(directory)
    except OSError as error:
        message = f"quality export refuses to write {path}: a symlink or non-folder on its path ({error.strerror})"
        raise QualityError(message) from None
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(data)


def entered(directory: int, folder: str) -> int:
    """
    Args:
        directory: Open descriptor of a folder; closed on return.
        folder: Name of a child folder, created when absent.

    Returns:
        An open descriptor of the child folder.

    Raises:
        OSError: The child is a symlink or no folder.
    """
    try:
        with contextlib.suppress(FileExistsError):
            os.mkdir(folder, FOLDER_MODE, dir_fd=directory)
        return os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
    finally:
        os.close(directory)
