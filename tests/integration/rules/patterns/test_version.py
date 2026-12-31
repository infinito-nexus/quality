import re
from types import SimpleNamespace

import pytest

from quality import QualityError
from quality.adapters.binding import selector
from quality.ruledata import load, rule_bindings
from quality.version import checks
from quality.version.literal import named_versions
from quality.version.spot import copy_versions, npm_versions, pairs_of, pip_versions
from tests.integration.rules.patterns.support import (
    COPIES,
    LOCKFILE,
    NODE,
    SOURCE,
    STALE,
    derived_state,
    duplicate_state,
    literal_state,
    lockfile,
)
from tests.integration.support import RULES

DRIFT = "version.spot-drift"
LITERAL = "version.spot-literal"
DUPLICATE = "version.duplicate-literal"
COPY = "img.example/tool:v<version>"
SOURCES = {"npm": ["package-lock.json"]}


class Tree:
    def __init__(self, files: dict):
        self.files = {path: text.encode() for path, text in files.items()}

    def paths(self) -> list:
        return sorted(self.files)

    def export(self, *_args) -> None:
        return None

    def data(self, path: str) -> bytes:
        return self.files[path]

    def lines(self, path: str) -> list:
        return self.files[path].decode().splitlines()

    def source_key(self, path: str, row: int) -> str:
        return self.lines(path)[row - 1].strip()


def binding(rule_id: str):
    data = load(RULES)
    (rule,) = [rule for rule in data.rules if rule.id == rule_id]
    (bound,) = rule_bindings(rule, data.kinds)
    return bound


def run(rule_id: str, files: dict, changed: list | None) -> list:
    """
    Args:
        rule_id: Rule of rules/spot.yml.
        files: The tree, path to text.
        changed: Files of the run, or None for every file of the tree the
            rule's `files` patterns name, as under --all.

    Returns:
        (path, line, message) per finding of the rule's builtin.
    """
    bound = binding(rule_id)
    selects = selector(bound)
    named = [path for path in sorted(files) if selects(path, frozenset())]
    item = SimpleNamespace(binding=bound, files=named if changed is None else changed)
    hits = checks.BUILTINS[bound.settings["builtin"]](item, Tree(files))
    return sorted((hit.path, hit.line, hit.message) for hit in hits)


def test_catalogue_holds_the_playwright_pair():
    for rule_id in (DRIFT, LITERAL):
        (pair,) = pairs_of(binding(rule_id).settings, rule_id)
        assert (pair.name, pair.ecosystem, pair.package) == ("playwright", "npm", "@playwright/test")
        assert copy_versions(f"FROM mcr.microsoft.com/playwright:v{SOURCE}-jammy", pair) == [SOURCE]


@pytest.mark.parametrize(
    ("entry", "error"),
    [
        ({"name": "p", "copy": COPY}, "missing key 'source'"),
        ({"name": "p", "source": {"ecosystem": "npm", "package": "x"}}, "missing key 'copy'"),
        ({"name": "p", "source": {"package": "x"}, "copy": COPY}, "missing key 'ecosystem'"),
        ({"name": "p", "source": {"ecosystem": "npm"}, "copy": COPY}, "missing key 'package'"),
        ({"source": {"ecosystem": "npm", "package": "x"}, "copy": COPY}, "missing key 'name'"),
        ({"name": "p", "source": {"ecosystem": "cargo", "package": "x"}, "copy": COPY}, "ecosystem 'cargo'"),
        ({"name": "p", "source": {"ecosystem": "npm", "package": "x"}, "copy": "img:latest"}, "exactly once"),
    ],
)
def test_pair_without_source_or_copy_is_refused(entry, error):
    with pytest.raises(QualityError, match=error):
        pairs_of({"sources": SOURCES, "pairs": [entry]}, "enforcer")


def test_npm_versions_read_every_install_of_the_package():
    tree = Tree(
        {
            "a/package-lock.json": lockfile(SOURCE),
            "b/package-lock.json": '{"packages": {"node_modules/x/node_modules/@playwright/test": {"version": "1.2.3"}}}',
            "c/package-lock.json": "{broken",
        }
    )
    assert npm_versions(tree, "a/package-lock.json", "@playwright/test") == {SOURCE}
    assert npm_versions(tree, "b/package-lock.json", "@playwright/test") == {"1.2.3"}
    assert npm_versions(tree, "a/package-lock.json", "playwright") == set()
    assert npm_versions(tree, "c/package-lock.json", "@playwright/test") == set()


