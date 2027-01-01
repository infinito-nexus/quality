import pytest

from quality.generic.documents.changelog import archived, gaps, packaged, released

DEBIAN = "app (2.0.0-1) unstable; urgency=medium\n\n  * Sync the clock (1.4.0-2) again\n\n -- A B <a@example.org>  Thu, 28 May 2026 00:00:00 +0000\n\napp (1:1.1.0~rc1-3) unstable; urgency=low\n"
OLDER = "\n  Older releases:\n    1.0.0 (2026-01-07)\n    0.9.0 (2026-01-06)\n"
SPEC = "Name: app\nVersion: 2.0.0\n* Not 7.7.7-1\n\n%changelog\n* Sun Nov 08 2026 A B <a@example.org> - 2.0.0-1\n- Requires 3.1.0\n* Sat Nov 07 2026 A B <a@example.org> 1.1.0-2\n"


def test_the_releases_of_a_changelog_are_its_versioned_headings():
    text = "# Changelog\n\n## [Unreleased]\n\n## [2.0.0] - 2026-11-08\n### 9.9.9\n### 3.12 support\n## 2.1.0 (Unreleased)\n## v1.1.0 (2026-10-01)\n# [1.0.0](https://example.org/1) (2026-09-01)\n### [0.9.1](https://example.org/2)\n## 1.0.0-rc1\n## 0.8.0: First release\n## Older Releases\n"
    assert released(text) == {"2.0.0", "1.1.0", "1.0.0", "0.9.1", "1.0.0-rc1", "0.8.0"}


def test_an_archived_release_is_read_from_its_file_name():
    paths = ["docs/changelog/000.010.000-2026-01-08.md", "docs/changelog/1.2.3.md", "docs/changelog/README.md", "docs/001.000.000-x.md"]
    assert archived(paths, "docs/changelog") == {"0.10.0", "1.2.3"}


def test_a_page_with_the_details_of_a_release_is_no_archived_release():
    assert archived(["docs/changelog/1.2.3.md", "docs/changelog/details/3.0.0.md"], "docs/changelog") == {"1.2.3"}


@pytest.mark.parametrize(
    ("text", "entries", "older"),
    [
        (DEBIAN, {"2.0.0": 1, "1.1.0-rc1": 7}, {}),
        (DEBIAN + OLDER, {"2.0.0": 1, "1.1.0-rc1": 7}, {"1.0.0": 10, "0.9.0": 11}),
        (SPEC, {"2.0.0": 6, "1.1.0": 8}, {}),
        ("app (1.2.3+dfsg1-1) unstable; urgency=low\napp (1.2.2~jammy1) jammy; urgency=low\napp (1.2.1.dfsg-1) sid; urgency=low\n", {"1.2.3": 1, "1.2.2": 2, "1.2.1": 3}, {}),
        ("app (1.3.0-1) UNRELEASED; urgency=low\n\napp (2024.01.05) stable; urgency=low\n", {"1.3.0": 1, "2024.1.5": 3}, {}),
        ("Version: 3.0.0\n%changelog\n* Sun Nov 08 2026 A <a@example.org> - %{version}-1\n", {"3.0.0": 3}, {}),
        ("x\u2028y\f\n%changelog\n* Sun Nov 08 2026 A <a@example.org> - 1.0.0-1\n", {"1.0.0": 3}, {}),
        ("app (none) stable; urgency=low\n", {"none": 1}, {}),
        ("a = Analysis(['app.py'])\n", {}, {}),
    ],
    ids=["debian", "older-list", "rpm", "repacked", "unreleased", "macro", "other-line-breaks", "no-number", "no-package"],
)
def test_the_entries_of_a_package_changelog(text, entries, older):
    assert packaged(text) == (entries, older)


@pytest.mark.parametrize(
    ("text", "inline", "older", "expected"),
    [
        (SPEC, {"2.0.0", "1.1.0"}, set(), []),
        (SPEC, {"2.1.0", "2.0.0", "1.1.0"}, set(), [6]),
        (SPEC, {"2.0.0", "1.2.0", "1.1.1", "1.1.0"}, set(), [8, 8]),
        (SPEC, {"2.0.0", "1.1.0", "1.0.0"}, set(), []),
        (SPEC, {"2.0.0"}, set(), [8]),
        (SPEC, {"2.0.0"}, {"1.1.0"}, []),
        (DEBIAN + OLDER, {"2.0.0", "1.1.0-rc1"}, {"1.0.0", "0.9.0"}, []),
        (DEBIAN + OLDER, {"2.0.0", "1.1.0-rc1"}, {"1.0.0", "0.9.5", "0.9.0", "0.8.0"}, [11, 11]),
        (DEBIAN + OLDER, {"2.0.0"}, {"1.1.0-rc1", "1.0.0", "0.9.0"}, [7]),
        (DEBIAN + OLDER, {"2.0.0", "1.1.0-rc1", "1.0.0"}, {"0.9.0"}, [10]),
        (DEBIAN.replace("unstable", "UNRELEASED", 1), {"1.1.0-rc1"}, set(), []),
        (DEBIAN.replace("unstable", "UNRELEASED", 1), {"2.0.0", "1.1.0-rc1"}, set(), []),
        ("# empty\n", {"2.0.0"}, set(), []),
    ],
    ids=["equal", "missing", "missing-between", "before-the-package", "unknown", "archived-keeps-entry", "window", "missing-older", "entry-of-archived", "listed-but-current", "release-to-come", "unreleased-package", "no-package"],
)
def test_a_package_changelog_holds_the_releases_of_the_project(text, inline, older, expected):
    assert gaps(text, inline, older) == expected
