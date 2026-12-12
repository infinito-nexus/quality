import os
import sys
from pathlib import Path

from quality import QualityError, printable
from quality.bots.export import execute_export, write_in_tree
from quality.environment import open_repository, validated_path
from quality.export.render import (
    WHERE,
    drift_settings,
    export_settings,
    operator_steps,
    render,
)
from quality.ruledata import load, locate, require
from quality.scanning import SCANNING_FILE, parse


def scanning_of(root: Path):
    """
    Args:
        root: Directory of the repository on disk.

    Returns:
        Its parsed `.quality/scanning.yml`.

    Raises:
        QualityError: The file is a link, or see quality.scanning.parse.
    """
    path = root / SCANNING_FILE
    if path.is_symlink():
        raise QualityError(f"{SCANNING_FILE} must be a regular file")
    return parse(path.read_bytes() if path.is_file() else None)


def execute_tool_export(name: str, write: bool, data, cwd: str) -> int:
    """
    Args:
        name: Tool export name, such as ruff or codacy.
        write: True writes the config file; False prints it.
        data: Loaded rule data.
        cwd: Directory inside the repository whose scanning settings apply.

    Returns:
        0, also when the scanning settings switch the export off.

    Raises:
        QualityError: See render, write_in_tree and scanning_of.
    """
    settings = drift_settings(data)
    file = require(export_settings(settings, name), "file", WHERE)
    repo = open_repository(cwd, data.limit("git_timeout"), validated_path(os.environ), os.environ)
    scanning = scanning_of(Path(repo.root))
    reason = scanning.disabled(name)
    if reason is not None:
        print(f"quality: export {name} is off in {SCANNING_FILE}: {printable(reason)}", file=sys.stderr)
        return 0
    text = render(name, settings, data, scanning.docstring_style)
    if write:
        write_in_tree(repo.root, file, text)
        print(f"quality: wrote {printable(file)}")
    else:
        sys.stdout.write(text)
    for step in operator_steps(name, settings, data):
        print(f"quality: operator step: {printable(step)}", file=sys.stderr)
    return 0


def execute(name: str, write: bool, rules: str | None, cwd: str) -> int:
    """
    Args:
        name: Export name: a tool of the tool-config-drift rule, else a bot.
        write: True writes the file into the work tree, False prints it.
        rules: The --rules value, or None for the packaged rule data.
        cwd: Directory inside the repository.

    Returns:
        0 once rendered.

    Raises:
        QualityError: See execute_tool_export and execute_export.
    """
    data = load(locate(rules))
    if name in require(drift_settings(data), "exports", WHERE):
        return execute_tool_export(name, write, data, cwd)
    return execute_export(name, write, rules, cwd)
