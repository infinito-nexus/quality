import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

from quality import QualityError
from quality.declared import pinfile
from quality.declared.pins import Pin, discover
from tests.unit.deep.support import snapshot_of
from tests.unit.stubs import install_stub

SERVICE = Path(__file__).resolve().parents[3] / "service"
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
PINS_FILE = ".quality/pins.yml"
SERVICES = "roles/app/meta/services.yml"
DOCKERFILE = (
    "FROM python:3.12-slim AS build\n"
    "FROM build\n"
    "FROM scratch\n"
    "FROM ${BASE}\n"
    "FROM --platform=linux/amd64 ghcr.io/org/tool:1.0@sha256:abc AS tool\n"
)
TEMPLATE = (
    "{# FROM hidden:1 #}\n"
    "FROM {{ base }}\n"
    "FROM alpine:{{ tag }}\n"
    "{% if slim %}FROM debian:13{% endif %}\n"
    "{% if a %}\n"
    "FROM alpine:3.20 AS run\n"
    "{% endif %}\n"
)
COMPOSE = "services:\n  app:\n    image: nginx:1.27\n  db:\n    image: ${DB_IMAGE}\n  web:\n    build: .\n"
WORKFLOW = (
    "on: push\n"
    "jobs:\n"
    "  build:\n"
    "    container: node:20\n"
    "    steps:\n"
    "      - uses: actions/checkout@v4\n"
    "      - uses: ./local\n"
    "      - uses: docker://alpine:3.20\n"
    "      - uses: actions/cache@${{ matrix.ref }}\n"
    "  test:\n"
    "    container:\n"
    "      image: python:3.12\n"
    "  call:\n"
    "    uses: org/repo/.github/workflows/x.yml@0123abc\n"
)
SERVICES_TEXT = (
    "app:\n"
    "  image: python\n"
    "  # nocheck: docker-version  held for a dependency\n"
    "  version: \"3.12-slim\"\n"
    "db:\n"
    "  image: postgres:16\n"
    "web:\n"
    "  image: nginx\n"
    "  version: \"{{ nginx_version }}\"\n"
)
PINS_TEXT = (
    "sources:\n"
    "  - files: [roles/*/meta/services.yml]\n"
    "    image: image\n"
    "    version: version\n"
    "waiver: 'nocheck:\\s*docker-version'\n"
)


def pins_of(root, files: dict) -> list:
    snapshot = snapshot_of(root, files)
    return discover(snapshot, snapshot.paths())


def test_dockerfile_pins_skip_stages_scratch_and_arguments(tmp_path):
    assert pins_of(tmp_path, {"Dockerfile": DOCKERFILE}) == [
        Pin("Dockerfile", 1, "dockerfile", "python", "3.12-slim", None, False),
        Pin("Dockerfile", 5, "dockerfile", "ghcr.io/org/tool", "1.0", "sha256:abc", False),
    ]


def test_a_dockerfile_template_is_masked_before_it_is_read(tmp_path):
    assert pins_of(tmp_path, {"Containerfile.base.j2": TEMPLATE}) == [
        Pin("Containerfile.base.j2", 6, "dockerfile", "alpine", "3.20", None, False),
    ]


def test_heredoc_bodies_hold_no_instructions(tmp_path):
    text = (
        "FROM alpine:3.20\n"
        "COPY <<EOF /example.Dockerfile\n"
        "FROM phantom:1\n"
        "EOF\n"
        "RUN cat <<-'END' >/x && echo $((1<<2))\n"
        "\tFROM ghost:2\n"
        "\tEND\n"
        "FROM debian:13\n"
    )
    assert pins_of(tmp_path, {"Dockerfile": text}) == [
        Pin("Dockerfile", 1, "dockerfile", "alpine", "3.20", None, False),
        Pin("Dockerfile", 8, "dockerfile", "debian", "13", None, False),
    ]


