import tracemalloc
from types import SimpleNamespace

import pytest

from quality import QualityError
from quality.adapters import passledger
from quality.adapters.base import Command
from quality.adapters.verdict import check_result
from tests.unit.deep.support import DATA, bound_of, snapshot_of

RULE = "test.declares-inputs"
SETTINGS = DATA.tool("passledger")
TEST = "tests/test_a.py"
SOURCE = "src/b.py"
LINES = "x = 1\nx = 2\nx = 3\n"


def command() -> Command:
    bound = bound_of(RULE, "passledger", {"pyproject.toml": "passledger-config"})
    return Command([], ["pyproject.toml"], [bound])


def parsed(tmp_path, files: dict, stdout: bytes) -> list:
    snapshot = snapshot_of(tmp_path, files)
    snapshot.repo = SimpleNamespace(root=str(tmp_path))
    found = command()
    return [(hit.path, hit.line, hit.message, hit.absolute, hit.rule is found.bound[0].binding.rule) for hit in passledger.parse(stdout, found, snapshot)]


def test_a_line_with_and_one_without_a_line_number_become_one_finding_each(tmp_path):
    stdout = b"tests/test_a.py:3: covers: value matches no file\nsrc/b.py: no mirrored test\n"
    assert parsed(tmp_path, {TEST: LINES, SOURCE: LINES}, stdout) == [
        (TEST, 3, "covers: value matches no file", True, True),
        (SOURCE, None, "no mirrored test", True, True),
    ]


def test_no_output_is_no_finding(tmp_path):
    assert parsed(tmp_path, {TEST: LINES}, b"") == []


@pytest.mark.parametrize(
    ("name", "printed"),
    [("tests/te\x01st.py", b"tests/te\\x01st.py"), ("tests/caf\udce9.py", b"tests/caf\\xe9.py"), ("tests/a\x85b.py", b"tests/a\\x85b.py")],
    ids=["control", "no-utf8", "c1-control"],
)
def test_an_escaped_path_maps_back_to_the_snapshot_file(tmp_path, name, printed):
    stdout = printed + b":2: names covers: but is no directive\n"
    assert parsed(tmp_path, {name: LINES}, stdout) == [(name, 2, "names covers: but is no directive", True, True)]


def test_a_path_holding_a_colon_and_space_stays_whole_beside_a_file_named_like_its_start(tmp_path):
    assert parsed(tmp_path, {"tests/a.py": LINES, "tests/a.py: b.py": LINES}, b"tests/a.py: b.py:2: covers: x matches no file\n") == [
        ("tests/a.py: b.py", 2, "covers: x matches no file", True, True)
    ]


def test_a_file_named_like_a_numbered_line_of_another_stays_whole(tmp_path):
    numbered = f"{TEST}:12"
    stdout = b"tests/test_a.py:12: no mirrored test\ntests/test_a.py:12:3: covers: x matches no file\ntests/test_a.py:2: covers: y\n"
    assert parsed(tmp_path, {TEST: LINES, numbered: LINES}, stdout) == [
        (numbered, None, "no mirrored test", True, True),
        (numbered, 3, "covers: x matches no file", True, True),
        (TEST, 2, "covers: y", True, True),
    ]


def test_a_line_of_many_separators_costs_memory_linear_in_its_length(tmp_path):
    line = "x: " * 8000 + "end"
    snapshot = snapshot_of(tmp_path, {TEST: LINES})
    snapshot.repo = SimpleNamespace(root=str(tmp_path))
    tracemalloc.start()
    try:
        hits = passledger.parse(f"{line}\n".encode(), command(), snapshot)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert [(hit.path, hit.message) for hit in hits] == [("x", line[3:])]
    assert peak < 100 * len(line)


def test_each_reported_file_is_compared_with_the_work_tree_once(tmp_path, monkeypatch):
    compared = []
    original = passledger.unchanged

    def counted(path: str, snapshot) -> bool:
        compared.append(path)
        return original(path, snapshot)

    monkeypatch.setattr(passledger, "unchanged", counted)
    stdout = b"tests/test_a.py:1: covers: a\ntests/test_a.py:2: covers: b\nsrc/b.py:1: covers: c\ntests/test_a.py:3: covers: d\n"
    assert [hit[:2] for hit in parsed(tmp_path, {TEST: LINES, SOURCE: LINES}, stdout)] == [(TEST, 1), (TEST, 2), (SOURCE, 1), (TEST, 3)]
    assert compared == [TEST, SOURCE]


def edited(work, name: str) -> None:
    (work / name).write_text("x = 0\n" + LINES, encoding="utf-8")


def removed(work, name: str) -> None:
    (work / name).unlink()


