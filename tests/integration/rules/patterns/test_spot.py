from tests.integration.rules.patterns.support import (
    COPIES,
    LOCKFILE,
    SOURCE,
    STALE,
    derived_state,
    duplicate_state,
    literal_state,
    lockfile,
)
from tests.integration.support import report

SPOT_RULES = ("--rule", "version.spot-drift", "--rule", "version.spot-literal")
DUPLICATE_RULE = ("--rule", "version.duplicate-literal")


def version_findings(document: dict) -> list:
    return sorted((item["rule"], item["path"]) for item in document["findings"] if item["rule"].startswith("version."))


def checked_all(target, files: dict, rules: tuple) -> list:
    for path, text in files.items():
        target.write(path, text)
    target.commit()
    return version_findings(report(target.check("--all", "--json", *rules)))


def test_check_all_reports_the_drifted_gui_state(target):
    found = checked_all(target, literal_state(SOURCE, STALE), SPOT_RULES)
    assert found == sorted(
        [("version.spot-drift", path) for path in COPIES] + [("version.spot-literal", path) for path in COPIES]
    )


def test_check_all_reports_equal_literals_as_spot_literal(target):
    found = checked_all(target, literal_state(SOURCE, SOURCE), SPOT_RULES)
    assert found == sorted(("version.spot-literal", path) for path in COPIES)


def test_check_all_passes_the_derived_gui_state(target):
    assert checked_all(target, derived_state(), SPOT_RULES) == []


def test_lockfile_bump_reports_every_unchanged_copy(target):
    for path, text in literal_state(STALE, STALE).items():
        target.write(path, text)
    target.start_feature("base")
    target.write(LOCKFILE, lockfile(SOURCE))
    target.advance("base")
    found = version_findings(report(target.judge("base", "--json", *SPOT_RULES)))
    assert found == sorted(("version.spot-drift", path) for path in COPIES)


def test_check_all_reports_a_duplicate_literal_in_a_makefile_and_a_workflow(target):
    found = checked_all(target, duplicate_state(True), DUPLICATE_RULE)
    assert found == [
        ("version.duplicate-literal", ".github/workflows/ci.yml"),
        ("version.duplicate-literal", "Makefile"),
    ]


def test_check_all_ignores_a_literal_repeated_only_in_changelog_and_lockfile(target):
    assert checked_all(target, duplicate_state(False), DUPLICATE_RULE) == []