def test_only_run_copy_and_add_open_heredocs(tmp_path):
    text = 'FROM alpine:3.20\nLABEL description=" <<EOF "\nFROM debian:13\n'
    assert pins_of(tmp_path, {"Dockerfile": text}) == [
        Pin("Dockerfile", 1, "dockerfile", "alpine", "3.20", None, False),
        Pin("Dockerfile", 3, "dockerfile", "debian", "13", None, False),
    ]


def test_only_an_exact_delimiter_closes_a_heredoc(tmp_path):
    text = (
        "FROM alpine:3.20\n"
        "COPY <<EOF /payload\n"
        "  EOF\n"
        "FROM phantom:1\n"
        "EOF\n"
        "RUN <<-END\n"
        "\t\tFROM phantom:2\n"
        "\tEND\r\n"
        "FROM debian:13\n"
    )
    assert pins_of(tmp_path, {"Dockerfile": text}) == [
        Pin("Dockerfile", 1, "dockerfile", "alpine", "3.20", None, False),
        Pin("Dockerfile", 9, "dockerfile", "debian", "13", None, False),
    ]


def test_onbuild_heredocs_hold_no_instructions(tmp_path):
    text = "FROM alpine:3.20\nONBUILD COPY <<EOF /payload\nFROM phantom:1\nEOF\nFROM debian:13\n"
    assert pins_of(tmp_path, {"Dockerfile": text}) == [
        Pin("Dockerfile", 1, "dockerfile", "alpine", "3.20", None, False),
        Pin("Dockerfile", 5, "dockerfile", "debian", "13", None, False),
    ]


def test_a_continued_from_is_one_instruction(tmp_path):
    text = (
        "FROM \\\n"
        "  alpine:3.20 AS build\n"
        "FROM build\n"
        "FROM --platform=linux/amd64 \\\n"
        "# the base\n"
        "  debian:13\n"
    )
    assert pins_of(tmp_path, {"Dockerfile": text}) == [
        Pin("Dockerfile", 1, "dockerfile", "alpine", "3.20", None, False),
        Pin("Dockerfile", 4, "dockerfile", "debian", "13", None, False),
    ]


def test_a_masked_image_keeps_its_stage_alias(tmp_path):
    assert pins_of(tmp_path, {"Containerfile.base.j2": "FROM {{ base }} AS build\nFROM build\n"}) == []


def test_an_aliased_image_is_found_under_its_service(tmp_path):
    text = "x-image: &img nginx:1.27\nservices:\n  app:\n    image: *img\n  web:\n    image: *img\n"
    assert pins_of(tmp_path, {"compose.yml": text}) == [
        Pin("compose.yml", 1, "compose", "nginx", "1.27", None, False),
    ]


def test_an_aliased_service_is_walked_under_services(tmp_path):
    text = "x-service: &app\n  image: nginx:1.27\nservices:\n  app: *app\n  web: *app\n"
    assert pins_of(tmp_path, {"compose.yml": text}) == [
        Pin("compose.yml", 2, "compose", "nginx", "1.27", None, False),
    ]


def test_merge_keys_give_a_service_its_inherited_image(tmp_path):
    text = (
        "x-base: &base\n"
        "  image: nginx:1.27\n"
        "x-other: &other\n"
        "  image: redis:7\n"
        "services:\n"
        "  app:\n"
        "    <<: *base\n"
        "  multi:\n"
        "    <<: [*other, *base]\n"
        "  own:\n"
        "    <<: *base\n"
        "    image: nginx:1.28\n"
    )
    assert pins_of(tmp_path, {"compose.yml": text}) == [
        Pin("compose.yml", 2, "compose", "nginx", "1.27", None, False),
        Pin("compose.yml", 4, "compose", "redis", "7", None, False),
        Pin("compose.yml", 12, "compose", "nginx", "1.28", None, False),
    ]


def test_an_alias_cycle_is_left_to_the_syntax_rules(tmp_path):
    assert pins_of(tmp_path, {"compose.yml": "services:\n  app: {image: 'nginx:1.27'}\n  loop: &loop\n    self: *loop\n"}) == []


