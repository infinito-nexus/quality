import base64
import contextlib
import json
import os
import threading
import time

from tests.service.support import REPORT, ident, load_launcher

launcher = load_launcher()
PAD = "x" * 1000


def padded(number):
    return {"status": "done", "pad": PAD, "number": number}


def stored_sizes(harness):
    return {path.name: path.stat().st_size for path in (harness.state / "reports").glob("*.json")}


def test_concurrent_writers_keep_the_report_store_within_its_share(harness, monkeypatch):
    size = len(json.dumps(padded(1), sort_keys=True))
    share = size * 3 // 2
    harness.config["limits"]["state_bytes"] = share * launcher.REPORT_SHARE
    writer = launcher.Launcher(harness.config)
    meeting = threading.Barrier(2, timeout=1)
    make_room = launcher.Launcher.make_room

    def crowded(self, needed):
        make_room(self, needed)
        with contextlib.suppress(threading.BrokenBarrierError):
            meeting.wait()

    monkeypatch.setattr(launcher.Launcher, "make_room", crowded)
    workers = [threading.Thread(target=writer.write_report, args=(ident(number), padded(number))) for number in (1, 2)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    assert len(stored_sizes(harness)) == 1
    assert sum(stored_sizes(harness).values()) <= share


def test_recovery_keeps_a_finished_report_the_failure_would_evict(harness):
    finished = padded(1)
    final = harness.state / "reports" / f"{ident(1)}.json"
    final.write_text(json.dumps(finished, sort_keys=True), encoding="utf-8")
    (harness.state / "reports" / f"{ident(1)}.running").write_text("", encoding="utf-8")
    harness.config["limits"]["state_bytes"] = (final.stat().st_size + 10) * launcher.REPORT_SHARE
    assert harness.run() == 0
    assert harness.report(1) == finished
    assert not (harness.state / "reports" / f"{ident(1)}.running").exists()


def test_report_over_the_store_share_is_stored_as_too_large(harness):
    held = harness.state / "reports"
    for number in (11, 12):
        (held / f"{ident(number)}.json").write_text("x" * 500, encoding="utf-8")
    harness.config["limits"]["state_bytes"] = 2000 * launcher.REPORT_SHARE
    harness.step(scan=(0, json.dumps({**REPORT, "notes": ["n" * 3000]})))
    harness.submit(1, {"kind": "text", "language": "python", "content": base64.b64encode(b"import os\n").decode()})
    harness.run()
    assert harness.report(1)["reason"] == "too large"
    assert set(stored_sizes(harness)) == {f"{ident(number)}.json" for number in (1, 11, 12)}


def test_small_reports_evict_the_oldest_once_they_hold_the_store_share_of_inodes(harness):
    held = harness.state / "reports"
    for number, age in ((11, 300), (12, 200), (13, 100)):
        path = held / f"{ident(number)}.json"
        path.write_text("{}", encoding="utf-8")
        os.utime(path, (time.time() - age, time.time() - age))
    harness.config["limits"]["state_inodes"] = 3 * launcher.REPORT_SHARE
    harness.submit(1, {"kind": "text", "language": "python", "content": base64.b64encode(b"import os\n").decode()})
    harness.run()
    assert harness.report(1)["status"] == "done"
    assert set(stored_sizes(harness)) == {f"{ident(number)}.json" for number in (1, 12, 13)}
