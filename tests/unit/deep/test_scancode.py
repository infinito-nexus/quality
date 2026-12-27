import json
import socket

import pytest

from quality import QualityError
from quality.adapters import bind_files, scancode
from quality.adapters.base import Command
from quality.legal.checks import NO_SCAN, REASONS, split_unchecked, unchecked_notes
from tests.unit.deep.support import DATA, bound_of, snapshot_of

ORIGIN = "legal.foreign-origin"
COPYRIGHT = "legal.foreign-copyright"
PREFIX = [scancode.LIMIT, "120"]
TIMEOUT = "ERROR: for scanner: licenses:\nERROR: Processing interrupted: timeout after 120 seconds."
CRASH = "ERROR: for scanner: licenses:\nTraceback (most recent call last):\nValueError: boom"
MIT = "MIT License\n\nCopyright (c) 2026 Example Project\n"


def entry(index: int, name: str, errors: list) -> dict:
    return {"path": f"{index}/{name}", "type": "file", "scan_errors": errors, "license_detections": [], "copyrights": [], "holders": [], "scan_timings": {"licenses": 0.1}}


def report(files: list, header_errors: list) -> bytes:
    return json.dumps({"headers": [{"errors": header_errors}], "license_rule_references": [], "files": files}).encode()


def judged(snapshot, files: dict, document: bytes) -> list:
    bound = [bound_of(ORIGIN, "scancode", files), bound_of(COPYRIGHT, "scancode", files)]
    return scancode.parse(document, Command(PREFIX, list(files), bound), snapshot)


def test_scancode_never_receives_a_gettext_catalogue():
    kinds = {"a.py": frozenset({"python"}), "locale/de/docs.po": frozenset(), "messages.pot": frozenset()}
    bound = bind_files(DATA, DATA.bindings()["scancode"], kinds, lambda _rule: True)
    assert sorted((item.binding.rule.id, item.files) for item in bound) == [(COPYRIGHT, ["a.py"]), (ORIGIN, ["a.py"])]


def test_a_scancode_timeout_leaves_the_file_unchecked(tmp_path):
    snapshot = snapshot_of(tmp_path, {"a.py": "y = 1\n"})
    files = {"a.py": "python"}
    hits = judged(snapshot, files, report([entry(0, "file.py", [TIMEOUT])], ["Path: in/0/file.py"]))
    findings, undecided = split_unchecked(hits)
    assert findings == []
    assert sorted((hit.rule.id, hit.path, hit.line, hit.ids) for hit in undecided) == [
        (COPYRIGHT, "a.py", None, frozenset({NO_SCAN})),
        (ORIGIN, "a.py", None, frozenset({NO_SCAN})),
    ]
    assert unchecked_notes(undecided) == [f"unchecked: a.py: {REASONS[NO_SCAN]}"]


def slowed(scan: dict) -> dict:
    return {**scan, "scan_timings": {"licenses": 0.1, "copyrights": scancode.soft_limit(120)}}


def test_a_file_past_the_soft_limit_keeps_its_findings_and_is_named_unchecked(tmp_path):
    snapshot = snapshot_of(tmp_path, {"LICENSE": MIT, "a.py": "y = 1\n"})
    scans = [slowed(holding(0, "file.py", "Copyright 2024 Foo GmbH", "Foo GmbH")), entry(1, "file", [])]
    findings, undecided = split_unchecked(judged(snapshot, {"a.py": "python"}, report(scans, [])))
    assert [(hit.rule.id, hit.path) for hit in findings] == [(COPYRIGHT, "a.py")]
    assert unchecked_notes(undecided) == [f"unchecked: a.py: {REASONS[NO_SCAN]}"]


def test_a_licence_file_past_the_soft_limit_leaves_the_holders_of_its_files_unchecked(tmp_path):
    scans = [holding(0, "file.py", "Copyright 2024 Foo GmbH", "Foo GmbH"), slowed(entry(1, "file", []))]
    assert holder_findings(tmp_path, {"LICENSE": MIT, "a.py": "y = 1\n"}, scans) == [(COPYRIGHT, "a.py", frozenset({NO_SCAN}))]


def test_a_timed_out_licence_file_leaves_the_holders_of_its_files_unchecked(tmp_path):
    snapshot = snapshot_of(tmp_path, {"LICENSE": MIT, "a.py": "# Copyright (c) 2026 Someone\ny = 1\n"})
    files = {"a.py": "python"}
    scanned = entry(0, "file.py", [])
    scanned["copyrights"] = [{"copyright": "Copyright (c) 2026 Someone", "start_line": 1}]
    scanned["holders"] = [{"holder": "Someone", "start_line": 1}]
    document = report([scanned, entry(1, "file", [TIMEOUT])], ["Path: in/1/file"])
    hits = judged(snapshot, files, document)
    assert [(hit.rule.id, hit.path, hit.ids) for hit in hits] == [(COPYRIGHT, "a.py", frozenset({NO_SCAN}))]


@pytest.mark.parametrize(
    ("errors", "header_errors", "message"),
    [
        ([CRASH], ["Path: in/0/file.py"], "^scancode could not scan a file, so it stays unchecked$"),
        ([TIMEOUT, CRASH], ["Path: in/0/file.py"], "^scancode could not scan a file, so it stays unchecked$"),
        ([TIMEOUT], ["Path: in/0/file.py", "Timeout waiting for resource. Path unknown."], "^scancode reported an error"),
        ([], ["Path: in/0/file.py"], "^scancode reported an error"),
    ],
    ids=["other-error", "timeout-and-other-error", "codebase-error", "header-only"],
)
def test_any_scancode_error_but_a_timeout_aborts_the_run(tmp_path, errors, header_errors, message):
    snapshot = snapshot_of(tmp_path, {"a.py": "y = 1\n"})
    with pytest.raises(QualityError, match=message):
        judged(snapshot, {"a.py": "python"}, report([entry(0, "file.py", errors)], header_errors))