def test_an_alias_bomb_stays_bounded(tmp_path):
    levels = ["l0: &l0 [" + ", ".join(["x"] * 10) + "]"]
    levels += [f"l{n}: &l{n} [" + ", ".join([f"*l{n - 1}"] * 10) + "]" for n in range(1, 9)]
    bomb = "\n".join(levels) + "\nservices:\n  app: *l8\n"
    assert pins_of(tmp_path, {"compose.yml": bomb}) == []


def test_compose_pins_skip_variables(tmp_path):
    assert pins_of(tmp_path, {"docker-compose.prod.yml": COMPOSE}) == [
        Pin("docker-compose.prod.yml", 3, "compose", "nginx", "1.27", None, False),
    ]


def test_workflow_pins_cover_containers_and_uses(tmp_path):
    path = ".github/workflows/ci.yml"
    assert pins_of(tmp_path, {path: WORKFLOW}) == [
        Pin(path, 4, "workflow-container", "node", "20", None, False),
        Pin(path, 6, "workflow-uses", "actions/checkout", "v4", None, False),
        Pin(path, 8, "workflow-container", "alpine", "3.20", None, False),
        Pin(path, 12, "workflow-container", "python", "3.12", None, False),
        Pin(path, 14, "workflow-uses", "org/repo/.github/workflows/x.yml", "0123abc", None, False),
    ]


def test_without_a_pins_file_only_builtin_discovery_runs(tmp_path):
    assert pins_of(tmp_path, {SERVICES: SERVICES_TEXT, "notes.yml": "image: nginx:1.27\n"}) == []


def test_the_pins_file_adds_its_keys_and_waiver(tmp_path):
    files = {SERVICES: SERVICES_TEXT, PINS_FILE: PINS_TEXT, "other/meta/services.yml": SERVICES_TEXT}
    assert pins_of(tmp_path, files) == [
        Pin(SERVICES, 4, "declared", "python", "3.12-slim", None, True),
        Pin(SERVICES, 6, "declared", "postgres", "16", None, False),
    ]


def test_the_waiver_also_marks_builtin_pins(tmp_path):
    files = {"Dockerfile": "# nocheck: docker-version  base\n\nFROM alpine:3.20\n", PINS_FILE: PINS_TEXT}
    assert pins_of(tmp_path, files) == [Pin("Dockerfile", 3, "dockerfile", "alpine", "3.20", None, True)]


def test_a_waiver_that_repeats_a_repeat_costs_no_more_than_a_plain_one(tmp_path):
    text = "# " + "a" * 5_000 + "!\nFROM alpine:3.20\n"
    declared = PINS_TEXT.replace("nocheck:\\s*docker-version", "(a+)+$")
    assert pins_of(tmp_path, {"Dockerfile": text, PINS_FILE: declared}) == [Pin("Dockerfile", 2, "dockerfile", "alpine", "3.20", None, False)]


def test_a_source_with_many_stars_costs_no_more_than_a_plain_one(tmp_path):
    long_name = "a" * 200
    declared = PINS_TEXT.replace("roles/*/meta/services.yml", long_name + ", '*a" + "*a" * 20 + "*b'")
    assert pins_of(tmp_path, {long_name: SERVICES_TEXT, PINS_FILE: declared}) == [
        Pin(long_name, 4, "declared", "python", "3.12-slim", None, True),
        Pin(long_name, 6, "declared", "postgres", "16", None, False),
    ]


def test_a_waiver_that_costs_too_much_on_the_lines_read_stops_the_check(tmp_path, monkeypatch):
    monkeypatch.setattr(pinfile, "MARKER_WORK", 200)
    text = "# abcdefghijklmnopqrstuvwxyz\nFROM alpine:3.20\n"
    with pytest.raises(QualityError, match="waiver costs more than 200 steps on the lines of this repository"):
        pins_of(tmp_path, {"Dockerfile": text, PINS_FILE: PINS_TEXT.replace("nocheck:", "[a-z]{40}")})


