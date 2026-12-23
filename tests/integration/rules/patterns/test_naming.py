import pytest

from tests.integration.support import ROOT, findings_of_rule

FIXTURES = ROOT / "tests" / "unit" / "fixtures" / "naming"

LAYOUTS = [
    (
        "convention.docs-only-documents",
        ("docs/build.py", "docs/api/render.sh", "docs/app.js"),
        ("docs/guide.md", "docs/index.HTML", "docs/img/flow.svg", "docs/.nocheck", "docs/conf.py", "docs/Makefile", "docs/README", "docs/openapi.yml", "docs/theme.css", "tools/build.py", "service/docs/build.py"),
    ),
    (
        "convention.test-file-prefix",
        ("tests/check_a.py", "tests/unit/helpers.py", "roles/app/tests/unit/python/helpers.py"),
        ("tests/test_a.py", "tests/_scan.py", "tests/__init__.py", "tests/conftest.py", "tests/utils/clock.py", "tests/unit/fixtures/broken.py", "src/check_a.py", "tests/run.sh", "roles/app/tests/lint/python/test_a.py", "roles/app/tests/unit/python/fixtures/a.py", "roles/app/tests/e2e/cli/probe.py", "roles/app/files/probe.py"),
    ),
    (
        "convention.test-file-location",
        ("src/test_a.py", "test_b.py", "service/tests/test_c.py", "roles/app/files/test_d.py"),
        ("tests/test_a.py", "tests/unit/test_b.py", "src/contest_a.py", "src/test_a.sh", "roles/app/tests/unit/python/test_c.py", "ansible/roles/app/tests/unit/python/test_d.py"),
    ),
]


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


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


def rows(target, rule: str, *args: str) -> list:
    return findings_of_rule(target.check(*args, "--json", "--rule", rule), rule)


def test_a_name_without_emoji_or_longer_than_a_log_line_is_a_finding(target):
    path = ".github/workflows/names.yml"
    target.write(path, fixture("names.yml"))
    target.write("ci/names.yml", fixture("names.yml"))
    target.stage()
    assert rows(target, "convention.workflow-step-name", "--staged") == [(path, line) for line in (1, 6, 20, 24, 30)]


def test_only_a_workflow_a_person_starts_needs_a_name_that_fits_the_menu(target):
    for name in ("manual.yml", "short.yml", "reusable.yml"):
        target.write(f".github/workflows/{name}", fixture(name))
    target.stage()
    assert rows(target, "convention.workflow-dispatch-name", "--staged") == [(".github/workflows/manual.yml", 1)]


def test_the_prefix_of_a_workflow_file_names_its_trigger(target):
    names = {"scheduled.yml": ("cron-a.yml", "call-a.yml"), "reusable.yml": ("call-b.yml", "entry-b.yml"), "manual.yml": ("entry-c.yml", "build.yaml"), "clock.yml": ("cron-d.yml",), "nightly.yml": ("cron-e.yml",)}
    for source, paths in names.items():
        for path in paths:
            target.write(f".github/workflows/{path}", fixture(source))
    target.stage()
    found = [("build.yaml", 2), ("call-a.yml", 3), ("cron-d.yml", 1), ("cron-d.yml", 2), ("entry-b.yml", 2)]
    assert rows(target, "convention.workflow-file-prefix", "--staged") == [(f".github/workflows/{path}", line) for path, line in found]


def test_a_nocheck_waives_a_workflow_name(target):
    text = fixture("manual.yml").splitlines(keepends=True)
    rule = "convention.workflow-dispatch-name"
    target.write(".github/workflows/manual.yml", f"{text[0].rstrip()} # nocheck: {rule} -- the wiki links this name\n{''.join(text[1:])}")
    target.stage()
    assert rows(target, rule, "--staged") == []


def test_a_list_of_the_claude_settings_out_of_order_is_a_finding(target):
    target.write(".claude/settings.json", fixture("settings.json"))
    target.write("web/.claude/settings.json", fixture("settings.json"))
    target.stage()
    assert rows(target, "convention.claude-settings-order", "--staged") == [(".claude/settings.json", 7), (".claude/settings.json", 13)]


@pytest.mark.parametrize("text", ["", "[]", '{"permissions": {"allow": "a", "deny": [["b"], "a"]}}', "{broken", "[" * 20000, '{"permissions": {"allow": ["\\UFFFFFFFF"]}}', "name: \"\\UFFFFFFFF\"\n", "%YAML 1." + "1" * 5000 + "\n---\na: b\n"])
def test_settings_of_another_shape_are_no_finding(target, text):
    target.write(".claude/settings.json", text)
    target.write(".github/workflows/entry-a.yml", text)
    target.stage()
    assert rows(target, "convention.claude-settings-order", "--staged") == []
    assert rows(target, "convention.workflow-step-name", "--staged") == []


@pytest.mark.parametrize(
    ("branch", "fits"),
    [
        ("feature/ldap-integration", True),
        ("feature/web-app-matomo/ldap-integration", True),
        ("fix/dns-resolution/taiga-123", True),
        ("dependabot/npm_and_yarn/web/Next-15.1.0", True),
        ("alert-autofix-261", True),
        ("release/2.1.0", True),
        ("main", True),
        ("2.x", True),
        ("octocat-patch-1", True),
        ("release-1.2", True),
        ("123-fix-the-login", True),
        ("revert-12-feature/ldap", True),
        ("agent/shorter-guide", True),
        ("cloud/ldap", False),
        ("hotfix/ldap", False),
        ("feat/ldap", False),
        ("feature/LDAP", False),
        ("feature/ldap_login", False),
        ("feature", False),
        ("ldap-integration", False),
        ("fix/ldap-", False),
    ],
)
def test_a_branch_carries_a_known_prefix_and_a_topic(target, branch, fits):
    target.write("a.txt", "a\n")
    target.commit()
    target.git("checkout", "-q", "-B", branch)
    assert rows(target, "convention.branch-name", "--all") == ([] if fits else [(".", None)])


def test_neither_a_change_nor_a_detached_commit_is_judged_by_a_branch_name(target):
    target.write("a.txt", "a\n")
    target.commit()
    target.git("checkout", "-q", "-b", "wip")
    target.write("b.txt", "b\n")
    target.stage()
    assert rows(target, "convention.branch-name", "--staged") == []
    target.commit()
    target.git("checkout", "-q", "--detach")
    assert rows(target, "convention.branch-name", "--all") == []


def test_a_tag_of_the_same_name_does_not_change_the_name_of_a_branch(target):
    target.write("a.txt", "a\n")
    target.commit()
    target.git("checkout", "-q", "-b", "feature/ldap")
    target.git("tag", "feature/ldap")
    assert rows(target, "convention.branch-name", "--all") == []
