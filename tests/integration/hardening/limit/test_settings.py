import pytest

from quality import modes
from quality.cli import main
from quality.limit.board import BOARD, DEFAULT_SECONDS

PATH = ".quality/limits.yml"
RANGE = "check_seconds must be a whole number from 600 to 3000"
FAULTY = {
    "over": ("check_seconds: 3001\n", RANGE),
    "under": ("check_seconds: 599\n", RANGE),
    "zero": ("check_seconds: 0\n", RANGE),
    "negative": ("check_seconds: -1\n", RANGE),
    "true": ("check_seconds: true\n", RANGE),
    "text": ('check_seconds: "600"\n', RANGE),
    "second key": ("check_seconds: 600\nother: 1\n", "unknown keys ['other']"),
    "no mapping": ("- 600\n", "must be a mapping"),
}


@pytest.fixture
def checked(target, monkeypatch, capsys):
    """
    Returns:
        A function from arguments of `quality check` to the exit code, what
        stderr got and the seconds the run was allowed.
    """
    monkeypatch.chdir(target.path)

    def run(*args: str) -> tuple:
        code = main(["check", *args, "--rule", "clean.file-lines"])
        return code, capsys.readouterr().err, BOARD.seconds()

    return run


def branched(target, on_main: str | None, on_branch: str) -> None:
    target.write("a.py", "x = 1\n")
    if on_main is not None:
        target.write(PATH, on_main)
    target.commit()
    target.git("checkout", "-q", "-b", "feature/x")
    target.write(PATH, on_branch)
    target.commit()


@pytest.mark.parametrize("mode", ["--staged", "--all"])
def test_the_file_gives_the_run_its_seconds(target, checked, mode):
    target.write("a.py", "x = 1\n")
    target.stage()
    assert checked(mode) == (0, "", DEFAULT_SECONDS)
    target.write(PATH, "check_seconds: 1800\n")
    target.stage()
    assert checked(mode) == (0, "", 1800)


@pytest.mark.parametrize("mode", ["--staged", "--all"])
def test_the_seconds_of_the_file_hold_while_the_checked_side_is_read(target, checked, mode, monkeypatch, tmp_path_factory):
    allowed = tmp_path_factory.mktemp("allowed")
    build = modes.Session.snapshot

    def snapshot(session, entries: list, label: str):
        (allowed / label).write_text(str(BOARD.seconds()))
        return build(session, entries, label)

    monkeypatch.setattr(modes.Session, "snapshot", snapshot)
    target.write("a.py", "x = 1\n")
    target.write(PATH, "check_seconds: 1800\n")
    target.stage()
    assert checked(mode) == (0, "", 1800)
    assert (allowed / "head").read_text() == "1800"


@pytest.mark.parametrize("name", FAULTY)
def test_a_faulty_file_stops_the_check_with_its_name_and_the_reason(target, checked, name):
    content, reason = FAULTY[name]
    target.write(PATH, content)
    target.stage()
    code, error, _seconds = checked("--staged")
    assert code == 2
    assert error.startswith(f"quality: error: {PATH}")
    assert reason in error


@pytest.mark.parametrize("args", [("--base", "main"), ("--all", "--waivers-from", "main")])
@pytest.mark.parametrize(("on_main", "ruling"), [("check_seconds: 900\n", 900), (None, DEFAULT_SECONDS), ("check_seconds: 9\n", DEFAULT_SECONDS)])
def test_a_branch_runs_under_the_value_of_the_other_side(target, checked, args, on_main, ruling):
    branched(target, on_main, "check_seconds: 3000\n")
    assert checked(*args) == (0, "", ruling)


@pytest.mark.parametrize("args", [("--base", "main"), ("--all", "--waivers-from", "main")])
def test_a_branch_that_breaks_the_file_is_refused(target, checked, args):
    branched(target, "check_seconds: 900\n", "check_seconds: 9\n")
    code, error, _seconds = checked(*args)
    assert (code, error) == (2, f"quality: error: {PATH}: {RANGE}\n")
