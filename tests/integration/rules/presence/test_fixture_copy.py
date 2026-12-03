import json

from tests.integration.support import findings_of_rule, report

COPY = "test.fixture-copy"
REFUSED = "clean.refused-waiver"
STATIC = "roles/runner/files/entrypoint.sh"
FIXTURE = "tests/fixtures/github.json"
SCRIPT = '#!/bin/sh\nset -eu\nexec runner "$@"\n'
TEMPLATE = '#!/bin/sh\nexec {{ binary }} "$@"\nexit 0\n'
RENDERED = '#!/bin/sh\nexec runner "$@"\nexit 0\n'


def fixture_of(values: dict) -> str:
    return json.dumps(values, indent=2) + "\n"


def all_findings(result) -> list:
    return sorted((item["rule"], item["path"], item["line"]) for item in report(result)["findings"])


def test_all_reports_the_copy_and_not_the_rendered_template(target):
    target.write(STATIC, SCRIPT)
    target.write("roles/runner/templates/start.sh.j2", TEMPLATE)
    target.write(FIXTURE, fixture_of({"start": RENDERED, "entrypoint": SCRIPT}))
    target.commit()
    result = target.check("--all", "--rule", COPY, "--json")
    assert result.returncode == 1
    assert all_findings(result) == [(COPY, FIXTURE, 3)]


def test_waivers_of_the_rule_are_refused_and_leave_the_finding(target):
    fixture = "tests/fixtures/github.yml"
    value = json.dumps(SCRIPT)
    target.write(STATIC, SCRIPT)
    target.write(".qualityignore.yml", f"- rule: {COPY}\n  paths: [tests/]\n  reason: the runner reads this copy\n")
    target.write(fixture, f"entrypoint: {value}  # nocheck: {COPY} -- the runner reads this copy\n")
    target.commit()
    result = target.check("--all", "--rule", COPY, "--rule", REFUSED, "--json")
    assert all_findings(result) == [(REFUSED, ".qualityignore.yml", 1), (REFUSED, fixture, 1), (COPY, fixture, 1)]
    assert report(result)["ignored"] == []


def test_a_differential_run_reports_a_new_copy_and_not_an_old_one(target, mode):
    target.write(STATIC, SCRIPT)
    target.write("tests/fixtures/old.json", fixture_of({"entrypoint": SCRIPT}))
    target.write("README.md", "# Runner\n")
    target.start_feature(mode)
    target.write("README.md", "# Runner image\n")
    target.write(FIXTURE, fixture_of({"entrypoint": SCRIPT}))
    target.advance(mode)
    assert findings_of_rule(target.judge(mode, "--rule", COPY, "--json"), COPY) == [(FIXTURE, 2)]
