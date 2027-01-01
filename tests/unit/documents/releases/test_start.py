import pytest

from quality import QualityError
from quality.generic.documents.releases import BUILTINS
from tests.unit.documents.releases.support import (
    ENTRY,
    PAGE,
    START,
    changelog,
    files_of,
)
from tests.unit.documents.support import judged, side_of

UNSTARTED, RAISED, SENTENCE = (f"convention.changelog-{name}" for name in ("start", "start-raised", "sentence"))
WORKFLOW = ".github/workflows/ci.yml"
CALL = "jobs:\n  quality:\n    uses: infinito-nexus/quality/.github/workflows/check.yml@{}\n"


def test_entries_before_the_first_one_in_the_new_form_are_left_alone(tmp_path):
    text = changelog(ENTRY, "1.9.0", "1.8.0")
    side = side_of(tmp_path / "from-2", {PAGE: text, START: "from: 2.0.0\n"})
    assert [name for name in BUILTINS if judged(f"convention.{name}", side)] == []
    older = side_of(tmp_path / "from-1.9", {PAGE: text, START: "from: 1.9.0\n"})
    assert [value for _, _, value in judged(SENTENCE, older)] == ["1.9.0"]


def test_releases_are_older_by_their_numbers_not_by_their_letters(tmp_path):
    text = changelog(ENTRY, "1.10.0", "1.9.0")
    side = side_of(tmp_path, {PAGE: text, START: "from: 1.10.0\n"})
    assert [value for _, _, value in judged(SENTENCE, side)] == ["1.10.0"]


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        ({PAGE: changelog(ENTRY, "1.9.0")}, [(PAGE, None, "from: 2.0.1")]),
        ({PAGE: changelog(ENTRY, "1.9.0"), START: ""}, [(PAGE, None, "from: 2.0.1")]),
        ({PAGE: changelog(ENTRY, "1.9.0"), START: "from: 2.0.0\n"}, []),
        ({PAGE: "# Changelog\n\n## [Unreleased]\n"}, []),
        ({"README.md": "# Engine\n"}, []),
    ],
    ids=["no-file", "empty-file", "started", "no-release", "no-changelog"],
)
def test_a_changelog_without_a_first_release_shows_the_line_to_add(tmp_path, files, expected):
    side = side_of(tmp_path, files)
    assert judged(UNSTARTED, side) == expected
    assert [name for name in BUILTINS if judged(f"convention.{name}", side)] == (["changelog-start"] if expected else [])


@pytest.mark.parametrize("declared", ["from: soon\n", "since: 2.0.0\n", "from: 2.0.0\nto: 3.0.0\n", "from: 1.10\n", "from: 2\n", "from: 2.0.0 soon\n"])
def test_a_wrong_setting_is_an_error(tmp_path, declared):
    side = side_of(tmp_path, {PAGE: changelog(ENTRY), START: declared})
    with pytest.raises(QualityError, match="changelog"):
        judged(SENTENCE, side)


@pytest.mark.parametrize("version", ["2.0", "2.0.0rc1", "2.0.0-rc.1", "2.0.0.dev1"])
def test_a_first_release_may_be_a_trial_one(tmp_path, version):
    assert judged(SENTENCE, side_of(tmp_path, {PAGE: changelog(ENTRY), START: f"from: '{version}'\n"})) == []


def side(root, start: str | None, *before):
    """
    Args:
        root: Folder the files are written to.
        start: The first release in the new form, None for no such setting.
        before: A side() per parent of the change.

    Returns:
        A repository with four releases that calls quality 2.0.0.
    """
    files = files_of(["2.2.0", "2.1.0", "2.0.0"], ["1.9.0"])
    del files[START]
    declared = {} if start is None else {START: f"from: {start}\n"}
    return side_of(root, {**files, **declared, WORKFLOW: CALL.format("v2.0.0")}, before)


@pytest.mark.parametrize(
    ("old", "new", "passed"),
    [
        ("2.1.0", "2.1.0", None),
        ("2.1.0", "2.0.0", None),
        ("2.3.0", "2.4.0", None),
        (None, "2.2.0", None),
        ("2.1.0", "2.2.0", "2.1.0"),
        ("1.9.0", "2.0.0", "1.9.0"),
    ],
    ids=["same", "lowered", "nothing-judged", "first-setting", "raised", "raised-past-the-archive"],
)
def test_a_first_release_is_not_raised_past_a_judged_one(tmp_path, old, new, passed):
    after = side(tmp_path / "after", new, side(tmp_path / "before", old))
    assert judged(RAISED, after) == ([] if passed is None else [(START, 1, passed)])


def test_a_release_an_older_quality_never_judged_may_be_passed(tmp_path):
    before = side_of(tmp_path / "before", {**files_of(["2.1.0", "2.0.0"], []), WORKFLOW: CALL.format("v1.10.2")})
    assert judged(RAISED, side(tmp_path / "after", "2.2.0", before)) == []


def test_a_merge_takes_the_setting_of_either_parent(tmp_path):
    parents = (side(tmp_path / "one", "2.0.0"), side(tmp_path / "two", "2.2.0"))
    assert judged(RAISED, side(tmp_path / "merge", "2.2.0", *parents)) == []


def test_a_check_without_a_parent_compares_nothing(tmp_path):
    assert judged(RAISED, side(tmp_path, "2.2.0")) == []
