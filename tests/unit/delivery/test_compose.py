import time

import pytest

from quality.adapters.builtin import run_builtin
from quality.generic.delivery import compose
from tests.unit.deep.support import bound_of, snapshot_of

SIZE = 200_000
SECONDS = 10
BASE = "services:\n  web:\n    image: web:1\n"


def rows(root, rule: str, files: dict, checked: list) -> list:
    item = bound_of(rule, "builtin", dict.fromkeys(checked, "yaml"))
    return sorted((hit.path, hit.line) for hit in run_builtin(item, snapshot_of(root, files), {}))


def mounting(*sources: str) -> str:
    return "services:\n  web:\n    volumes:\n" + "".join(f"      - {source}\n" for source in sources)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("services:\n  a:\n    build:\n      context: .\n      network: host\n", [5]),
        ("services:\n  a:\n    build:\n      context: .\n      network: default\n", []),
        ("services:\n  a:\n    network_mode: host\n    build: .\n", []),
        ("x-build: &b\n  network: host\nservices:\n  a: {build: *b}\n  c: {build: {<<: *b, context: .}}\n  d: {build: {<<: *b, network: none}}\n", [2]),
        ("services:\n  a: &a\n    build: {network: host}\n    <<: *a\n", [3]),
        ("services: [a]\n", []),
        ("services:\n  a:\n  b: text\n", []),
        ("services:\n  a: [\n", []),
        ("jobs:\n  services:\n    a: {build: {network: host}}\n", []),
        ("services: " + "[" * SIZE, []),
    ],
    ids=["host", "other", "at-run-time", "merged", "merge-cycle", "list", "empty", "broken", "nested", "deep"],
)
def test_a_build_asks_for_the_network_of_the_host(text, expected):
    assert compose.host_network_builds(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("a: ^/x$\n", [1]),
        ("a: ^/x$$\n", []),
        ("a: $A ${B:-c}\n", []),
        ("a: $(date) and $1\n", [1]),
        ("a: $$$\n", [1]),
        ("a: b  # costs 5$\n# 6$\n", []),
        ("a: 'x # y$'\n", [1]),
    ],
    ids=["anchor", "doubled", "variable", "command", "odd", "comment", "quoted-hash"],
)
def test_a_dollar_that_opens_no_variable(text, expected):
    assert compose.bare_dollars(text) == expected


def test_only_a_compose_file_is_read_for_dollars(tmp_path):
    files = {
        "compose.yml.j2": "{% include 'base' %}\ncommand: ^/{{ a | regex_replace('b$', '') }}$\n",
        "infra.yml": "services:\n  a:\n    image: a:1\n    command: ^a$\n",
        "tasks.yml": "- shell: grep a$ b\n",
        "services.yaml": "services:\n  App:\n    arguments: [^a$]\n",
    }
    assert rows(tmp_path, "coding.compose-bare-dollar", files, list(files)) == [("compose.yml.j2", 2), ("infra.yml", 4)]


@pytest.mark.parametrize(
    ("source", "missing"),
    [
        ("./conf/app.conf:/app.conf:ro", False),
        ("./conf:/conf", False),
        (".:/src", False),
        ("./gone.conf:/app.conf", True),
        ("./conf/../gone:/app", True),
        ("../sibling:/app", True),
        ("../..:/workspaces", False),
        ("data:/data", False),
        ("/etc/hosts:/etc/hosts", False),
        ("~/.ssh:/ssh", False),
        ("./cache/a:/a", False),
        ("./conf/made/a:/a", False),
        ("${ROOT}/conf:/conf", False),
        ("${ROOT}/gone:/gone", True),
        ("$ROOT/gone:/gone", True),
        ("${UNKNOWN}/gone:/gone", False),
        ("./${UNKNOWN:-gone}:/gone", False),
        ('"${ROOT:?run: make}/gone:/gone"', True),
        ("{type: bind, source: conf, target: /a}", False),
        ("{type: bind, source: gone, target: /a}", True),
        ("{type: volume, source: gone, target: /a}", False),
        ("./gone", False),
        ("[a]", False),
        ("./linked/a:/a", False),
    ],
)
def test_a_relative_mount_names_what_the_repository_holds(tmp_path, source, missing):
    files = {
        "compose.yml": mounting(source),
        "conf/app.conf": "a\n",
        "conf/.gitignore": "/made/\n",
        ".gitignore": "cache/\n",
        ".env": "ROOT=.\n",
    }
    snapshot = snapshot_of(tmp_path, files)
    snapshot.irregular.add("linked")
    item = bound_of("coding.compose-bind-missing", "builtin", {"compose.yml": "yaml"})
    assert [hit.line for hit in run_builtin(item, snapshot, {})] == ([4] if missing else [])


def test_a_mount_may_start_from_every_folder_above_its_file(tmp_path):
    files = {"deploy/a/compose.yml": mounting("./here:/a", "./deploy/there:/b", "./gone:/c"), "deploy/a/here": "a\n", "deploy/there": "a\n"}
    assert rows(tmp_path, "coding.compose-bind-missing", files, ["deploy/a/compose.yml"]) == [("deploy/a/compose.yml", 6)]


def test_an_override_extends_only_what_a_compose_file_defines(tmp_path):
    override = "services:\n  web: {tty: true}\n  gone: {tty: true}\n  own: {build: .}\n  other: {extends: {file: a.yml, service: b}}\n"
    files = {"compose.yml": BASE, "dev/gpu.override.yml": override, "app.yml": "services:\n  gone: {public: true}\n"}
    assert rows(tmp_path, "coding.compose-override-undefined", files, list(files)) == [("dev/gpu.override.yml", 3)]
    assert rows(tmp_path / "alone", "coding.compose-override-undefined", {"compose.override.yml": override}, ["compose.override.yml"]) == []


@pytest.mark.parametrize(
    "text",
    [
        "services:\n  a:\n    volumes: &v [" + "./gone:/a, " * (SIZE // 11) + "]\n" + "".join(f"  s{number}: {{volumes: *v}}\n" for number in range(SIZE // 100)),
        "x0: &x0 {tty: true}\n" + "".join(f"x{number}: &x{number} {{<<: [*x{number - 1}, *x{number - 1}]}}\n" for number in range(1, SIZE // 100)) + "services:\n  a: *x1999\n",
        "services:\n  a:\n    volumes: ['" + "${" * (SIZE // 2) + "']\n",
        "services:\n  a:\n    volumes: ['" + "./" * (SIZE // 2) + "x:/a']\n",
    ],
    ids=["shared-list", "merge-bomb", "variables", "long-path"],
)
def test_a_hostile_compose_file_takes_linear_time(tmp_path, text):
    started = time.monotonic()
    assert len(rows(tmp_path, "coding.compose-bind-missing", {"compose.yml": text}, ["compose.yml"])) <= 1
    compose.host_network_builds(text)
    compose.bare_dollars(text)
    assert time.monotonic() - started < SECONDS
