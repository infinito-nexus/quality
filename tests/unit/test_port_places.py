import time

import pytest

from quality import QualityError
from quality.declared.ports import BOUNDS, PATH, port_sources
from quality.port.checks import port_message, unit
from quality.port.places import line_ports, port_places, source_ports
from quality.ruledata import BUILTIN, gitignore_spec
from tests.unit.deep.support import binding, snapshot_of

SERVICES = "ports:\n  internal:\n    http: 8080\n"
LIMITS = binding("clean.duplicate-port", BUILTIN).settings["declared_globs"]


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("EXPOSE 8080 9090/udp", [8080, 9090]),
        ("docker run -p 8080:80 img", [80, 8080]),
        ("docker run --publish=127.0.0.1:8443:443 img", [443, 8443]),
        ("docker run -p ${PORT}:80 img", [80]),
        ('      - "8080:80"', [80, 8080]),
        ('      - "127.0.0.1:${DEV_PORT:?set it}:8080"', [8080]),
        ("PORT=8080", [8080]),
        ("HTTP_PORT: 8081", [8081]),
        ("server.port = 9000", [9000]),
        ("listenPort: 7000", [7000]),
        ("        published: 8080", [8080]),
        ("url: http://app:8080/health", [8080]),
        ("curl localhost:3000", [3000]),
        ("DATABASE_URL=postgres://app:secret@db:5432/app", [5432]),
        ("CMD uvicorn app:app --host 0.0.0.0 --port 8000", [8000]),
        ('CMD ["uvicorn", "app:app", "--port", "8001"]', [8001]),
        ("ENV PORT 8082", [8082]),
        ("    listen 8083;", [8083]),
        ("    uses: docker://postgres:16", []),
        ("PORT := 8084", [8084]),
        ("export HTTP_PORT ?= 8085", [8085]),
        ("    image: redis:7 # listens on port 6379", []),
        ("EXPOSE 80 # was 443", [80]),
        ("url: http://app:8086/#top", [8086]),
        ("DATABASE_URL=postgres://app:12345@db/app", []),
        ("FROM docker-image://node:22 AS base", []),
        ("EXPOSE ${PORT:-8080} 9091", [9091]),
        ("ListenPort = 51820", [51820]),
        ("iptables -A INPUT -p tcp --dport 8087 -j ACCEPT", [8087]),
        ("DATABASE_URL=postgres://admin:2468-secret@db/x", []),
        ("DATABASE_URL=postgres://port:12345@db/app", []),
        ("URL=http://app:8088?next=user@db:5432", [8088]),
        ("docker://localhost:5000/image", []),
        ("URL=${URL:-http://localhost:8089/}", []),
        ("report: 50", []),
        ("viewport: 1280", []),
        ("image: postgres:16", []),
        ("PORT=${PORT:-8080}", []),
        ("port: 99999", []),
        ("# e.g. http://localhost:8080", []),
        ("; port = 8080", []),
    ],
    ids=[
        "expose",
        "publish",
        "publish-address",
        "publish-variable-host",
        "compose-item",
        "compose-variable-host",
        "env-key",
        "prefixed-key",
        "dotted-key",
        "camel-key",
        "long-syntax",
        "url",
        "localhost",
        "url-credentials",
        "flag-space",
        "flag-exec-form",
        "env-space",
        "listen",
        "docker-image-tag",
        "make-assignment",
        "make-conditional",
        "trailing-comment",
        "expose-trailing-comment",
        "url-fragment",
        "numeric-password",
        "buildkit-image-tag",
        "expose-variable-default",
        "pascal-key",
        "iptables-flag",
        "password-with-dash",
        "user-named-port",
        "userinfo-stops-at-query",
        "registry-of-an-image",
        "url-default",
        "word-ending-in-port",
        "viewport",
        "image-tag",
        "variable-default",
        "out-of-range",
        "hash-comment",
        "semicolon-comment",
    ],
)
def test_line_ports_names_the_ports_of_a_port_context(line, expected):
    assert line_ports(line) == expected


DEFINE = "define it once in an env file, ARG or ENV and reference it"


@pytest.mark.parametrize(
    ("path", "row", "rows", "expected"),
    [
        ("a.conf", 1, {name: [1] for name in ("a.conf", "b.conf", "c.conf", "d.conf", "e.conf")}, "also in b.conf, c.conf, d.conf and 1 more"),
        ("Dockerfile", 2, {"Dockerfile": [2, 3, 4]}, "also on lines 3, 4"),
        ("Dockerfile", 2, {"Dockerfile": [2, 3], "x.conf": [1]}, "also on line 3 and in x.conf"),
    ],
    ids=["other-files", "same-file", "both"],
)
def test_a_message_names_the_other_lines_and_files(path, row, rows, expected):
    assert port_message(80, path, row, rows, []) == f"port 80 {expected}; {DEFINE}"


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("roles/a/meta/services.yml", "roles/a/"),
        ("ansible/roles/web/templates/compose.yml.j2", "ansible/roles/web/"),
        ("Dockerfile", ""),
        ("myroles/a/Dockerfile", ""),
        ("roles/Dockerfile", ""),
    ],
)
def test_unit_names_the_role_directory_of_a_path(path, expected):
    assert unit(path) == expected