@pytest.mark.parametrize("mark", ["\r", "\u2028"], ids=["CR", "LS"])
def test_a_pin_behind_the_last_line_break_git_knows_is_not_waived(tmp_path, mark):
    files = {"compose.yml": COMPOSE.replace("\n", mark), PINS_FILE: PINS_TEXT}
    assert [(pin.line, pin.waived) for pin in pins_of(tmp_path, files)] == [(3, False)]


@pytest.mark.parametrize(
    "text",
    [
        "- files: [a]\n",
        "waiver: x\n",
        "sources: []\n",
        "sources: [{image: image}]\n",
        "sources: [{files: [a.yml]}]\n",
        "sources: [{files: [a.yml], image: [x]}]\n",
        "sources: [{files: [a.yml], version: version, tag: tag}]\n",
        "sources: [{files: [a.yml], version: version, updater: update}]\n",
        "sources: [{files: [a.yml], version: version}]\nwaiver: '['\n",
        "sources: [\n",
    ],
)
def test_a_malformed_pins_file_is_refused(tmp_path, text):
    with pytest.raises(QualityError, match=r"^\.quality/pins\.yml"):
        pins_of(tmp_path, {PINS_FILE: text, "Dockerfile": "FROM alpine:3.20\n"})


def service_pins(root) -> list:
    paths = [*SERVICE.glob("*/Dockerfile"), SERVICE / "compose.yml"]
    return pins_of(root, {path.relative_to(SERVICE).as_posix(): path.read_text(encoding="utf-8") for path in paths})


def unpinned(pins: list) -> list:
    return [pin for pin in pins if pin.version is None or DIGEST.fullmatch(pin.digest or "") is None]


def test_a_service_dockerfile_names_each_base_image_once_by_tag_and_digest(tmp_path):
    pins = [pin for pin in service_pins(tmp_path) if pin.origin == "dockerfile"]
    assert {SERVICE / pin.path for pin in pins} == set(SERVICE.glob("*/Dockerfile"))
    assert unpinned(pins) == []
    assert len({(pin.path, pin.name) for pin in pins}) == len(pins)


def test_the_dev_stack_names_a_base_image_by_tag_and_digest_too(tmp_path):
    pins = service_pins(tmp_path)
    base_images = {pin.name for pin in pins if pin.origin == "dockerfile"}
    assert unpinned([pin for pin in pins if pin.origin == "compose" and pin.name in base_images]) == []


@pytest.mark.needs("make")
def test_make_up_builds_each_image_the_dev_stack_never_pulls_before_it_starts(tmp_path):
    services = yaml.safe_load((SERVICE / "compose.yml").read_text(encoding="utf-8"))["services"]
    built = {service["image"] for service in services.values() if "build" in service}
    never_pulled = {name: service["image"] for name, service in services.items() if service.get("pull_policy") == "never"}
    assert never_pulled["state"] == services["launcher"]["image"]
    assert set(never_pulled.values()) <= built

    (tmp_path / "db" / "bundle").mkdir(parents=True)
    (tmp_path / "db" / "bundle" / "manifest.json").write_text("{}", encoding="utf-8")
    install_stub(tmp_path / "bin", "docker", "shell/tool.sh", {"log": tmp_path / "calls", "log_format": "args"})
    places = [f"QUALITY_DEV_DB={tmp_path / 'db'}", f"WEB_SECRET={tmp_path / 'secret'}", f"DEV_CONFIG={tmp_path / 'config.json'}"]
    env = {"PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}", "HOME": str(tmp_path)}
    subprocess.run(["make", "up", *places], cwd=SERVICE.parent, env=env, capture_output=True, text=True, check=True)
    calls = [line.split() for line in (tmp_path / "calls").read_text(encoding="utf-8").splitlines()]
    assert [call[-1] if "up" not in call else "up" for call in calls] == ["build", "up"]
