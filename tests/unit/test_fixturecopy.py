import json
from pathlib import Path

import pytest

from quality import fixturecopy
from quality.fixturecopy import fixture_copies
from quality.ruledata import FIXTURE_COPY, load, locate
from quality.waivers import finding_notes
from tests.unit.deep.support import snapshot_of

DATA = load(locate(str(Path(__file__).resolve().parents[2] / "rules")))
STATIC = "roles/runner/files/entrypoint.sh"
SCRIPT = 'set -eu\nexport HOME=/home/runner\nexec runner "$@"\n'
CHANGED = SCRIPT.replace("eu", "ex")
SHEBANG = f"#!/bin/sh\n{SCRIPT}"
BOM = chr(0xFEFF)
JSON_FIXTURE = "tests/fixtures/github.json"
YAML_FIXTURE = "tests/fixtures/github.yml"
RAW_FIXTURE = "tests/fixtures/entrypoint.txt"


def json_holding(text: str) -> str:
    return '{\n  "name": "runner",\n  "entrypoint": ' + json.dumps(text) + "\n}\n"


def yaml_holding(text: str) -> str:
    body = "".join(f"  {line}\n" for line in text.strip().splitlines())
    return f"name: runner\nentrypoint: |\n{body}"


def copies(root: Path, files: dict, changed: set | None) -> list:
    return sorted((hit.rule.id, hit.path, hit.line, hit.message) for hit in fixture_copies(DATA, snapshot_of(root, files), changed))


def found(path: str, line: int, copied: str) -> list:
    return [(DATA.runner_rule(FIXTURE_COPY).id, path, line, copied)]


CASES = {
    "a JSON string value": (
        {STATIC: SCRIPT, JSON_FIXTURE: json_holding(SCRIPT)},
        {STATIC: SCRIPT, JSON_FIXTURE: json_holding(CHANGED)},
        found(JSON_FIXTURE, 3, STATIC),
    ),
    "a YAML string value": (
        {STATIC: SCRIPT, YAML_FIXTURE: yaml_holding(SCRIPT)},
        {STATIC: SCRIPT, YAML_FIXTURE: yaml_holding(CHANGED)},
        found(YAML_FIXTURE, 2, STATIC),
    ),
    "a raw test-data file": (
        {STATIC: SCRIPT, RAW_FIXTURE: SCRIPT},
        {STATIC: SCRIPT, RAW_FIXTURE: CHANGED},
        found(RAW_FIXTURE, 1, STATIC),
    ),
    "a copy differing only in surrounding whitespace": (
        {STATIC: SCRIPT, RAW_FIXTURE: f"\n  {SCRIPT.strip()}"},
        {STATIC: SCRIPT, RAW_FIXTURE: f"\n  {CHANGED.strip()}"},
        found(RAW_FIXTURE, 1, STATIC),
    ),
    "a static file of three lines, not of two": (
        {STATIC: SCRIPT, RAW_FIXTURE: SCRIPT},
        {STATIC: "a\nb\n", RAW_FIXTURE: "a\nb\n"},
        found(RAW_FIXTURE, 1, STATIC),
    ),
    "a value equal to the static file, not one holding it plus more": (
        {STATIC: SCRIPT, JSON_FIXTURE: json_holding(SCRIPT)},
        {STATIC: SCRIPT, JSON_FIXTURE: json_holding(SCRIPT + "echo done\n")},
        found(JSON_FIXTURE, 3, STATIC),
    ),
    "a static file, not a template rendered alike": (
        {STATIC: SCRIPT, YAML_FIXTURE: yaml_holding(SCRIPT)},
        {f"{STATIC}.j2": SCRIPT, YAML_FIXTURE: yaml_holding(SCRIPT)},
        found(YAML_FIXTURE, 2, STATIC),
    ),
    "a static file, not a template of a non-Jinja suffix": (
        {STATIC: SCRIPT, YAML_FIXTURE: yaml_holding(SCRIPT)},
        {f"{STATIC}.tmpl": SCRIPT, "roles/runner/files/entrypoint.erb": SCRIPT, YAML_FIXTURE: yaml_holding(SCRIPT)},
        found(YAML_FIXTURE, 2, STATIC),
    ),
    "a static file with a byte order mark and CRLF line ends": (
        {STATIC: BOM + SCRIPT.replace("\n", "\r\n"), YAML_FIXTURE: yaml_holding(SCRIPT)},
        {STATIC: BOM + CHANGED.replace("\n", "\r\n"), YAML_FIXTURE: yaml_holding(SCRIPT)},
        found(YAML_FIXTURE, 2, STATIC),
    ),
    "a static file, not another file below tests": (
        {STATIC: SCRIPT, RAW_FIXTURE: SCRIPT},
        {"tests/fixtures/expected.txt": SCRIPT, RAW_FIXTURE: SCRIPT},
        found(RAW_FIXTURE, 1, STATIC),
    ),
    "a data file below tests, not test code by suffix": (
        {STATIC: SCRIPT, "test/data/entrypoint.txt": SCRIPT},
        {STATIC: SCRIPT, "test/data/entrypoint.sh": SCRIPT},
        found("test/data/entrypoint.txt", 1, STATIC),
    ),
    "a data file below tests, not test code by shebang": (
        {STATIC: SHEBANG, "test/data/entrypoint.txt": f"\n{SHEBANG}"},
        {STATIC: SHEBANG, "test/data/entrypoint.txt": SHEBANG},
        found("test/data/entrypoint.txt", 1, STATIC),
    ),
    "a data file below __tests__": (
        {STATIC: SCRIPT, "web/__tests__/entrypoint.txt": SCRIPT},
        {STATIC: SCRIPT, "web/__tests__/entrypoint.txt": CHANGED},
        found("web/__tests__/entrypoint.txt", 1, STATIC),
    ),
}


