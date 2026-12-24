import errno
import json
import os

import pytest

from tests.service.support import REPORT, TEXT_JOB, ident, load_launcher

launcher = load_launcher()
ALICE, BOB = "a" * 32, "b" * 32
ANONYMOUS = 2
TIER_REPORTS, VISITOR_REPORTS = 100, 10


@pytest.fixture(autouse=True)
def visitor_share(harness):
    limits = harness.config["limits"]
    limits["report_percent"]["anonymous"], limits["principal_percent"]["anonymous"] = 50, 10
    limits["state_inodes"] = TIER_REPORTS * launcher.reports.REPORT_INODES * launcher.reports.REPORT_SHARE * 2
    limits["state_bytes"] = limits["state_inodes"] * 1000


def submit_as(harness, number, principal):
    job = harness.submit(number, TEXT_JOB, tier=ANONYMOUS)
    job.rename(job.with_name(f"{ANONYMOUS}-{ident(number)}-{principal}.json"))


def keep(harness, numbers, principal):
    for number in numbers:
        (harness.state / "claimed" / f"{ANONYMOUS}-{ident(number)}-{principal}.json").touch()
        (harness.state / "reports" / f"{ident(number)}.json").write_text("{}", encoding="utf-8")


def done(harness, numbers):
    reports = {number: harness.report(number) for number in numbers}
    return [number for number, report in reports.items() if report and report["status"] == "done"]


def test_a_visitor_who_used_their_share_gets_no_further_report_while_the_next_one_does(harness):
    keep(harness, range(VISITOR_REPORTS), ALICE)
    submit_as(harness, 11, ALICE)
    submit_as(harness, 12, BOB)
    assert harness.run() == 0
    assert done(harness, (11, 12)) == [12]
    assert not list((harness.state / "spool").iterdir())
    assert not [path for path in harness.state.rglob("*") if ident(11) in path.name]


def test_a_visitor_below_their_share_gets_the_next_report(harness):
    keep(harness, range(VISITOR_REPORTS - 1), ALICE)
    submit_as(harness, 11, ALICE)
    harness.run()
    assert done(harness, (11,)) == [11]


def test_jobs_taken_at_the_same_time_share_one_room(harness):
    keep(harness, range(VISITOR_REPORTS - 2), ALICE)
    for number in (11, 12, 13, 14):
        submit_as(harness, number, ALICE)
    harness.run()
    assert done(harness, (11, 12, 13, 14)) == [11, 12]


def test_ten_visitors_who_each_take_all_they_can_leave_room_for_the_next(harness):
    limits = harness.config["limits"]
    least = launcher.reports.charge(limits, 0)
    numbers = iter(range(100, 100 + TIER_REPORTS))
    for visitor in range(10):
        principal = ident(visitor)
        while launcher.reports.has_room(harness.state, limits, launcher.job_file_name("anonymous", ident(1), principal), least):
            keep(harness, (next(numbers),), principal)
    submit_as(harness, 11, BOB)
    harness.run()
    assert done(harness, (11,)) == [11]


def no_room_for_the_document(_document, _handle, **_options):
    raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))


def test_empty_reports_use_up_the_share_of_their_visitor_like_any_other(harness, monkeypatch):
    monkeypatch.setattr(json, "dump", no_room_for_the_document)
    keep(harness, range(VISITOR_REPORTS - 1), ALICE)
    for number in (11, 12):
        submit_as(harness, number, ALICE)
        harness.run()
    sizes = {path.name: path.stat().st_size for path in (harness.state / "reports").iterdir()}
    assert sizes[f"{ident(11)}.json"] == 0
    assert f"{ident(12)}.json" not in sizes


def test_a_report_larger_than_the_rest_of_the_share_is_replaced_by_its_refusal(harness):
    share = harness.config["limits"]["state_bytes"] // 2 * 50 // 100 * 10 // 100
    most = harness.config["limits"]["report_text_chars"]
    harness.step(scan=(0, json.dumps({**REPORT, "notes": ["n" * most] * (share * 6 // 10 // most)})))
    for number in (11, 12):
        submit_as(harness, number, ALICE)
    submit_as(harness, 13, BOB)
    harness.config["limits"]["concurrency"] = 1
    harness.run()
    assert done(harness, (11, 12, 13)) == [11, 13]
    assert harness.report(12)["reason"] == "report storage full"


def test_a_report_without_an_entry_counts_for_nobody_else(harness):
    for number in range(TIER_REPORTS // 2):
        (harness.state / "reports" / f"{ident(number)}.json").write_text("{}", encoding="utf-8")
    keep(harness, (60,), ALICE)
    charges = launcher.reports.held(harness.state, harness.config["limits"])
    cost = launcher.reports.charge(harness.config["limits"], 0)
    assert charges["anonymous", ALICE] == cost
    assert charges["anonymous", ident(0)] == cost
    assert {tier for tier, _principal in charges} == {"anonymous"}


def test_a_report_may_fill_the_share_of_its_visitor_to_the_last_byte(harness):
    limits = harness.config["limits"]
    share = launcher.reports.allowance(limits, "anonymous", 0)
    name = launcher.job_file_name("anonymous", ident(1), ALICE)
    (harness.state / "claimed" / name).touch()
    refusals = [launcher.reports.refusal(harness.state, limits, name, size) for size in (share, share + 1)]
    keep(harness, (2,), ALICE)
    rest = share - launcher.reports.charge(limits, 0)
    refusals += [launcher.reports.refusal(harness.state, limits, name, size) for size in (rest, rest + 1)]
    assert refusals == [None, "too large", None, "report storage full"]