def linked(work, name: str) -> None:
    (work / name).unlink()
    (work / name).symlink_to(work / SOURCE)


@pytest.mark.parametrize("change", [edited, removed, linked], ids=["edited", "removed", "symlink"])
def test_a_line_in_a_file_the_work_tree_changed_lands_on_the_whole_file(tmp_path, change):
    snapshot = snapshot_of(tmp_path / "index", {TEST: LINES, SOURCE: LINES})
    snapshot_of(tmp_path / "work", {TEST: LINES, SOURCE: LINES})
    change(tmp_path / "work", TEST)
    snapshot.repo = SimpleNamespace(root=str(tmp_path / "work"))
    stdout = b"tests/test_a.py:3: covers: x matches no file\nsrc/b.py:2: covers: y matches no file\n"
    assert [(hit.path, hit.line) for hit in passledger.parse(stdout, command(), snapshot)] == [(TEST, None), (SOURCE, 2)]


def test_a_path_outside_the_snapshot_becomes_a_whole_file_finding(tmp_path):
    assert parsed(tmp_path, {TEST: LINES}, b"tests/untracked.py:4: covers: x matches no file\n") == [
        ("tests/untracked.py", None, "covers: x matches no file", True, True)
    ]


@pytest.mark.parametrize(
    "stdout",
    [
        b"QUALITYCANARY\n",
        b"tests/test_a.py:3:\n",
        b"tests/test_a.py: \n",
        b"/etc/passwd: no mirrored test\n",
        b"../outside.py: no mirrored test\n",
        b"tests/./test_a.py: no mirrored test\n",
        b"tests/test_a.py: no mirrored test",
        b"tests/te\x01st.py: no mirrored test\n",
        b"tests/test_a.py: no mirrored\rtest\n",
        b"tests/caf\xe9.py: no mirrored test\n",
    ],
    ids=["bare", "line-without-message", "empty-message", "absolute", "parent", "unnormalised", "no-newline", "raw-control", "carriage-return", "no-utf8"],
)
def test_a_line_outside_the_contract_is_refused(tmp_path, stdout):
    with pytest.raises(ValueError):
        parsed(tmp_path, {TEST: LINES, "tests/te\x01st.py": LINES}, stdout)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("[tool.passledger]\nledger = 'x'\n", True),
        ("[[tool.passledger.suite]]\nname = 'unit'\ntests = []\n", True),
        ("[tool.ruff]\nline-length = 1\n", False),
        ("[project]\nname = 'tool.passledger'\n", False),
        ("tool = 'passledger'\n", False),
        ("[[[ not toml\n", False),
    ],
)
def test_the_rule_applies_only_with_a_passledger_table(tmp_path, text, expected):
    found = command()
    assert passledger.applies(found.bound, snapshot_of(tmp_path, {"pyproject.toml": text})) is expected


def result(code: int, stdout: bytes, stderr: bytes) -> SimpleNamespace:
    return SimpleNamespace(code=code, stdout=stdout, stderr=stderr)


def test_the_configuration_exit_names_the_rule_but_never_passledgers_text():
    said = b"passledger: [tool.passledger] has unknown keys: secret-canary\n"
    with pytest.raises(QualityError) as raised:
        passledger.refuse(result(2, b"", said), SETTINGS, command())
    assert str(raised.value).startswith(f"{RULE}: passledger refused [tool.passledger]")
    assert "secret-canary" not in str(raised.value)


@pytest.mark.parametrize(("code", "stdout"), [(0, b"src/b.py: no mirrored test\n"), (1, b"")], ids=["output-beside-clean", "findings-without-output"])
def test_output_that_contradicts_the_exit_code_fails(code, stdout):
    with pytest.raises(QualityError, match=f"passledger exited {code} with output its contract does not allow"):
        passledger.refuse(result(code, stdout, b""), SETTINGS, command())


@pytest.mark.parametrize(("code", "stdout"), [(0, b""), (1, b"src/b.py: no mirrored test\n")], ids=["clean", "findings"])
def test_stderr_beside_a_lint_exit_is_a_tool_failure(code, stdout):
    assert check_result(passledger, "passledger", result(code, stdout, b""), SETTINGS, command()) is None
    with pytest.raises(QualityError, match=f"passledger reported an error while exiting {code}"):
        check_result(passledger, "passledger", result(code, stdout, b"Traceback\n"), SETTINGS, command())


@pytest.mark.parametrize(("code", "stdout"), [(0, b""), (1, b"src/b.py: no mirrored test\n"), (3, b"")], ids=["clean", "findings", "undocumented"])
def test_a_consistent_or_undocumented_exit_is_left_to_the_parser_and_the_exit_code_check(code, stdout):
    assert passledger.refuse(result(code, stdout, b""), SETTINGS, command()) is None
