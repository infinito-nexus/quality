import json
import os

import yaml

from quality.adapters.base import Command, all_files, known_path
from quality.gate import code_hit
from quality.uniqueyaml import load_yaml

REPOSITORY_CONFIGS = (".github/actionlint.yaml", ".github/actionlint.yml")
RUNNER = "self-hosted-runner"
LABELS = "labels"


def declared(settings: dict, snapshot) -> dict:
    """
    Args:
        settings: The tool's entry in tools.yml.
        snapshot: Snapshot under check.

    Returns:
        The settings with a `config` text holding only the
        `self-hosted-runner.labels` of the snapshot's .github/actionlint.yaml
        (or .yml), so workflows that name the repository's own runners pass
        while every other key of that file, such as path ignores, stays
        unread; unchanged without such labels.
    """
    labels = runner_labels(snapshot)
    if not labels:
        return settings
    return {**settings, "config": json.dumps({RUNNER: {LABELS: labels}})}


def runner_labels(snapshot) -> list:
    for path in REPOSITORY_CONFIGS:
        if path not in snapshot.files:
            continue
        try:
            config = load_yaml(snapshot.data(path))
        except yaml.YAMLError:
            return []
        runner = config.get(RUNNER) if isinstance(config, dict) else None
        labels = runner.get(LABELS) if isinstance(runner, dict) else None
        return [label for label in labels if isinstance(label, str)] if isinstance(labels, list) else []
    return []


def commands(bound: list, _settings: dict, empty_file) -> list:
    """
    Args:
        bound: The rule with its files.
        _settings: Unused tool entry.
        empty_file: Replaces the .github/actionlint.yaml: only its runner
            labels (declared()), else empty.

    Returns:
        One command, with the shellcheck and pyflakes helpers disabled.
    """
    prefix = [
        "-no-color",
        "-format",
        "{{json .}}",
        "-config-file",
        str(empty_file),
        "-shellcheck",
        "",
        "-pyflakes",
        "",
        "--",
    ]
    return [Command(prefix, all_files(bound), bound)]


def parse(stdout: bytes, command: Command, snapshot) -> list:
    rule = command.bound[0].binding.rule
    return [
        code_hit(
            rule,
            known_path(os.path.normpath(item["filepath"]), snapshot),
            item["line"],
            f"{item['kind']} {item['message']}",
            snapshot,
        )
        for item in json.loads(stdout)
    ]