@pytest.mark.parametrize(("reported", "control", "expected"), CASES.values(), ids=CASES.keys())
def test_a_copied_static_file_is_reported_and_its_control_is_not(tmp_path, reported, control, expected):
    assert copies(tmp_path / "reported", reported, None) == expected
    assert copies(tmp_path / "control", control, None) == []


def test_only_the_copied_value_of_a_fixture_is_reported(tmp_path):
    other = "roles/runner/files/healthcheck.sh"
    fixture = json_holding(SCRIPT).replace('"name": "runner"', '"health": "curl -f\\nexit 0"')
    assert copies(tmp_path, {STATIC: SCRIPT, other: "#!/bin/sh\ncurl -f localhost\nexit 0\n", JSON_FIXTURE: fixture}, None) == found(
        JSON_FIXTURE, 3, STATIC
    )


@pytest.mark.parametrize(
    ("changed", "reported"),
    [
        ({JSON_FIXTURE}, True),
        ({STATIC}, True),
        ({"README.md"}, False),
        (set(), False),
    ],
)
def test_a_differential_run_reports_a_pair_only_when_one_side_changed(tmp_path, changed, reported):
    files = {STATIC: SCRIPT, JSON_FIXTURE: json_holding(SCRIPT), "README.md": "# Runner\n"}
    assert copies(tmp_path, files, changed) == (found(JSON_FIXTURE, 3, STATIC) if reported else [])


def test_a_differential_run_names_the_changed_static_file_of_an_unchanged_fixture(tmp_path):
    other = "roles/web/files/entrypoint.sh"
    files = {STATIC: SCRIPT, other: SCRIPT, RAW_FIXTURE: SCRIPT, "tests/fixtures/unrelated.txt": "x\n"}
    assert copies(tmp_path, files, {other, "tests/fixtures/unrelated.txt"}) == found(RAW_FIXTURE, 1, other)


@pytest.mark.parametrize(("fixture", "copied"), [(SCRIPT, True), (CHANGED, False)], ids=["copy", "changed byte"])
def test_a_note_names_the_copied_static_file(tmp_path, fixture, copied):
    snapshot = snapshot_of(tmp_path, {STATIC: SCRIPT, JSON_FIXTURE: json_holding(fixture)})
    expected = [f"{DATA.runner_rule(FIXTURE_COPY).id}: {JSON_FIXTURE}:3 copies {STATIC}"] if copied else []
    assert finding_notes(fixture_copies(DATA, snapshot, None)) == expected


def test_a_yaml_fixture_nested_beyond_the_recursion_limit_does_not_abort_the_run(tmp_path, monkeypatch):
    def too_deep(*_args, **_kwargs):
        raise RecursionError

    monkeypatch.setattr(fixturecopy.yaml, "compose_all", too_deep)
    files = {STATIC: SCRIPT, "tests/fixtures/deep.yml": "[[[]]]\n", RAW_FIXTURE: SCRIPT}
    assert copies(tmp_path, files, None) == found(RAW_FIXTURE, 1, STATIC)


def test_a_json_value_with_a_lone_surrogate_escape_does_not_abort_the_run(tmp_path):
    fixture = json_holding(SCRIPT).replace('"name": "runner"', '"broken": "\\ud800\\nb\\nc"')
    assert copies(tmp_path, {STATIC: SCRIPT, JSON_FIXTURE: fixture}, None) == found(JSON_FIXTURE, 3, STATIC)


def test_a_run_without_the_rule_reports_nothing(tmp_path):
    data = DATA.select(["clean.unused-nocheck"])
    snapshot = snapshot_of(tmp_path, {STATIC: SCRIPT, RAW_FIXTURE: SCRIPT})
    assert fixture_copies(data, snapshot, None) == []
    assert fixture_copies(DATA, snapshot, None) != []