def test_a_message_names_the_env_file_that_defines_the_port():
    rows = {"app.env": [1], "Dockerfile": [2, 3]}
    assert port_message(80, "Dockerfile", 2, rows, ["app.env"]) == "port 80 is defined in app.env; reference it from there"


@pytest.mark.parametrize(
    ("line", "read"),
    [
        ("    http: 8080", [8080]),
        ("pids_limit: 64 # tasks", [64]),
        ("  'web': \"8081\"", [8081]),
        ("PORT=8082", [8082]),
        ("url: http://app:8083/x", [8083]),
        ("  - 8084", []),
        ("version: 1.2", []),
        ("http: 99999", []),
        ("# http: 8085", []),
    ],
    ids=["nested-key", "trailing-comment", "quoted", "env-key", "url", "bare-item", "decimal", "out-of-range", "comment"],
)
def test_a_declared_source_also_reads_a_number_a_key_assigns(line, read):
    assert source_ports(line) == read
    assert set(line_ports(line)) <= set(read)


def test_a_key_assigned_number_is_a_port_only_in_a_declared_source():
    assert line_ports("    http: 8080") == []
    assert source_ports("    http: 8080") == [8080]


def test_a_repository_without_port_settings_declares_no_source(tmp_path):
    assert port_sources(snapshot_of(tmp_path, {"meta/services.yml": SERVICES}), LIMITS) == []


def test_a_repository_declares_its_own_port_sources(tmp_path):
    snapshot = snapshot_of(tmp_path, {PATH: "sources:\n  - meta/services.yml\n  - roles/*/vars/*.yml\n"})
    assert port_sources(snapshot, LIMITS) == ["meta/services.yml", "roles/*/vars/*.yml"]


@pytest.mark.parametrize(
    "text",
    ["sources: meta/services.yml\n", "sources: []\n", "sources:\n  - ''\n", "{}\n", "sources: [a]\nfiles: [b]\n"],
    ids=["scalar", "empty", "empty-glob", "missing", "unknown-key"],
)
def test_malformed_port_settings_stop_the_check(tmp_path, text):
    with pytest.raises(QualityError):
        port_sources(snapshot_of(tmp_path, {PATH: text}), LIMITS)


@pytest.mark.parametrize(
    "glob",
    ["*a" * 6 + "*b", "a/**/" * 3 + "b", "x" * 300, "*****a*b", "**/" + "*a*a/" * 8 + "**/*a*b"],
    ids=["stars", "recursive", "long", "star run", "segments between recursive"],
)
def test_a_glob_that_backtracks_on_a_path_stops_the_check(tmp_path, glob):
    with pytest.raises(QualityError, match="sources glob"):
        port_sources(snapshot_of(tmp_path, {PATH: f"sources:\n  - '{glob}'\n"}), LIMITS)


@pytest.mark.parametrize("bound", BOUNDS)
def test_a_missing_glob_bound_stops_the_check(tmp_path, bound):
    limits = {key: value for key, value in LIMITS.items() if key != bound}
    with pytest.raises(QualityError, match=bound):
        port_sources(snapshot_of(tmp_path, {PATH: "sources:\n  - meta/services.yml\n"}), limits)


def test_the_globs_of_a_real_layout_stay_declarable_and_match_fast(tmp_path):
    globs = ["**/compose*.yml", "roles/*/meta/services.yml", "config/**/*.env", "!**/*.local.env"]
    snapshot = snapshot_of(tmp_path, {PATH: "sources:\n" + "".join(f"  - '{glob}'\n" for glob in globs)})
    start = time.perf_counter()
    spec = gitignore_spec(port_sources(snapshot, LIMITS))
    assert spec.match_file("roles/web/meta/services.yml")
    assert not spec.match_file("a" * 200)
    assert time.perf_counter() - start < 1


def test_a_declared_source_places_the_port_a_key_assigns(tmp_path):
    files = {"meta/services.yml": SERVICES, "Dockerfile": "EXPOSE 8080\n"}
    snapshot = snapshot_of(tmp_path, files)
    declared = port_places(snapshot, sorted(files), gitignore_spec(["meta/services.yml"]))
    undeclared = port_places(snapshot, sorted(files), gitignore_spec([]))
    assert declared == {8080: {"Dockerfile": [1], "meta/services.yml": [3]}}
    assert undeclared == {8080: {"Dockerfile": [1]}}
