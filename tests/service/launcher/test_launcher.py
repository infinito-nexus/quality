import base64
import json

import pytest

from tests.service import webapp
from tests.service.support import (
    ACCEPTED_URLS,
    FINDING,
    REJECTED_URLS,
    REPORT,
    TEXT_JOB,
    load_launcher,
)

launcher = load_launcher()


@pytest.mark.parametrize("url", ACCEPTED_URLS)
def test_url_validation_accepts(url):
    assert launcher.valid_url(url)


@pytest.mark.parametrize("url", REJECTED_URLS)
def test_url_validation_rejects(url):
    assert not launcher.valid_url(url)


@pytest.mark.parametrize(
    ("name", "expected"),
    [("../../x.py", "x.py"), (".git/config", "config"), ("a\nb.py", "a_b.py"), ("..\\..\\y.sh", "y.sh"), ("", "upload")],
)
def test_filename_normalised(name, expected):
    assert launcher.safe_name(name) == expected


def encoded(data):
    return base64.b64encode(data).decode()


def test_parse_job_kinds():
    url = launcher.parse_job(json.dumps({"kind": "url", "url": "https://example.org/a"}), 10)
    assert url == {"kind": "url", "url": "https://example.org/a"}
    text = launcher.parse_job(json.dumps({"kind": "text", "language": "python", "content": encoded(b"x")}), 10)
    assert text["name"] == "snippet.py"
    upload = launcher.parse_job(json.dumps({"kind": "file", "name": "../a.py", "content": encoded(b"x")}), 10)
    assert upload["name"] == "a.py"


@pytest.mark.parametrize(
    ("job", "reason"),
    [
        ({"kind": "url", "url": "http://example.org/a"}, "invalid url"),
        ({"kind": "shell"}, "invalid job"),
        ({"kind": "text", "language": "cobol", "content": encoded(b"x")}, "invalid language"),
        ({"kind": "file", "name": "a", "content": "!!"}, "invalid content"),
        ({"kind": "file", "name": "a", "content": encoded(b"x" * 11)}, "too large"),
        ({"kind": "url", "url": "https://example.org/a", "image": "evil"}, None),
    ],
)
def test_parse_job_refuses(job, reason):
    if reason is None:
        assert "image" not in launcher.parse_job(json.dumps(job), 10)
        return
    with pytest.raises(launcher.JobFailed, match=reason):
        launcher.parse_job(json.dumps(job), 10)


def test_parse_job_deep_nesting_raises():
    with pytest.raises((RecursionError, launcher.JobFailed)):
        launcher.parse_job("[" * 100000 + "]" * 100000, 10)


def report(**changes):
    return {**REPORT, "findings": [dict(FINDING)], **changes}


def test_report_schema_accepts_runner_output():
    assert launcher.fits(report(), launcher.REPORT)
    ignored = [{"rule": "clean.folder-items", "paths": ["."], "reason": "why"}]
    nocheck = [{"path": "a.py", "line": 3, "rule": "x"}]
    assert launcher.fits(report(ignored=ignored, nocheck=nocheck), launcher.REPORT)
    assert launcher.fits(report(findings=[{**FINDING, "lens": "SRP"}], architecture=75), launcher.REPORT)
    assert launcher.fits(report(legal=50, legal_blockers=1, legal_unchecked=2), launcher.REPORT)
    assert launcher.fits(report(findings=[{**FINDING, "value": "while"}, {**FINDING, "value": 6}]), launcher.REPORT)
    assert launcher.fits(report(ux=90), launcher.REPORT)
    assert launcher.fits(report(ux=None), launcher.REPORT)
    assert launcher.fits(report(findings=[{**FINDING, "related": [RELATED]}, dict(FINDING)]), launcher.REPORT)


RELATED = {"path": "b.py", "start": 10, "end": 14}


