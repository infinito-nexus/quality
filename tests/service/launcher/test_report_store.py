import contextlib
import errno
import json
import os
import threading
import time

from tests.service.support import REPORT, TEXT_JOB, ident, load_launcher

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


def partly_written(_document, handle, **_options):
    handle.write('{"partial": ')
    raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))


def test_concurrent_writers_keep_the_report_store_within_its_share(harness, monkeypatch):
    size = len(json.dumps(padded(1), sort_keys=True))
    share = size * 3 // 2
    percent = harness.config["limits"]["report_percent"]["member"]
    harness.config["limits"]["state_bytes"] = share * launcher.REPORT_SHARE * 100 // percent
    writer = launcher.Launcher(harness.config)
    meeting = threading.Barrier(2, timeout=1)
    has_room = launcher.Launcher.has_room

    def crowded(self, *needed):
        answer = has_room(self, *needed)
        with contextlib.suppress(threading.BrokenBarrierError):
            meeting.wait()
        return answer

    monkeypatch.setattr(launcher.Launcher, "has_room", crowded)
    workers = [threading.Thread(target=writer.write_report, args=(ident(number), padded(number), "member")) for number in (1, 2)]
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
    harness.config["limits"]["state_bytes"] = (final.stat().st_size + 10) * launcher.REPORT_SHARE
    assert harness.run() == 0
    assert harness.report(1) == finished
    assert not (harness.state / "reports" / f"{ident(1)}.running").exists()


def test_report_over_the_store_share_is_stored_as_too_large(harness):
    held = hold(harness, (11, 12), "x" * 200)
    harness.config["limits"]["state_bytes"] = 2000 * launcher.REPORT_SHARE
    harness.step(scan=(0, json.dumps({**REPORT, "notes": ["n" * 3000]})))
    harness.submit(1, TEXT_JOB)
    harness.run()
    assert harness.report(1)["reason"] == "too large"
    assert set(stored_sizes(harness)) == {*held, f"{ident(1)}.json"}


def test_full_byte_share_keeps_every_held_report_and_fails_the_new_one_as_storage_full(harness):
    held = hold(harness, (11, 12), "x" * 1000)
    harness.config["limits"]["state_bytes"] = (sum(held.values()) + 10) * launcher.REPORT_SHARE
    harness.submit(1, TEXT_JOB)
    harness.run()
    assert harness.report(1)["reason"] == "report storage full"
    assert {name: size for name, size in stored_sizes(harness).items() if name in held} == held


def test_full_inode_share_keeps_every_held_report_and_stores_the_new_one_as_the_empty_marker(harness):
    held = hold(harness, (11, 12, 13), "{}")
    harness.config["limits"]["state_inodes"] = len(held) * launcher.REPORT_SHARE
    harness.submit(1, TEXT_JOB)
    assert harness.run() == 1
    assert stored_sizes(harness) == {**held, f"{ident(1)}.json": 0}


def crowd(harness, writer, numbers):
    held = hold(harness, (11, 12, 13), "{}")
    harness.config["limits"]["state_inodes"] = len(held) * launcher.REPORT_SHARE
    for number in numbers:
        (harness.state / "reports" / f"{ident(number)}.running").write_text("", encoding="utf-8")
        writer.write_report(ident(number), padded(number), "anonymous")
    return held


def unstored_path(harness):
    return harness.state / launcher.reports.UNSTORED


def test_fallback_reports_share_one_inode_and_no_ledger_entry(harness):
    writer = launcher.Launcher(harness.config)
    crowd(harness, writer, (1, 2, 3))
    shared = unstored_path(harness).stat()
    for number in (1, 2, 3):
        assert (harness.state / "reports" / f"{ident(number)}.json").stat().st_ino == shared.st_ino
    assert shared.st_nlink == 4
    assert list((harness.state / "ledger" / "anonymous").iterdir()) == []


def test_fallback_reports_are_not_charged_to_any_tier(harness):
    writer = launcher.Launcher(harness.config)
    held = crowd(harness, writer, (1, 2, 3, 4))
    assert len(launcher.reports.held(harness.state, "anonymous")) == len(held)
    assert len(launcher.reports.held(harness.state, "member")) == len(held)


def no_shared_file(_state, _final):
    raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))


