import contextlib
import errno
import json
import os
import threading
import time

import pytest

from tests.service.support import REPORT, TEXT_JOB, ident, load_launcher
from tests.unit.stubs import install_stub

launcher = load_launcher()
PAD = "x" * 1000


def padded(number):
    return {"status": "done", "pad": PAD, "number": number}


def stored_sizes(harness):
    return {path.name: path.stat().st_size for path in (harness.state / "reports").glob("*.json")}


def hold(harness, numbers, text):
    for number, age in zip(numbers, (300, 200, 100), strict=False):
        path = harness.state / "reports" / f"{ident(number)}.json"
        path.write_text(text, encoding="utf-8")
        os.utime(path, (time.time() - age, time.time() - age))
    return stored_sizes(harness)


@pytest.fixture(autouse=True)
def one_principal_may_fill_its_tier(harness):
    harness.config["limits"]["principal_percent"] = dict.fromkeys(launcher.TIERS, 100)


def store(harness, writer, number, tier):
    name = launcher.job_file_name(tier, ident(number), ident(number))
    (harness.state / "claimed" / name).touch()
    writer.write_report(name, padded(number))


def partly_written(_document, handle, **_options):
    handle.write('{"partial": ')
    raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))


def test_concurrent_writers_keep_the_report_store_within_its_share(harness, monkeypatch):
    size = len(json.dumps(padded(1), sort_keys=True))
    share = size * 3 // 2
    percent = harness.config["limits"]["report_percent"]["member"]
    harness.config["limits"]["state_bytes"] = share * launcher.reports.REPORT_SHARE * 100 // percent
    writer = launcher.Launcher(harness.config)
    meeting = threading.Barrier(2, timeout=1)
    has_room = launcher.reports.has_room

    def crowded(*needed):
        answer = has_room(*needed)
        with contextlib.suppress(threading.BrokenBarrierError):
            meeting.wait()
        return answer

    monkeypatch.setattr(launcher.reports, "has_room", crowded)
    workers = [threading.Thread(target=store, args=(harness, writer, number, "member")) for number in (1, 2)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    reasons = {number: harness.report(number).get("reason") for number in (1, 2)}
    (done,) = [number for number, reason in reasons.items() if reason is None]
    assert sorted(reasons.values(), key=str) == [None, "report storage full"]
    assert stored_sizes(harness)[f"{ident(done)}.json"] <= share


def test_recovery_keeps_a_finished_report_over_the_share(harness):
    finished = padded(1)
    final = harness.state / "reports" / f"{ident(1)}.json"
    final.write_text(json.dumps(finished, sort_keys=True), encoding="utf-8")
    (harness.state / "reports" / f"{ident(1)}.running").write_text("", encoding="utf-8")
    harness.config["limits"]["state_bytes"] = (final.stat().st_size + 10) * launcher.reports.REPORT_SHARE
    assert harness.run() == 0
    assert harness.report(1) == finished
    assert not (harness.state / "reports" / f"{ident(1)}.running").exists()


def test_report_over_the_store_share_is_stored_as_too_large(harness):
    held = hold(harness, (11, 12), "x" * 200)
    harness.config["limits"]["state_bytes"] = 2000 * launcher.reports.REPORT_SHARE
    harness.step(scan=(0, json.dumps({**REPORT, "notes": ["n" * 3000]})))
    harness.submit(1, TEXT_JOB)
    harness.run()
    assert harness.report(1)["reason"] == "too large"
    assert set(stored_sizes(harness)) == {*held, f"{ident(1)}.json"}


@pytest.mark.parametrize("full", [{"state_bytes": 3000 * launcher.reports.REPORT_SHARE}, {"state_inodes": 3 * launcher.reports.REPORT_SHARE}])
def test_a_full_share_keeps_every_held_report_and_takes_no_further_one(harness, full):
    held = hold(harness, (11, 12, 13), "x" * 1000)
    harness.config["limits"].update(full)
    harness.submit(1, TEXT_JOB)
    assert harness.run() == 0
    assert stored_sizes(harness) == held
    assert list((harness.state / "claimed").iterdir()) == []


def store_empty(harness, writer, number):
    (harness.state / "reports" / f"{ident(number)}.running").touch()
    store(harness, writer, number, "anonymous")
    path = harness.state / "reports" / f"{ident(number)}.json"
    assert path.stat().st_size == 0
    return path


def test_a_new_empty_report_does_not_renew_the_older_ones(harness, monkeypatch):
    monkeypatch.setattr(json, "dump", partly_written)
    writer = launcher.Launcher(harness.config)
    first = store_empty(harness, writer, 1)
    old = time.time() - harness.config["limits"]["retention_hours"] * 3600 - 60
    os.utime(first, (old, old))
    second = store_empty(harness, writer, 2)
    writer.expire()
    assert not first.exists() and second.exists()
    assert [path.name[2:34] for path in (harness.state / "claimed").iterdir()] == [ident(2)]


def test_anonymous_reports_leave_room_for_a_member_report(harness):
    harness.step(scan=(0, json.dumps({**REPORT, "notes": ["n" * 5000]})))
    harness.submit(1, TEXT_JOB)
    harness.run()
    size = stored_sizes(harness)[f"{ident(1)}.json"]
    harness.config["limits"]["state_bytes"] = (4 * size + 1000) * launcher.reports.REPORT_SHARE
    for number in (2, 3, 4, 5):
        harness.submit(number, TEXT_JOB)
    harness.run()
    harness.submit(6, TEXT_JOB, tier=0)
    harness.run()
    assert harness.report(5)["reason"] == "report storage full"
    assert harness.report(6)["status"] == "done"


def test_storage_failure_on_a_nearly_full_share_loses_no_held_report(harness, monkeypatch):
    held = hold(harness, (11, 12), "x" * 1000)
    harness.config["limits"]["state_bytes"] = (sum(held.values()) + 500) * launcher.reports.REPORT_SHARE * 2
    monkeypatch.setattr(json, "dump", partly_written)
    harness.submit(1, TEXT_JOB)
    assert harness.run() == 1
    assert {name: size for name, size in stored_sizes(harness).items() if name in held} == held
    assert stored_sizes(harness)[f"{ident(1)}.json"] == 0


def test_reports_of_one_tier_cannot_fill_the_share_of_another(harness):
    size = len(json.dumps(padded(0), sort_keys=True))
    harness.config["limits"]["state_bytes"] = size * 50 * launcher.reports.REPORT_SHARE
    writer = launcher.Launcher(harness.config)
    for number in range(1, 13):
        store(harness, writer, number, "registered")
    store(harness, writer, 99, "member")
    stored = [harness.report(number)["status"] for number in range(1, 13)]
    assert stored.count("done") <= 10
    assert harness.report(99)["status"] == "done"


def test_running_jobs_and_reports_stay_within_the_tier_inode_share(harness):
    harness.config["limits"].update(state_inodes=40, jobs_per_run=40)
    for number in range(1, 41):
        harness.submit(number, TEXT_JOB)
    claimed = launcher.Launcher(harness.config).claim()
    share = 40 // launcher.reports.REPORT_SHARE * harness.config["limits"]["report_percent"]["anonymous"]
    assert claimed
    assert len(claimed) * launcher.reports.REPORT_INODES * 100 <= share


def test_claim_without_a_free_inode_leaves_the_job_queued_and_fails_the_run(harness, monkeypatch, capsys):
    path = harness.submit(1, TEXT_JOB)
    claimer = launcher.Launcher(harness.config)

    def no_inode(*_args, **_options):
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

    monkeypatch.setattr(launcher, "open", no_inode, raising=False)
    assert claimer.claim() == []
    assert path.exists()
    assert claimer.unstored
    assert "not claimed" in capsys.readouterr().err


def nested(folder, levels):
    folder.mkdir()
    for _ in range(levels):
        folder = folder / "d"
        folder.mkdir()


@pytest.mark.parametrize("place", ["spool", "claimed"])
def test_a_deep_folder_named_like_a_job_stops_no_other_job(harness, place):
    folder = harness.state / place / f"2-{ident(1)}.json"
    nested(folder, 1500)
    harness.submit(2, TEXT_JOB)
    assert harness.run() == 0
    assert harness.report(2)["status"] == "done"
    assert not folder.is_dir()


def test_a_folder_that_stays_ends_no_run(harness, monkeypatch, capsys):
    monkeypatch.setattr(launcher.job_storage, "CLEAN_ENV", {"PATH": str(harness.root)})
    install_stub(harness.root, "rm", "shell/tool.sh", {"exit": 1})
    folder = harness.state / "spool" / f"2-{ident(1)}.json"
    folder.mkdir()
    assert launcher.Launcher(harness.config).waiting() == []
    assert folder.is_dir()
    assert "a directory in spool was not removed" in capsys.readouterr().err