@pytest.mark.parametrize(
    "document",
    [
        report(findings=[{**FINDING, "related": {}}]),
        report(findings=[{**FINDING, "related": [{**RELATED, "start": True}]}]),
        report(findings=[{**FINDING, "related": [{**RELATED, "end": "14"}]}]),
        report(findings=[{**FINDING, "related": [{"path": "b.py", "start": 10}]}]),
        report(findings=[{**FINDING, "related": [{**RELATED, "message": "leak"}]}]),
        report(extra=1),
        report(findings=[{"rule": "r"}]),
        report(findings=[{**report()["findings"][0], "line": True}]),
        report(findings=[{**report()["findings"][0], "severity": "fatal"}]),
        report(findings=[{**report()["findings"][0], "message": "leak"}]),
        report(findings=[{**report()["findings"][0], "lens": 1}]),
        report(findings=[{**report()["findings"][0], "value": ["while"]}]),
        report(findings=[{**report()["findings"][0], "value": True}]),
        report(architecture="100"),
        report(architecture=True),
        {key: value for key, value in report().items() if key != "architecture"},
        report(ux="90"),
        report(ux=True),
        report(legal="100"),
        report(legal=True),
        report(legal_blockers=True),
        report(legal_unchecked="1"),
        report(legal_unchecked=1.0),
        *({key: value for key, value in report().items() if key != name} for name in ("legal", "legal_blockers", "legal_unchecked")),
        report(notes=[1]),
        report(findings={}),
        [],
    ],
)
def test_report_schema_refuses(document):
    assert not launcher.fits(document, launcher.REPORT)


def scanned(harness, result):
    """
    Args:
        harness: The launcher's test bench.
        result: What the scan step prints as JSON.

    Returns:
        The stored report of one job.
    """
    harness.step(scan=(0, json.dumps(result)))
    harness.submit(1, TEXT_JOB)
    harness.run()
    return harness.report(1)


def test_a_report_of_a_million_empty_entries_is_invalid(harness):
    million = report(unchecked=[""] * 1_000_000)
    assert len(json.dumps(million)) < harness.config["limits"]["report_bytes"]
    assert scanned(harness, million)["reason"] == "invalid report"


@pytest.mark.parametrize(("most", "reason"), [(9, None), (8, "invalid report")], ids=["at-the-limit", "one-more"])
def test_entries_count_over_all_lists_and_the_lists_inside_them(harness, most, reason):
    harness.config["limits"]["report_entries"] = most
    ignored = [{"rule": "clean.folder-items", "paths": ["a", "b", "c"], "reason": "why"}]
    result = report(findings=[{**FINDING, "related": [RELATED, RELATED]}], ignored=ignored, notes=["n"], unchecked=["u"])
    assert scanned(harness, result)["reason"] == reason


def test_every_long_text_of_a_report_is_cut_and_marked(harness, tmp_path):
    most = harness.config["limits"]["report_text_chars"]
    long, whole = "x" * (most + 1), "y" * most
    ignored = [{"rule": "clean.folder-items", "paths": [f"docs/{long}", whole], "reason": f"because {long}"}]
    notes = [f"not_covered: tool gitleaks: {long}", f"unchecked: {long}"]
    result = scanned(harness, report(findings=[{**FINDING, "path": f"src/{long}"}], ignored=ignored, notes=notes))["result"]
    [entry] = result["ignored"]
    cut = [entry["reason"], entry["paths"][0], *result["notes"], result["findings"][0]["path"]]
    assert [(len(text), text.endswith("x […]")) for text in cut] == [(most, True)] * len(cut)
    assert entry["paths"][1] == whole and result["findings"][0]["summary"] == FINDING["summary"]
    page = webapp.report_page(tmp_path, 1)
    assert page.count("x […]") == len(cut) and long not in page


def test_job_file_name_orders_members_first():
    names = [launcher.job_file_name(tier, "a" * 32, "b" * 32) for tier in ("anonymous", "member", "registered")]
    assert sorted(names)[0].startswith("0-")
    assert all(launcher.JOB_FILE.match(name) for name in names)
