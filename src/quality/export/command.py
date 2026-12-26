import os
import sys
from pathlib import Path

from quality import QualityError, printable
from quality.bots.agents.guide import EXPORT, GUIDE, common_part, placed
from quality.bots.catalogue import load_catalogue
from quality.bots.export import execute_export, write_in_tree
from quality.declared.reader import FILE_BYTES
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
    if not path.is_file():
        return parse(None)
    with path.open("rb") as file:
        return parse(file.read(FILE_BYTES + 1))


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
        write_in_tree(repo.root, file, text.encode("utf-8"))
        print(f"quality: wrote {printable(file)}")
    else:
        sys.stdout.write(text)
    for step in operator_steps(name, settings, data):
        print(f"quality: operator step: {printable(step)}", file=sys.stderr)
    return 0


def execute_guide(write: bool, rules_dir: Path, data, cwd: str) -> int:
    """
    Args:
        write: True puts the common part into AGENTS.md; False prints it.
        rules_dir: Directory holding the rule data.
        data: Loaded rule data.
        cwd: Directory inside the repository.

    Returns:
        0 once printed or written.

    Raises:
        QualityError: AGENTS.md is a link, or see placed().
    """
    part = common_part(rules_dir)
    if not write:
        print(part.decode("utf-8"))
        return 0
    repo = open_repository(cwd, data.limit("git_timeout"), validated_path(os.environ), os.environ)
    path = Path(repo.root) / GUIDE
    if path.is_symlink():
        raise QualityError(f"{GUIDE} is a link; replace it by a file, then run this again")
    write_in_tree(repo.root, GUIDE, placed(path.read_bytes() if path.is_file() else None, part))
    print(f"quality: wrote {GUIDE}")
    return 0


def execute(name: str, write: bool, rules: str | None, cwd: str) -> int:
    """
    Args:
        name: Export name: agents, a tool of the tool-config-drift rule, else
            a bot.
        write: True writes the file into the work tree, False prints it.
        rules: The --rules value, or None for the packaged rule data.
        cwd: Directory inside the repository.

    Returns:
        0 once rendered.

    Raises:
        QualityError: Nothing is exported under that name, or see
            execute_guide, execute_tool_export and execute_export.
    """
    rules_dir = locate(rules)
    data = load(rules_dir)
    if name == EXPORT:
        return execute_guide(write, rules_dir, data, cwd)
    tools = require(drift_settings(data), "exports", WHERE)
    if name in tools:
        return execute_tool_export(name, write, data, cwd)
    bots = load_catalogue(rules_dir.resolve()).exports
    if name not in bots:
        raise QualityError(f"quality export knows {', '.join(sorted([EXPORT, *tools, *bots]))}, not {name!r}")
    return execute_export(name, write, rules, cwd)