def test_pip_versions_read_exact_pins_only():
    tree = Tree({"requirements.txt": "Play_Wright==1.65.1\nother>=1.0\n", "dev-requirements.txt": "play-wright>=1.0\n"})
    assert pip_versions(tree, "requirements.txt", "play-wright") == {SOURCE}
    assert pip_versions(tree, "dev-requirements.txt", "play-wright") == set()


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        (f"ARG BASE=mcr.microsoft.com/playwright:v{STALE}-jammy", [STALE]),
        (f"a=mcr.microsoft.com/playwright:v{STALE} b=mcr.microsoft.com/playwright:v{SOURCE}", [STALE, SOURCE]),
        ('base="mcr.microsoft.com/playwright:v${version}-jammy"', []),
        ("mcr.microsoft.com/playwright:v1.64.1.2", []),
        ("mcr.microsoft.com/playwright:latest", []),
        ("mcr.microsoft.com/playwright:v1.65.1-beta.1-jammy", ["1.65.1-beta.1"]),
        ("mcr.microsoft.com/playwright:v1.65.1-preview.1-jammy", ["1.65.1-preview.1"]),
        ("mcr.microsoft.com/playwright:v1.65.1-custom.1-noble", ["1.65.1-custom.1"]),
    ],
)
def test_copy_versions_read_image_tags(line, expected):
    (pair,) = pairs_of(binding(DRIFT).settings, DRIFT)
    assert copy_versions(line, pair) == expected


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        (f"NODE_VERSION := {NODE}", [("node_version", NODE)]),
        (f"  node-version: '{NODE}'", [("node_version", NODE)]),
        (f'"node": "{NODE}"', [("node", NODE)]),
        (f"FROM node:{NODE}-alpine AS build", [("node", NODE)]),
        ("pip install requests==2.32.3", [("requests", "2.32.3")]),
        ("npm install -g @playwright/test@1.65.1", [("playwright/test", SOURCE)]),
        ("      - uses: actions/checkout@v4.1.1", []),
        ("        uses: actions/checkout@v4.1.1", []),
        ("version 1.2.3 and 1.2.3.4", []),
        ("base=img:v${version}", []),
        (f"NODE_VERSION={NODE}-rc.1", [("node_version", f"{NODE}-rc.1")]),
        (f"NODE_VERSION={NODE}-snapshot", [("node_version", f"{NODE}-snapshot")]),
        (f"FROM node:{NODE}-alpine3.19", [("node", NODE)]),
        (f"FROM node:{NODE}-bookworm-slim", [("node", NODE)]),
    ],
)
def test_named_versions(line, expected):
    assert named_versions(line) == expected


def codenames() -> list:
    """
    Returns:
        The names each pattern of coding.distro-codename-tag lists.
    """
    rule = next(rule for rule in load(RULES).rules if rule.id == "coding.distro-codename-tag")
    return [re.search(r"\(\?:((?:[a-z]+\|){3,}[a-z]+)\)", pattern)[1].split("|") for pattern in rule.enforcer["yaml"]["pattern"]]


def test_a_version_ends_before_every_codename_the_tag_rule_knows():
    tags, values = codenames()
    assert tags == values
    assert [named_versions(f"FROM node:{NODE}-{name}") for name in tags] == [[("node", NODE)]] * len(tags)


def test_spot_drift_names_each_drifted_copy():
    hits = run(DRIFT, literal_state(SOURCE, STALE), None)
    assert [(path, message) for path, _line, message in hits] == [
        (path, f"{STALE} against {SOURCE}") for path in sorted(COPIES)
    ]


def test_spot_literal_reports_equal_literals():
    assert run(DRIFT, literal_state(SOURCE, SOURCE), None) == []
    assert [path for path, _line, _message in run(LITERAL, literal_state(SOURCE, SOURCE), None)] == sorted(COPIES)


def test_derived_copies_are_clean():
    assert run(DRIFT, derived_state(), None) == []
    assert run(LITERAL, derived_state(), None) == []


def test_spot_rules_skip_a_tree_without_the_source():
    tree = {path: text for path, text in literal_state(SOURCE, STALE).items() if path != LOCKFILE}
    assert run(DRIFT, tree, None) == []
    assert run(LITERAL, tree, None) == []


def test_spot_copies_outside_the_run_count_once_the_source_changes():
    tree = literal_state(SOURCE, STALE)
    assert [path for path, _line, _message in run(DRIFT, tree, ["env.example"])] == ["env.example"]
    assert [path for path, _line, _message in run(DRIFT, tree, [LOCKFILE])] == sorted(COPIES)


def test_duplicate_literal_reports_a_repeat_across_build_files():
    hits = run(DUPLICATE, duplicate_state(True), None)
    assert hits == [(".github/workflows/ci.yml", 3, f"node_version {NODE}"), ("Makefile", 1, f"node_version {NODE}")]
    assert run(DUPLICATE, duplicate_state(True), ["Makefile"]) == [("Makefile", 1, f"node_version {NODE}")]


def test_duplicate_literal_ignores_changelogs_and_lockfiles():
    assert run(DUPLICATE, duplicate_state(False), None) == []
