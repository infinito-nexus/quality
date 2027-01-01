import pytest

from tests.integration.rules.documents.support import NEW, OLD, found, pin, settle
from tests.unit.documents.releases.support import (
    ENTRY,
    PAGE,
    START,
    changelog,
    files_of,
    page_name,
)

RULES = "convention.changelog-"
SEVEN = [f"2.{number}.0" for number in range(6, -1, -1)]
UNNAMED = ENTRY[: ENTRY.index("👥")]


def everything(target) -> list:
    target.stage()
    return found(target.check("--all", "--json"), RULES)


def test_entries_older_than_the_first_one_are_left_alone_in_every_mode(target, mode):
    settle(target, {PAGE: changelog(ENTRY, "1.9.0")}, OLD)
    target.start_feature(mode)
    pin(target, NEW)
    target.write(START, "from: 2.0.0\n")
    target.write(PAGE, changelog(ENTRY, "1.9.0", "1.8.0"))
    target.advance(mode)
    assert found(target.judge(mode, "--json"), RULES) == []
    assert everything(target) == []


def test_the_update_judges_the_new_entry_and_no_older_release_of_quality_does(target, mode):
    settle(target, {PAGE: changelog(ENTRY, "1.9.0"), START: "from: 2.0.0\n"}, OLD)
    target.start_feature(mode)
    target.write(PAGE, changelog(UNNAMED, "1.9.0"))
    target.advance(mode)
    assert found(target.judge(mode, "--json"), RULES) == []
    assert everything(target) == []
    pin(target, NEW)
    target.advance(mode)
    unnamed = [("people", PAGE, 3, "2.0.0")]
    assert found(target.judge(mode, "--json"), RULES) == unnamed
    assert everything(target) == unnamed


def test_the_update_without_a_first_release_shows_the_line_to_add(target, mode):
    settle(target, {PAGE: changelog(UNNAMED, "1.9.0")}, OLD)
    target.start_feature(mode)
    pin(target, NEW)
    target.advance(mode)
    line = [("start", PAGE, None, "from: 2.0.1")]
    assert found(target.judge(mode, "--json"), RULES) == line
    assert everything(target) == line


def test_a_repository_without_a_changelog_hears_nothing(target):
    settle(target, {}, NEW)
    (target.path / PAGE).unlink()
    assert everything(target) == []


@pytest.mark.parametrize("archived", [True, False], ids=["with-archive-file", "without-archive-file"])
def test_the_eighth_release_moves_the_oldest_one_into_the_archive(target, mode, archived):
    settle(target, files_of(SEVEN, ["1.9.0"]), NEW)
    target.start_feature(mode)
    eight = ["2.7.0", *SEVEN]
    for path, text in (files_of(eight[:7], ["2.0.0", "1.9.0"]) if archived else files_of(eight, ["1.9.0"])).items():
        target.write(path, text)
    target.advance(mode)
    assert found(target.judge(mode, "--json"), RULES) == ([] if archived else [("length", PAGE, None, 8)])


def test_an_entry_cut_without_an_archive_file_is_reported(target, mode):
    settle(target, files_of(SEVEN, ["1.9.0"]), NEW)
    target.start_feature(mode)
    target.write(PAGE, files_of(SEVEN[:-1], ["1.9.0"])[PAGE])
    target.advance(mode)
    assert found(target.judge(mode, "--json"), RULES) == [("release-lost", PAGE, None, SEVEN[-1])]


def test_an_archived_release_that_goes_away_is_reported(target, mode):
    settle(target, files_of(SEVEN, ["1.9.0", "1.8.0"]), NEW)
    target.start_feature(mode)
    (target.path / page_name("1.8.0")).unlink()
    target.write(PAGE, files_of(SEVEN, ["1.9.0"])[PAGE])
    target.advance(mode)
    assert found(target.judge(mode, "--json"), RULES) == [("release-lost", PAGE, None, "1.8.0")]


def test_a_repaired_line_of_the_list_hides_no_new_gap(target, mode):
    older = ["1.9.0", "1.8.0", "1.7.0"]
    settle(target, files_of(SEVEN, older, older[:2]), NEW)
    target.start_feature(mode)
    target.write(PAGE, files_of(SEVEN, older, older[1:])[PAGE])
    target.advance(mode)
    assert found(target.judge(mode, "--json"), RULES) == [("archive-list", PAGE, None, page_name("1.9.0").rpartition("/")[2])]


def test_a_repaired_entry_hides_no_new_one(target, mode):
    settle(target, {PAGE: changelog(UNNAMED), START: "from: 2.0.0\n"}, NEW)
    target.start_feature(mode)
    repaired = changelog(ENTRY)
    target.write(PAGE, repaired.replace("## [2.0.0]", f"## [2.1.0] - 1843-10-01\n\n{UNNAMED}\n## [2.0.0]"))
    target.advance(mode)
    assert found(target.judge(mode, "--json"), RULES) == [("people", PAGE, 3, "2.1.0")]


def test_raising_the_first_release_past_a_judged_one_is_reported(target, mode):
    settle(target, files_of(SEVEN, []), NEW)
    target.start_feature(mode)
    target.write(START, "from: 2.3.0\n")
    target.advance(mode)
    assert found(target.judge(mode, "--json"), RULES) == [("start-raised", START, 1, "2.0.0")]


def test_the_archive_may_hold_more_files_than_another_folder(target, mode):
    older = [f"1.{number}.0" for number in range(12, -1, -1)]
    settle(target, files_of(SEVEN, older[1:]), NEW)
    target.start_feature(mode)
    for path, text in files_of(SEVEN, older).items():
        target.write(path, text)
    for number in range(13):
        target.write(f"docs/pages/{number}.md", "# Page\n")
    target.advance(mode)
    result = target.judge(mode, "--json")
    assert found(result, RULES) == []
    assert found(result, "clean.folder-") == [("items", "docs/pages", None, 13)]
