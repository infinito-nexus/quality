import json
import os
import time

from tests.service.launcher import earlier_launcher
from tests.service.launcher.storage_faults import bound_names
from tests.service.support import TEXT_JOB, ident, load_launcher

launcher = load_launcher()
CANARY = "canary-report"


def published(harness, number, age_hours):
    path = harness.state / "reports" / f"{ident(number)}.json"
    path.write_text(json.dumps({"status": "done", "canary": CANARY}), encoding="utf-8")
    os.utime(path, (time.time() - age_hours * 3600, time.time() - age_hours * 3600))
    return path


def linked(harness, number, tier):
    ledger = harness.state / "ledger" / tier
    ledger.mkdir(parents=True, exist_ok=True)
    report = published(harness, number, 1)
    os.link(report, ledger / report.name)


def report_data(harness):
    return [path.relative_to(harness.state) for path in harness.state.rglob("*") if path.is_file() and CANARY in path.read_text(encoding="utf-8")]


def test_no_report_data_stays_behind_when_an_earlier_launcher_takes_over_a_store_with_ledger_links(harness):
    retention = harness.config["limits"]["retention_hours"]
    linked(harness, 1, "member")
    linked(harness, 2, "anonymous")
    harness.run()
    earlier_launcher.start_v1_5(harness.state, retention)
    assert len(report_data(harness)) == 2
    for path in (harness.state / "reports").iterdir():
        os.utime(path, (0, 0))
    earlier_launcher.start_v1_5(harness.state, retention)
    assert report_data(harness) == []


def test_ledger_links_of_an_earlier_release_keep_charging_their_tier(harness):
    linked(harness, 1, "member")
    harness.run()
    assert set(launcher.reports.held(harness.state, harness.config["limits"])) == {("member", ident(1))}


def test_a_ledger_link_whose_report_expired_goes_with_the_first_run(harness):
    linked(harness, 1, "registered")
    (harness.state / "reports" / f"{ident(1)}.json").unlink()
    (harness.state / "unstored").touch()
    harness.run()
    assert sorted(path.name for path in harness.state.iterdir()) == ["claimed", "reports", "spool"]
    assert report_data(harness) == []


def test_a_store_of_an_earlier_release_without_a_free_inode_leaves_at_most_one_report_without_its_tier(harness, monkeypatch):
    for number in (1, 2, 3):
        linked(harness, number, "member")
    bound_names(monkeypatch, launcher, harness.state, sum(1 for _path in harness.state.rglob("*")))
    assert harness.run() == 0
    tiers = [tier for tier, _principal in launcher.reports.held(harness.state, harness.config["limits"])]
    assert sorted(tiers) == ["anonymous", "member", "member"]


def test_a_report_with_both_its_job_file_and_its_ledger_link_is_charged_once(harness):
    linked(harness, 1, "member")
    harness.run()
    once = launcher.reports.held(harness.state, harness.config["limits"]).total()
    linked(harness, 2, "member")
    (harness.state / "claimed" / f"0-{ident(2)}.json").write_text(json.dumps(TEXT_JOB), encoding="utf-8")
    harness.run()
    assert launcher.reports.held(harness.state, harness.config["limits"]).total() == 2 * once


def test_a_job_an_earlier_release_left_running_on_a_full_store_shows_as_not_checked(harness, monkeypatch):
    young = published(harness, 1, 1)
    marker = harness.state / "reports" / f"{ident(2)}.running"
    marker.touch()
    bound_names(monkeypatch, launcher, harness.state, sum(1 for _path in harness.state.rglob("*")))
    assert harness.run() == 1
    assert young.exists() and not marker.exists()
    assert (harness.state / "reports" / f"{ident(2)}.json").read_bytes() == b""


def test_a_store_without_a_free_inode_expires_its_old_reports_and_then_takes_the_next_job(harness, monkeypatch):
    retention = harness.config["limits"]["retention_hours"]
    old = [published(harness, number, retention + 1) for number in range(1, 6)]
    young = published(harness, 6, 1)
    harness.submit(7, TEXT_JOB)
    bound_names(monkeypatch, launcher, harness.state, sum(1 for _path in harness.state.rglob("*")))
    assert harness.run() == 0
    assert not any(path.exists() for path in old) and young.exists()
    assert harness.report(7)["status"] == "done"
    assert [path.name for path in (harness.state / "claimed").iterdir()] == [f"2-{ident(7)}.json"]