def test_a_report_the_shared_file_cannot_take_is_charged_to_its_own_tier_only(harness, monkeypatch):
    writer = launcher.Launcher(harness.config)
    monkeypatch.setattr(launcher.reports, "link_unstored", no_shared_file)
    held = crowd(harness, writer, (1,))
    assert (harness.state / "ledger" / "anonymous" / f"{ident(1)}.json").exists()
    assert len(launcher.reports.held(harness.state, "member")) == len(held)


def test_fallback_reports_expire_together_and_leave_no_link_behind(harness):
    writer = launcher.Launcher(harness.config)
    crowd(harness, writer, (1, 2))
    old = time.time() - harness.config["limits"]["retention_hours"] * 3600 - 60
    for path in (*(harness.state / "reports").glob("*.json"), unstored_path(harness)):
        os.utime(path, (old, old))
    writer.expire()
    assert not any((harness.state / "reports" / f"{ident(number)}.json").exists() for number in (1, 2))
    assert not unstored_path(harness).exists()
    assert list((harness.state / "ledger" / "anonymous").iterdir()) == []


def test_a_new_fallback_report_keeps_the_older_ones_until_it_expires_itself(harness):
    writer = launcher.Launcher(harness.config)
    crowd(harness, writer, (1,))
    old = time.time() - harness.config["limits"]["retention_hours"] * 3600 - 60
    os.utime(unstored_path(harness), (old, old))
    writer.write_report(ident(2), padded(2), "anonymous")
    writer.expire()
    assert (harness.state / "reports" / f"{ident(1)}.json").exists()
    assert (harness.state / "reports" / f"{ident(2)}.json").exists()


def test_anonymous_reports_leave_room_for_a_member_report(harness):
    harness.step(scan=(0, json.dumps({**REPORT, "notes": ["n" * 5000]})))
    harness.submit(1, TEXT_JOB)
    harness.run()
    size = stored_sizes(harness)[f"{ident(1)}.json"]
    harness.config["limits"]["state_bytes"] = (4 * size + 1000) * launcher.REPORT_SHARE
    for number in (2, 3, 4, 5):
        harness.submit(number, TEXT_JOB)
    harness.run()
    harness.submit(6, TEXT_JOB, tier=0)
    harness.run()
    assert harness.report(5)["reason"] == "report storage full"
    assert harness.report(6)["status"] == "done"


def test_storage_failure_on_a_full_share_loses_no_held_report(harness, monkeypatch):
    held = hold(harness, (11, 12), "x" * 1000)
    harness.config["limits"]["state_bytes"] = (sum(held.values()) + 10) * launcher.REPORT_SHARE
    monkeypatch.setattr(json, "dump", partly_written)
    harness.submit(1, TEXT_JOB)
    assert harness.run() == 1
    assert {name: size for name, size in stored_sizes(harness).items() if name in held} == held
    assert stored_sizes(harness)[f"{ident(1)}.json"] == 0


def test_reports_of_one_tier_cannot_fill_the_share_of_another(harness):
    size = len(json.dumps(padded(0), sort_keys=True))
    harness.config["limits"]["state_bytes"] = size * 50 * launcher.REPORT_SHARE
    writer = launcher.Launcher(harness.config)
    for number in range(1, 13):
        writer.write_report(ident(number), padded(number), "registered")
    writer.write_report(ident(99), padded(99), "member")
    stored = [harness.report(number)["status"] for number in range(1, 13)]
    assert stored.count("done") <= 10
    assert harness.report(99)["status"] == "done"


def fill_anonymous(harness, inodes):
    harness.config["limits"]["state_inodes"] = inodes
    writer = launcher.Launcher(harness.config)
    for number in range(1, inodes + 1):
        writer.write_report(ident(number), padded(number), "anonymous")


def test_storage_full_fallbacks_stay_within_the_tier_inode_share(harness):
    fill_anonymous(harness, 40)
    assert len({path.stat().st_ino for path in (harness.state / "reports").glob("*.json")}) <= 10 + 1


def test_stored_reports_and_their_ledger_links_stay_within_the_tier_inode_share(harness):
    fill_anonymous(harness, 40)
    shared = launcher.reports.unstored_inode(harness.state)
    names = [path for path in (harness.state / "reports").glob("*.json") if path.stat().st_ino != shared]
    names += list((harness.state / "ledger" / "anonymous").iterdir())
    share = 40 // launcher.REPORT_SHARE * harness.config["limits"]["report_percent"]["anonymous"]
    assert names
    assert len(names) * 100 <= share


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
