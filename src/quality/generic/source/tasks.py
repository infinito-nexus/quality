import posixpath
import re
from dataclasses import dataclass

import yaml

from quality.embedded.workflow import (
    mapping_items,
    mapping_value,
    scalar,
    sequence_items,
)
from quality.embedded.yamlscripts import script_key
from quality.generic.source.commands import Word, called_values, commands_of
from quality.kinds import mask_jinja

COMMAND_KEYS = frozenset({"command", "shell", "raw", "entrypoint"})
ARGV, SCRIPT, ARGUMENTS, EXECUTABLE = "argv", "cmd", "args", "executable"
MANAGERS = frozenset({"dnf", "dnf5", "microdnf", "yum"})
MANAGER = re.compile(rb"\b(?:dnf5?|microdnf|yum)\b")
ANSWER = re.compile(r"-[a-zA-Z]*y[a-zA-Z]*|--assumeyes|--assumeno|--setopt=assumeyes=.*|--help|--version|-h")
VALUE_OPTIONS = frozenset({"-c", "--config", "-x", "--exclude", "--enablerepo", "--disablerepo", "--repo", "--repoid", "--installroot", "--releasever", "--setopt"})
READING = frozenset({"check", "check-update", "clean", "config-manager", "deplist", "grouplist", "help", "info", "leaves", "list", "mark", "needs-restarting", "provides", "repoinfo", "repolist", "repoquery", "search", "updateinfo", "versionlock", "whatprovides"})
READING_GROUPS = frozenset({"advisory", "copr", "group", "groups", "history", "module", "repo"})


@dataclass(frozen=True)
class Task:
    """
    Args:
        line: Line of the key that runs the command, counted from 1.
        words: The Word list of the command, or None for a shell text.
        script: The shell text, or None for a word list.
        executable: Node of the shell it asks for, or None.
    """

    line: int
    words: list | None
    script: str | None
    executable: yaml.Node | None


def tasks(data: bytes) -> list:
    """
    Args:
        data: Content of a YAML file.

    Returns:
        The Task of each `command:`, `shell:`, `raw:` or `entrypoint:` key,
        an Ansible module prefix dropped, whose value is a text, a list or a
        mapping with `cmd` or `argv`. Each node is walked once.
    """
    try:
        pending = list(yaml.compose_all(data, Loader=yaml.SafeLoader))
    except (yaml.YAMLError, RecursionError):
        return []
    found, seen = [], set()
    while pending:
        node = pending.pop()
        if node is None or id(node) in seen:
            continue
        seen.add(id(node))
        if isinstance(node, yaml.SequenceNode):
            pending += node.value
        elif isinstance(node, yaml.MappingNode):
            pending += [value for _, value in node.value]
            found += mapping_tasks(node)
    return sorted(found, key=lambda task: task.line)


def mapping_tasks(node: yaml.MappingNode) -> list:
    asked = dict(mapping_items(mapping_value(node, ARGUMENTS))).get(EXECUTABLE)
    keys = [(name, value) for name, value in node.value if isinstance(name, yaml.ScalarNode) and script_key(name.value) in COMMAND_KEYS]
    return [task_at(name.start_mark.line + 1, value, asked) for name, value in keys]


def task_at(line: int, value: yaml.Node, asked: yaml.Node | None) -> Task:
    """
    Args:
        line: Line of the key.
        value: Its value.
        asked: The shell the `args:` beside the key ask for, or None.

    Returns:
        Its Task.
    """
    inner = dict(mapping_items(value))
    command = next((inner[key] for key in (ARGV, SCRIPT) if key in inner), None) if inner else value
    words = [Word(scalar(item) or "", item.start_mark.line + 1, 0) for item in sequence_items(command)]
    return Task(line, words or None, scalar(command), inner[EXECUTABLE] if EXECUTABLE in inner else asked)


def task_commands(task: Task) -> list:
    """
    Args:
        task: One task.

    Returns:
        The Word list of each command it runs.
    """
    if task.words is not None:
        return [task.words]
    return [command.words for command in commands_of(mask_jinja(task.script or ""))]


def asks(words: list) -> bool:
    """
    Args:
        words: The Word list of one command.

    Returns:
        Whether it runs a dnf or yum subcommand that may ask a question and
        brings no answer such as `-y`.
    """
    values = called_values(words)
    if not values or posixpath.basename(values[0]) not in MANAGERS or any(map(ANSWER.fullmatch, values)):
        return False
    names = [value for before, value in zip(values, values[1:]) if not value.startswith("-") and before not in VALUE_OPTIONS]
    grouped = names[:1] != [] and names[0] in READING_GROUPS
    return names[grouped:] != [] and names[grouped] not in READING


def unanswered(data: bytes) -> list:
    """
    Args:
        data: Content of a YAML file.

    Returns:
        The line of each key whose command waits for an answer nobody
        gives, see asks().
    """
    found = tasks(data) if MANAGER.search(data) else []
    return [task.line for task in found if any(map(asks, task_commands(task)))]
