import contextlib
import json
import os
import posixpath
from pathlib import PurePosixPath

import yaml

from quality import QualityError, printable
from quality.bots.catalogue import load_catalogue
from quality.ruledata import gitignore_spec, load, locate, require
from quality.uniqueyaml import load_unique

SECURITY = "security"
VERSION = "version"
UPDATES = (SECURITY, VERSION)
COOLDOWN_DAYS = range(1, 91)
ROOT_DIRECTORY = "/"
PARENT = ".."
FILE_MODE = 0o666
FOLDER_MODE = 0o777
WRITE_FLAGS = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW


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
    return require(spec, "path", where), dependabot_text(spec, sorted(paths), where)


def document_text(document: dict) -> str:
    return "---\n" + yaml.safe_dump(document, sort_keys=False, default_flow_style=False)


def dependabot_text(spec: dict, paths: list, where: str) -> str:
    """
    Args:
        spec: The dependabot export: `interval`, the `grouped_update_types`
            a version group takes, the `cooldown_days` every version update
            waits after a release, and the `ecosystems` in output order, each
            with its `updates` kind and `manifests`.
        paths: Sorted tracked paths.
        where: The export, for errors.

    Returns:
        The dependabot.yml text: security updates only for each ecosystem of
        kind security, grouped version updates of the grouped update types
        for those of kind version, every other update type in a pull request
        of its own, and only ecosystems the repository holds a manifest of.

    Raises:
        QualityError: `cooldown_days` is no whole number from 1 to 90, the
            range GitHub accepts for `default-days`.
    """
    interval = require(spec, "interval", where)
    grouped = require(spec, "grouped_update_types", where)
    cooldown = require(spec, "cooldown_days", where)
    if type(cooldown) is not int or cooldown not in COOLDOWN_DAYS:
        raise QualityError(f"{where}: cooldown_days must be a whole number from 1 to 90, not {printable(repr(cooldown))}")
    blocks = []
    for entry in require(spec, "ecosystems", where):
        found = directories(entry, paths, where)
        if found:
            blocks.append(ecosystem_block(entry, found, (interval, grouped, cooldown), where))
    if not blocks:
        return "version: 2\n\nupdates: []\n"
    return "version: 2\n\nupdates:\n" + "\n".join(blocks)


def directories(entry: dict, paths: list, where: str) -> list:
    """
    Args:
        entry: One ecosystem of the export.
        paths: Sorted tracked paths.
        where: The export, for errors.

    Returns:
        Its fixed `directories` when one manifest exists, else the sorted
        folders holding a manifest, `/` for the root; empty without one.
    """
    manifests = gitignore_spec(require(entry, "manifests", f"{where} ecosystem"))
    matched = [path for path in paths if manifests.match_file(path)]
    if not matched:
        return []
    if "directories" in entry:
        return list(entry["directories"])
    return sorted({ROOT_DIRECTORY + posixpath.dirname(path) for path in matched})


def ecosystem_block(entry: dict, found: list, schedule: tuple, where: str) -> str:
    interval, grouped, cooldown = schedule
    name = require(entry, "name", f"{where} ecosystem")
    updates = require(entry, "updates", f"{where} ecosystem {name}")
    if updates not in UPDATES:
        raise QualityError(f"{where} ecosystem {name}: updates must be one of {', '.join(UPDATES)}")
    lines = [f"  - package-ecosystem: {quoted(name)}", "    directories:"]
    lines += [f"      - {quoted(folder)}" for folder in found]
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
        alone are no drift, and a file that does not parse or repeats a key
        drifts.
    """
    try:
        return load_unique(data) != load_unique(text)
    except yaml.YAMLError:
        return True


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
