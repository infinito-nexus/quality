from tests.integration.support import findings_of_rule

CREDITS = "legal.credit-link-mismatch"
CHANGELOG = "convention.package-changelog"
REQUIREMENT = "convention.requirement-state"
RELEASES = "# Changelog\n\n## [1.1.0] - 2026-11-08\n\n## [1.0.0] - 2026-10-01\n"
ENTRY = "app (1.0.0-1) unstable; urgency=low\n\n  * First\n"


def rows(target, rule: str, *args: str) -> list:
    return findings_of_rule(target.check(*args, "--json", "--rule", rule), rule)


def credit(target, path: str, line: str) -> None:
    target.write(path, f"# A\n\n## Credits\n\n{line}\n")


def test_a_person_is_linked_to_one_address_in_every_credits_section(target):
    for name in ("a", "b"):
        credit(target, f"{name}/README.md", "By [Ada Lovelace](https://ada.example.org)")
    credit(target, "0/README.md", "By [Ada Lovelace](https://old.example.org)")
    credit(target, "c/README.md", "By **Ada Lovelace** and **Alan Turing**")
    credit(target, "d/README.md", f"By **Ada Lovelace** <!-- nocheck: {CREDITS} -- a quotation -->")
    credit(target, "folder.md/data.txt", "By **Ada Lovelace**")
    target.stage()
    assert rows(target, CREDITS, "--staged") == [("0/README.md", 5), ("c/README.md", 5)]


def test_a_new_credit_is_judged_by_the_documents_the_change_leaves_out(target):
    credit(target, "a/README.md", "By [Ada Lovelace](https://ada.example.org)")
    credit(target, "b/README.md", "By **Ada Lovelace**")
    target.start_feature("base")
    credit(target, "c/README.md", "By **Ada Lovelace**")
    target.advance("base")
    assert rows(target, CREDITS, "--base", "main") == [("c/README.md", 5)]


def test_a_release_missing_in_a_package_changelog_is_found_when_only_the_changelog_changes(target):
    target.write("CHANGELOG.md", RELEASES.replace("## [1.1.0] - 2026-11-08\n\n", ""))
    target.write("packaging/debian/changelog", ENTRY)
    target.start_feature("staged")
    target.write("CHANGELOG.md", RELEASES)
    target.stage()
    assert rows(target, CHANGELOG, "--staged") == [("packaging/debian/changelog", 1)]
    target.write("packaging/debian/changelog", ENTRY.replace("1.0.0", "1.1.0") + "\n" + ENTRY)
    target.stage()
    assert rows(target, CHANGELOG, "--staged") == []


def test_a_package_changelog_without_project_changelog_is_not_judged(target):
    target.write("debian/changelog", ENTRY)
    target.stage()
    assert rows(target, CHANGELOG, "--staged") == []


def test_a_nocheck_file_waives_a_package_changelog(target):
    target.write("CHANGELOG.md", RELEASES)
    target.write("debian/changelog", ENTRY)
    target.write("debian/.nocheck", f"# nocheck: {CHANGELOG} -- 1.1.0 was never packaged\n")
    target.stage()
    assert rows(target, CHANGELOG, "--staged") == []


def test_a_numbered_requirement_needs_boxes(target):
    broken = "# A\n\n## Acceptance Criteria\n\n- [ ] One\n- [] Two\n"
    for path in ("docs/requirements/001-a.md", "docs/requirements/rules/002-b.md", "docs/requirements/000-template.md", "docs/requirements/README.md", "docs/003-c.md"):
        target.write(path, broken)
    target.write("docs/requirements/004-d.md", "# D\n")
    target.write("docs/requirements/005-e.md", broken.replace("- [] Two", f"- [] Two <!-- nocheck: {REQUIREMENT} -- quoted from the ticket -->"))
    target.stage()
    assert rows(target, REQUIREMENT, "--staged") == [("docs/requirements/001-a.md", 6), ("docs/requirements/004-d.md", None), ("docs/requirements/rules/002-b.md", 6)]
