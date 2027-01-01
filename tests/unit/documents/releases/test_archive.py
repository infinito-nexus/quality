import pytest

from quality.generic.documents.changelog import archived
from quality.generic.documents.releases import BUILTINS
from tests.unit.documents.releases.support import (
    ARCHIVE,
    PAGE,
    START,
    files_of,
    page_name,
)
from tests.unit.documents.support import judged, side_of

SEVEN = [f"2.{number}.0" for number in range(6, -1, -1)]
LENGTH, LOST, LISTED = (f"convention.changelog-{name}" for name in ("length", "release-lost", "archive-list"))


def test_an_eighth_release_is_reported(tmp_path):
    assert judged(LENGTH, side_of(tmp_path / "seven", files_of(SEVEN, ["1.9.0"]))) == []
    assert judged(LENGTH, side_of(tmp_path / "eight", files_of(["2.7.0", *SEVEN], ["1.9.0"]))) == [(PAGE, None, 8)]


def test_a_planned_release_is_not_counted(tmp_path):
    files = files_of(SEVEN, [])
    files[PAGE] = files[PAGE].replace("# Changelog\n", "# Changelog\n\n## [Unreleased]\n\n## [3.0.0] - unreleased\n")
    assert judged(LENGTH, side_of(tmp_path, files)) == []


@pytest.mark.parametrize(
    ("kept", "archive", "lost"),
    [
        (SEVEN, ["1.9.0", "1.8.0"], []),
        (SEVEN, ["1.9.0"], ["1.8.0"]),
        ([*SEVEN, "1.8.0"], ["1.9.0"], []),
        (SEVEN, [], ["1.8.0", "1.9.0"]),
    ],
    ids=["kept", "lost", "moved-back", "both-lost"],
)
def test_a_release_whose_file_went_away_is_reported(tmp_path, kept, archive, lost):
    before = side_of(tmp_path / "before", files_of(SEVEN, ["1.9.0", "1.8.0"]))
    after = side_of(tmp_path / "after", files_of(kept, archive), (before,))
    assert judged(LOST, after) == [(PAGE, None, version) for version in lost]


@pytest.mark.parametrize(("archive", "lost"), [(["2.0.0", "1.9.0"], []), (["1.9.0"], ["2.0.0"])], ids=["archived", "cut"])
def test_an_entry_cut_from_the_changelog_needs_its_file(tmp_path, archive, lost):
    before = side_of(tmp_path / "before", files_of(SEVEN, ["1.9.0"]))
    after = side_of(tmp_path / "after", files_of(["2.7.0", *SEVEN[:-1]], archive), (before,))
    assert judged(LOST, after) == [(PAGE, None, version) for version in lost]


@pytest.mark.parametrize("text", [None, "", "# Changelog\n"], ids=["no-file", "empty", "no-release"])
def test_a_side_before_without_a_release_lost_none(tmp_path, text):
    before = {START: "from: 1.0.0\n"} | ({} if text is None else {PAGE: text})
    assert judged(LOST, side_of(tmp_path / "after", files_of(SEVEN, []), (side_of(tmp_path / "before", before),))) == []


def test_a_planned_release_may_go_away(tmp_path):
    files = files_of(SEVEN, [])
    planned = {**files, PAGE: files[PAGE].replace("# Changelog\n", "# Changelog\n\n## [3.0.0] - unreleased\n")}
    assert judged(LOST, side_of(tmp_path / "after", files, (side_of(tmp_path / "before", planned),))) == []


def test_a_file_with_another_date_keeps_its_release(tmp_path):
    before = side_of(tmp_path / "before", files_of(SEVEN, ["1.9.0"]))
    files = files_of(SEVEN, ["1.9.0"])
    files[f"{ARCHIVE}/001.009.000-1843-08-02.md"] = files.pop(page_name("1.9.0"))
    assert judged(LOST, side_of(tmp_path / "after", files, (before,))) == []


def test_a_merge_loses_only_what_both_parents_had(tmp_path):
    parents = tuple(side_of(tmp_path / version, files_of(SEVEN, [version, "1.8.0"])) for version in ("1.9.0", "1.7.0"))
    assert judged(LOST, side_of(tmp_path / "merge", files_of(SEVEN, []), parents)) == [(PAGE, None, "1.8.0")]


@pytest.mark.parametrize(
    ("listed", "reported"),
    [
        (["1.9.0", "1.8.0"], []),
        (["1.8.0", "1.9.0"], []),
        (["1.9.0"], ["1.8.0"]),
        (["1.9.0", "1.8.0", "1.9.0"], ["1.9.0"]),
    ],
    ids=["complete", "other-order", "missing", "doubled"],
)
def test_the_changelog_ends_with_a_list_of_the_archive(tmp_path, listed, reported):
    found = judged(LISTED, side_of(tmp_path, files_of(SEVEN, ["1.9.0", "1.8.0"], listed)))
    assert [value for _, _, value in found] == [page_name(version).rpartition("/")[2] for version in reported]


def test_a_changelog_without_that_list_gets_one_finding(tmp_path):
    archive = ["1.9.0", "1.8.0"]
    files = files_of(SEVEN, archive)
    assert judged(LISTED, side_of(tmp_path / "none", files_of(SEVEN, archive, []))) == [(PAGE, None, None)]
    assert judged(LISTED, side_of(tmp_path / "middle", {**files, PAGE: f"{files[PAGE]}\nThe end.\n"})) == [(PAGE, None, None)]
    assert judged(LISTED, side_of(tmp_path / "nothing", files_of(SEVEN, []))) == []


def test_addresses_may_stand_below_the_list(tmp_path):
    files = files_of(SEVEN, ["1.9.0"])
    files[PAGE] += "\n[2.0.0]: https://github.com/ada/engine/releases/tag/v2.0.0\n"
    assert judged(LISTED, side_of(tmp_path, files)) == []


def test_a_page_with_all_points_is_no_archived_release(tmp_path):
    details = {f"{ARCHIVE}/details/2.0.0.md": "# All points\n", f"{ARCHIVE}/details/1.8.0.md": "# All points\n"}
    assert archived(details, ARCHIVE) == set()
    before = side_of(tmp_path / "before", {**files_of(SEVEN, ["1.9.0", "1.8.0"]), **details})
    after = side_of(tmp_path / "after", {**files_of(SEVEN, ["1.9.0"]), **details}, (before,))
    assert judged(LISTED, after) == []
    assert judged(LOST, after) == [(PAGE, None, "1.8.0")]
    package = "convention.package-changelog"
    spec = "Name: engine\nVersion: 2.6.0\n\n%changelog\n" + "".join(f"* Sun Aug 01 1843 Ada <ada@example.org> - {version}-1\n- Turns\n\n" for version in [*SEVEN, "1.9.0"])
    assert judged(package, side_of(tmp_path / "package", {**files_of(SEVEN, ["1.9.0"]), **details, "engine.spec": spec})) == []


def test_a_repository_that_never_started_hears_only_that(tmp_path):
    files = files_of(["2.7.0", *SEVEN], ["1.9.0"], [])
    del files[".quality/changelog.yml"]
    side = side_of(tmp_path, files)
    assert [name for name in BUILTINS if judged(f"convention.{name}", side)] == ["changelog-start"]