@pytest.mark.parametrize(
    ("log", "cause"),
    [
        (b"", "no error output"),
        (b"Traceback (most recent call last):\n  File x\nPermissionError: [Errno 1] Operation not permitted\n\n", "PermissionError: [Errno 1] Operation not permitted"),
    ],
    ids=["silent", "traceback"],
)
def test_a_scancode_run_without_a_report_aborts_the_run_naming_its_last_error(tmp_path, log, cause):
    snapshot = snapshot_of(tmp_path, {"a.py": "y = 1\n"})
    files = {"a.py": "python"}
    bound = [bound_of(ORIGIN, "scancode", files), bound_of(COPYRIGHT, "scancode", files)]
    with pytest.raises(QualityError) as raised:
        scancode.parse(b"", Command(PREFIX, list(files), bound, log=log), snapshot)
    assert str(raised.value) == f"scancode wrote no report, so its files stay unchecked: {cause}"


def scancode_prefix(threads: int, files: int) -> list:
    bound = [bound_of(ORIGIN, "scancode", {f"{index}.py": "python" for index in range(files)})]
    [command] = scancode.commands(bound, {**DATA.tool("scancode"), "threads": threads}, None)
    return command.prefix


def refused(*_args):
    raise PermissionError(1, "Operation not permitted")


@pytest.mark.parametrize(("owner", "name"), [(socket, "socket"), (socket.socket, "bind")], ids=["create", "bind"])
def test_scancode_runs_in_process_where_no_unix_listener_opens(monkeypatch, owner, name):
    monkeypatch.setattr(owner, name, refused)
    prefix = scancode_prefix(2, 100)
    assert prefix.count("--processes") == 1
    assert prefix[prefix.index("--processes") + 1] == "0"


@pytest.mark.parametrize(("threads", "files", "expected"), [(1, 100, "0"), (3, 100, "3"), (3, 9, "0")])
def test_scancode_keeps_a_process_pool_only_where_two_workers_have_enough_files(monkeypatch, threads, files, expected):
    monkeypatch.setattr(scancode, "unix_sockets", lambda: True)
    prefix = scancode_prefix(threads, files)
    assert [prefix[index + 1] for index, arg in enumerate(prefix) if arg == "--processes"] == [expected]


def holding(index: int, name: str, statement: str, holder: str) -> dict:
    found = entry(index, name, [])
    found["copyrights"] = [{"copyright": statement, "start_line": 1}]
    found["holders"] = [{"holder": holder, "start_line": 1}]
    return found


def holder_findings(tmp_path, files: dict, entries: list) -> list:
    snapshot = snapshot_of(tmp_path, files)
    hits = judged(snapshot, {"a.py": "python"}, report(entries, []))
    return [(hit.rule.id, hit.path, hit.ids) for hit in hits]


@pytest.mark.parametrize(
    ("statement", "holder", "expected"),
    [
        ("(c)", "c", False),
        ("(c) => c.version", "c.version", False),
        ("_own_currency(c)", "c", False),
        ("(c) 2024 Foo GmbH", "Foo GmbH", True),
        ("(C) Foo GmbH", "Foo GmbH", True),
        ("Copyright Foo GmbH", "Foo GmbH", True),
        ("\u00a9 2024 Foo GmbH", "Foo GmbH", True),
    ],
    ids=["bare-c", "arrow-function", "call-argument", "year", "name", "copyright-word", "copyright-sign"],
)
def test_only_a_copyright_sign_with_a_year_or_name_makes_a_holder(tmp_path, statement, holder, expected):
    files = {"LICENSE": MIT, "a.py": "y = 1\n"}
    found = holder_findings(tmp_path, files, [holding(0, "file.py", statement, holder), entry(1, "file", [])])
    assert [hit[:2] for hit in found] == ([("legal.foreign-copyright", "a.py")] if expected else [])


def own_file_findings(tmp_path, holder: str, licence_holder: str, notice_holder: str | None) -> list:
    files = {"LICENSE.txt": MIT, "a.py": "y = 1\n"}
    scans = [holding(0, "file.py", f"Copyright 2024 {holder}", holder), holding(1, "file.txt", "Copyright 1991 X", licence_holder)]
    if notice_holder is not None:
        files["NOTICE"] = f"Copyright 2026 {notice_holder}\n"
        scans.append(holding(2, "file", "Copyright 2026 X", notice_holder))
    return holder_findings(tmp_path, files, scans)


@pytest.mark.parametrize(
    ("holder", "licence_holder", "notice_holder", "foreign"),
    [
        ("Unicode, Inc.", "Unicode, Inc.", None, False),
        ("Unicode, Inc.", "Example Project", "Unicode, Inc.", False),
        ("Unicode®, Inc.", "Unicode, Inc.", None, False),
        ("Unicode, Inc.", "Example Project", "Other", True),
        ("Unicode, Inc.", "Example Project", None, True),
    ],
    ids=["licence-txt-names-holder", "notice-names-holder", "trademark-sign-ignored", "neither-names-holder", "no-notice"],
)
def test_a_holder_named_by_the_licence_txt_or_notice_of_its_folder_is_own(tmp_path, holder, licence_holder, notice_holder, foreign):
    found = own_file_findings(tmp_path, holder, licence_holder, notice_holder)
    assert [hit[:2] for hit in found] == ([("legal.foreign-copyright", "a.py")] if foreign else [])


