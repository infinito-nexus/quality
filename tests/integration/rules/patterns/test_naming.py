import pytest

from tests.integration.support import findings_of_rule

LAYOUTS = [
    (
        "convention.docs-only-documents",
        ("docs/build.py", "docs/api/render.sh", "docs/data.json"),
        ("docs/guide.md", "docs/index.HTML", "docs/img/flow.svg", "docs/.nocheck", "docs/conf.py", "tools/build.py", "service/docs/build.py"),
    ),
    (
        "convention.test-file-prefix",
        ("tests/check_a.py", "tests/unit/helpers.py"),
        ("tests/test_a.py", "tests/_scan.py", "tests/__init__.py", "tests/conftest.py", "tests/utils/clock.py", "tests/unit/fixtures/broken.py", "src/check_a.py", "tests/run.sh"),
    ),
    (
        "convention.test-file-location",
        ("src/test_a.py", "test_b.py", "service/tests/test_c.py"),
        ("tests/test_a.py", "tests/unit/test_b.py", "src/contest_a.py", "src/test_a.sh"),
    ),
]


@pytest.mark.parametrize("layout", LAYOUTS, ids=[layout[0] for layout in LAYOUTS])
def test_a_misplaced_or_misnamed_file_is_a_finding(target, layout):
    rule, hits, clean = layout
    for path in hits + clean:
        target.write(path, "# nocheck: none -- a\n" if path.endswith(".nocheck") else "x\n")
    target.stage()
    assert sorted(findings_of_rule(target.check("--staged", "--json", "--rule", rule), rule)) == sorted((path, None) for path in hits)


@pytest.mark.parametrize("layout", LAYOUTS, ids=[layout[0] for layout in LAYOUTS])
def test_a_nocheck_file_waives_a_name_for_its_folder(target, layout):
    rule, (path, *_), _ = layout
    folder = path.rsplit("/", maxsplit=1)[0]
    target.write(path, "x\n")
    target.write(f"{folder}/.nocheck", f"# nocheck: {rule} -- the build reads it here\n")
    target.stage()
    assert findings_of_rule(target.check("--staged", "--json", "--rule", rule), rule) == []
