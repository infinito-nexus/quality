import json
import os
import posixpath
from pathlib import Path

import yaml

from quality import QualityError, printable
from quality.bots.catalogue import load_catalogue
from quality.ruledata import gitignore_spec, load, locate, require

SECURITY = "security"
VERSION = "version"
UPDATES = (SECURITY, VERSION)
ROOT_DIRECTORY = "/"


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
        spec: The dependabot export: `interval` and the `ecosystems` in
            output order, each with its `updates` kind and `manifests`.
        paths: Sorted tracked paths.
        where: The export, for errors.

    Returns:
        The dependabot.yml text: security updates only for each ecosystem of
        kind security, grouped weekly version updates for those of kind
        version, and only ecosystems the repository holds a manifest of.
    """
    interval = require(spec, "interval", where)
    blocks = []
    for entry in require(spec, "ecosystems", where):
        found = directories(entry, paths, where)
        if found:
            blocks.append(ecosystem_block(entry, found, interval, where))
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


def ecosystem_block(entry: dict, found: list, interval: str, where: str) -> str:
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
    group = f"{name}-security" if updates == SECURITY else name
    lines += ["    groups:", f"      {group}:", f"        applies-to: {updates}-updates", '        patterns: ["*"]']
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
        alone are no drift, and a file that does not parse drifts.
    """
    try:
        return yaml.safe_load(data) != yaml.safe_load(text)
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
    target = Path(repo.root) / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    print(printable(f"quality: wrote {path}"))
    return 0
