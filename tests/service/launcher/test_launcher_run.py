import base64
import errno
import json
import os
import stat
import sys
import time

import pytest

from tests.service import webapp
from tests.service.support import REPORT, ident, load_launcher, step_of

launcher = load_launcher()
BUNDLE_DIGEST = "sha256:" + "ab" * 32


def sandbox_flags(config: dict) -> set:
    """
    Args:
        config: The launcher configuration the harness runs with.

    Returns:
        The isolation flags every step container must carry, its limits read from `limits.step` and `runtime`.
    """
    step = config["limits"]["step"]
    return {
        "--read-only",
        "--user=65534:65534",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        f"--pids-limit={step['pids']}",
        f"--memory={step['memory']}",
        f"--cpus={step['cpus']}",
        f"--tmpfs=/tmp:size={step['tmp_bytes']}",
        f"--runtime={config['runtime']}",
    }


def text_job(content="import os\n", **extra):  # nocheck: clean.default-value -- the one-line upload every job test starts from
    """
    Args:
        content: Python source of the job; an unused import by default, the smallest text that yields a finding.
        extra: Further job fields.
    """
    return {"kind": "text", "language": "python", "content": base64.b64encode(content.encode()).decode(), **extra}


def test_no_runtime_no_job(harness):
    harness.config["runtime"] = "runsc"
    harness.submit(1, text_job())
    with pytest.raises(SystemExit) as stopped:
        harness.run()
    assert stopped.value.code == 2
    assert harness.runs() == []
    assert harness.report(1) is None


@pytest.mark.parametrize("printed", ["null\n", "{}\n", "", "[]\n", "{oops\n", '"runc"\n'])
def test_no_runtime_map_no_job(harness, printed):
    harness.behaviour["info"] = printed
    harness.submit(1, text_job())
    with pytest.raises(SystemExit) as stopped:
        harness.run()
    assert stopped.value.code == 2
    assert harness.runs() == []


def test_member_first(harness):
    harness.config["limits"].update(concurrency=1, jobs_per_run=1)
    harness.submit(1, text_job(), tier=2, age=600)
    harness.submit(2, text_job(), tier=1, age=300)
    harness.submit(3, text_job(), tier=0)
    harness.run()
    assert harness.report(3)["status"] == "done"
    assert harness.report(1) is None and harness.report(2) is None


def test_launcher_revalidates(harness):
    harness.submit(1, {"kind": "url", "url": "http://example.org/a/b"})
    harness.run()
    assert harness.report(1)["reason"] == "invalid url"
    assert harness.runs() == []


def test_overdue_step_reports_timeout(harness, monkeypatch):
    monkeypatch.setattr(launcher, "STOP_GRACE_SECONDS", 0)
    removed = []
    monkeypatch.setattr(launcher.Launcher, "remove", lambda _launcher, container: removed.append(container))
    sleeper = [sys.executable, "-c", "import time; time.sleep(1)"]
    assert launcher.Launcher(harness.config).bounded(sleeper, "quality-check-x-scan", None, 0.2) == (launcher.TIMEOUT_EXIT, b"")
    assert removed == ["quality-check-x-scan"]


def test_step_flags(harness):
    harness.submit(1, text_job())
    harness.run()
    prepare, scan = harness.runs()
    for call in (prepare, scan):
        argv = call["argv"]
        assert sandbox_flags(harness.config) <= set(argv)
        assert "--network=none" in argv
        assert {arg for arg in argv if arg.startswith("--env")} == {"--env=HOME=/tmp", "--env=XDG_CACHE_HOME=/tmp"}
        assert argv[argv.index("--workdir=/src") + 1] == "quality-check/scan:local"
    assert any(arg.endswith("target=/src,readonly") for arg in scan["argv"])
    assert not any(arg.endswith(",readonly") for arg in prepare["argv"])


def test_text_language(harness):
    harness.submit(1, text_job("import os\n"))
    harness.run()
    prepare = harness.runs()[0]
    assert prepare["argv"][-1] == "snippet.py"
    assert prepare["stdin"] == "import os\n"


def test_image_not_from_job(harness):
    harness.submit(1, text_job(image="evil/image", container=["evil"]))
    harness.run()
    assert harness.report(1)["status"] == "done"
    assert not any("evil" in arg for call in harness.calls_made() for arg in call["argv"])


def test_spool_hostile_file(harness, tmp_path):
    target = tmp_path / "target"
    planted = json.dumps(text_job("canary-target"))
    target.write_text(planted, encoding="utf-8")
    spool = harness.state / "spool"
    (spool / f"2-{ident(1)}.json").symlink_to(target)
    os.mkfifo(spool / f"2-{ident(2)}.json")
    (spool / f"2-{ident(3)}.json").mkdir()
    harness.submit(4, "x" * (harness.config["limits"]["job_bytes"] + 1))
    harness.submit(5, text_job())
    harness.run()
    reports = {number: harness.report(number) for number in range(1, 6)}
    assert reports.pop(3) is None
    assert [report["status"] for report in reports.values()] == ["failed"] * 3 + ["done"]
    assert target.read_text(encoding="utf-8") == planted
    assert not any("canary" in (call["stdin"] or "") for call in harness.calls_made())
    assert list(spool.iterdir()) == []
    kept = [path.lstat() for path in (harness.state / "claimed").iterdir()]
    assert [(stat.S_ISREG(info.st_mode), info.st_size, info.st_nlink) for info in kept] == [(True, 0, 1)] * 4


@pytest.mark.parametrize("name", [f"2-{'A' * 32}.json", f"-2-{'a' * 32}.json", f"2-..{'a' * 30}.json", f"3-{'a' * 32}.json"])
def test_job_id_hostile(harness, name):
    (harness.state / "spool" / name).write_text(json.dumps(text_job()), encoding="utf-8")
    harness.run()
    assert harness.runs() == []
    assert list((harness.state / "reports").iterdir()) == []
    assert list((harness.state / "spool").iterdir()) == []


def test_report_no_overwrite(harness):
    existing = harness.state / "reports" / f"{ident(1)}.json"
    existing.write_text('{"status": "done", "sentinel": true}', encoding="utf-8")
    harness.submit(1, text_job())
    harness.run()
    assert harness.report(1) == {"status": "done", "sentinel": True}
    assert harness.runs() == []


def test_a_job_file_named_like_a_kept_entry_stops_no_other_job(harness):
    harness.submit(1, text_job())
    harness.run()
    harness.submit(1, text_job())
    harness.submit(2, text_job())
    assert launcher.Launcher(harness.config).waiting() == [f"2-{ident(2)}.json"]
    assert harness.run() == 0
    assert harness.report(1)["status"] == "done" and harness.report(2)["status"] == "done"
    assert list((harness.state / "spool").iterdir()) == []


def test_reports_expire_while_no_job_may_run(harness):
    harness.config.update(runtime="runsc")
    old = harness.state / "reports" / f"{ident(1)}.json"
    old.write_text("{}", encoding="utf-8")
    os.utime(old, (0, 0))
    with pytest.raises(SystemExit):
        harness.run()
    assert not old.exists()


def test_poison_job_isolated(harness):
    harness.config["limits"]["concurrency"] = 1
    harness.submit(1, "[" * 100000 + "]" * 100000, age=60)
    harness.submit(2, text_job())
    harness.run()
    assert harness.report(1)["reason"] == "invalid job"
    assert harness.report(2)["status"] == "done"


@pytest.mark.parametrize(
    ("code", "status", "reason"),
    [(0, "done", None), (1, "done", None), (2, "failed", "not checked"), (124, "failed", "timeout"), (137, "failed", "not checked")],
)
def test_exit_mapping(harness, code, status, reason):
    harness.step(scan=(code, json.dumps(REPORT)))
    harness.submit(1, text_job())
    harness.run()
    report = harness.report(1)
    assert (report["status"], report["reason"]) == (status, reason)
    assert ("result" in report) == (status == "done")


@pytest.mark.parametrize("stdout", ["not json", json.dumps({**REPORT, "extra": 1}), json.dumps(REPORT) + " " * 2000])
def test_report_schema(harness, stdout):
    harness.config["limits"]["report_bytes"] = 1000
    harness.step(scan=(0, stdout))
    harness.submit(1, text_job())
    harness.run()
    assert harness.report(1)["reason"] == "invalid report"


def test_oversized_report_removes_step(harness):
    harness.config["limits"]["report_bytes"] = 100
    harness.submit(1, text_job())
    harness.run()
    assert ["rm", "-f", f"quality-check-{ident(1)}-scan"] in [call["argv"] for call in harness.calls_made()]


def test_claimed_jobs_show_as_running(harness):
    for number in (1, 2, 3):
        harness.submit(number, text_job())
    assert len(launcher.Launcher(harness.config).claim()) == 3
    assert list((harness.state / "spool").iterdir()) == []
    assert sorted(path.name for path in (harness.state / "reports").iterdir()) == [f"{ident(n)}.running" for n in (1, 2, 3)]


def test_a_submission_is_gone_from_the_claimed_file_before_its_first_step(harness, monkeypatch):
    sizes, storage = [], launcher.JobStorage

    def watched(*details):
        sizes.extend(path.stat().st_size for path in (harness.state / "claimed").iterdir())
        return storage(*details)

    monkeypatch.setattr(launcher, "JobStorage", watched)
    harness.submit(1, text_job())
    harness.run()
    assert sizes == [0] and harness.report(1)["status"] == "done"


def test_launcher_recovers(harness):
    harness.behaviour["containers"] = ["left-behind"]
    (harness.state / "claimed" / f"2-{ident(1)}.json").write_text(json.dumps(text_job()), encoding="utf-8")
    (harness.state / "reports" / f"{ident(2)}.running").write_text("", encoding="utf-8")
    harness.run()
    assert harness.report(1)["reason"] == "interrupted" and harness.report(2)["reason"] == "interrupted"
    assert ["rm", "-f", "left-behind"] in [call["argv"] for call in harness.calls_made()]
    assert not (harness.state / "reports" / f"{ident(2)}.running").exists()


class Exited(Exception):
    pass


def exited(code):
    raise Exited(code)


def vanished():
    raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT))


def test_stop_exits_143_when_a_worker_removed_the_mount_first(harness, monkeypatch):
    stopping = launcher.Launcher(harness.config)
    monkeypatch.setattr(os, "_exit", exited)
    monkeypatch.setattr(stopping, "reap", vanished)
    with pytest.raises(Exited) as stopped:
        stopping.stop()
    assert stopped.value.args == (143,)


def test_job_cut_by_stop_is_left_to_recovery(harness):
    harness.step(scan=(137, ""))
    harness.submit(1, text_job())
    (harness.root / "behaviour.json").write_text(json.dumps(harness.behaviour), encoding="utf-8")
    stopping = launcher.Launcher(harness.config)
    (name,) = stopping.claim()
    stopping.stopping = True
    stopping.run_job(name)
    assert harness.report(1) is None
    harness.run()
    assert harness.report(1)["reason"] == "interrupted"


def test_retention(harness):
    harness.config["limits"]["retention_hours"] = 1
    old, young = (harness.state / "reports" / f"{ident(number)}.json" for number in (1, 2))
    for path, age in ((old, 7200), (young, 600)):
        path.write_text("{}", encoding="utf-8")
        os.utime(path, (time.time() - age, time.time() - age))
    harness.run()
    assert not old.exists() and young.exists()


def bundle(harness):
    directory = harness.root / "db" / "bundle"
    directory.mkdir(parents=True)
    manifest = {"format": 1, "date": "2026-11-01T00:00:00Z", "digest": BUNDLE_DIGEST}
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def database(harness, age_hours):
    harness.config["database"].update(update_hours=24, max_age_hours=168)
    bundle(harness)
    stamp = harness.root / "db" / ".updated"
    stamp.write_text("", encoding="utf-8")
    os.utime(stamp, (time.time() - age_hours * 3600, time.time() - age_hours * 3600))


def report_page(tmp_path, number):
    app, _state = webapp.build(tmp_path)
    response = app.test_client(use_cookies=False).get(f"/r/{ident(number)}", headers=webapp.headers())
    return response.get_data(as_text=True)


def test_db_too_old_job_fails(harness):
    database(harness, 200)
    harness.step(database=(1, ""))
    harness.submit(1, text_job())
    assert harness.run() == 1
    assert harness.report(1)["reason"] == "database too old"


def test_db_update_failure_alerts(harness):
    database(harness, 30)
    harness.step(database=(1, ""))
    harness.submit(1, text_job())
    assert harness.run() == 1
    assert harness.report(1)["status"] == "done"
    assert [step_of(call) for call in harness.runs()] == ["prepare", "scan", "database"]
    scan = harness.runs()[1]["argv"]
    assert f"--mount=type=bind,source={harness.root / 'db'},target=/db,readonly" in scan
    assert scan[-7:] == [*launcher.SCAN_COMMAND, "/src/repo", "/db/bundle", "2"]
    update = harness.runs()[2]["argv"]
    assert f"--mount=type=bind,source={harness.root / 'db'},target=/db" in update
    assert update[-4:] == ["db", "update", "--db", "/db/bundle"]


def test_scan_mounts_database_with_updates_off(harness):
    harness.submit(1, text_job())
    harness.run()
    assert [step_of(call) for call in harness.runs()] == ["prepare", "scan"]
    scan = harness.runs()[1]["argv"]
    assert f"--mount=type=bind,source={harness.root / 'db'},target=/db,readonly" in scan
    assert scan[-7:] == [*launcher.SCAN_COMMAND, "/src/repo", "/db/bundle", "2"]
    assert harness.report(1)["database"] is None


@pytest.mark.parametrize(("cpus", "threads"), [("0.5", "1"), ("1", "1"), ("2.5", "2"), ("4", "4")])
def test_scan_threads_follow_step_cpus(harness, cpus, threads):
    harness.config["limits"]["step"]["cpus"] = cpus
    harness.submit(1, text_job())
    harness.run()
    scan = harness.runs()[1]["argv"]
    assert f"--cpus={cpus}" in scan and scan[-1] == threads


def test_report_names_bundle_with_updates_off(harness):
    bundle(harness)
    harness.submit(1, text_job())
    harness.run()
    assert harness.report(1)["database"] == {"updated": "2026-11-01T00:00:00Z", "digest": BUNDLE_DIGEST}


def symlinked(path, target):
    path.symlink_to(target)


def hard_linked(path, target):
    os.link(target, path)


@pytest.mark.parametrize("plant", [symlinked, hard_linked])
def test_db_update_never_writes_through_a_planted_stamp(harness, tmp_path, plant):
    database(harness, 30)
    stamp = harness.root / "db" / ".updated"
    stamp.unlink()
    target = tmp_path / "host-file"
    target.write_text("canary-host-file", encoding="utf-8")
    os.utime(target, (0, 0))
    plant(stamp, target)
    assert harness.run() == 1
    assert target.read_text(encoding="utf-8") == "canary-host-file"
    assert target.stat().st_mtime == 0


def test_report_never_reads_a_manifest_through_a_link(harness, tmp_path):
    bundle(harness)
    manifest = harness.root / "db" / "bundle" / "manifest.json"
    outside = tmp_path / "outside.json"
    outside.write_text(json.dumps({"date": "canary-outside", "digest": BUNDLE_DIGEST}), encoding="utf-8")
    manifest.unlink()
    manifest.symlink_to(outside)
    harness.submit(1, text_job())
    harness.run()
    assert harness.report(1)["reason"] == "not checked"


def test_steps_keep_no_container_log(harness):
    database(harness, 30)
    harness.submit(1, {"kind": "url", "url": "https://example.org/a/b"})
    harness.submit(2, text_job())
    harness.run()
    runs = harness.runs()
    assert {step_of(call) for call in runs} == {"fetch", "prepare", "scan", "database"}
    assert all("--log-driver=none" in call["argv"] for call in runs)


def test_report_header(harness, tmp_path):
    database(harness, 1)
    harness.config["images"]["scan_version"] = "9.8.7"
    exclusion = {"rule": "clean.folder-items", "paths": ["docs"], "reason": "canary-exclusion"}
    harness.step(scan=(0, json.dumps({**REPORT, "ignored": [exclusion]})))
    harness.submit(1, {"kind": "url", "url": "https://example.org/a/b"})
    harness.run()
    assert harness.report(1)["database"] == {"updated": "2026-11-01T00:00:00Z", "digest": BUNDLE_DIGEST}
    page = report_page(tmp_path, 1)
    database_line = f"updated 2026-11-01T00:00:00Z, digest <code>{BUNDLE_DIGEST}</code>"
    for shown in ("0123abc", "9.8.7", database_line, "HEAD only: history not scanned"):
        assert shown in page
    assert "<code>clean.folder-items</code> off for docs: canary-exclusion" in page


def test_submission_deleted(harness):
    harness.submit(1, text_job("canary-submission = 1\n"))
    harness.run()
    files = [path for path in harness.state.rglob("*") if path.is_file()]
    assert files and not any("canary-submission" in path.read_text(encoding="utf-8") for path in files)
    assert not any(b"Y2FuYXJ5" in path.read_bytes() for path in files)


def full_mount(*_arguments):
    raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))


def partly_written(_document, handle, **_options):
    handle.write('{"partial": ')
    full_mount()


@pytest.mark.parametrize("inodes", ["left", "exhausted"])
def test_report_state_full(harness, tmp_path, monkeypatch, capsys, inodes):
    monkeypatch.setattr(json, "dump", partly_written)
    if inodes == "exhausted":
        monkeypatch.setattr(os, "link", full_mount)
    harness.submit(1, {"kind": "url", "url": "https://example.org/a/b"})
    code = harness.run()
    assert [path.name for path in (harness.state / "reports").iterdir()] == [f"{ident(1)}.json"]
    assert "Not checked: not checked." in report_page(tmp_path, 1)
    assert code == 1
    logged = capsys.readouterr().err
    assert f"job {ident(1)} " in logged and "No space left on device" in logged and "example.org" not in logged


def test_report_state_full_keeps_report(harness, monkeypatch):
    monkeypatch.setattr(json, "dump", partly_written)
    (harness.state / "reports" / f"{ident(1)}.json").write_text('{"status": "done", "sentinel": true}', encoding="utf-8")
    (harness.state / "reports" / f"{ident(1)}.running").write_text("", encoding="utf-8")
    assert harness.run() == 0
    assert harness.report(1) == {"status": "done", "sentinel": True}
    assert list((harness.state / "reports").iterdir()) == [harness.state / "reports" / f"{ident(1)}.json"]


def test_no_personal_data(harness, tmp_path):
    app, _state = webapp.build(tmp_path)
    client = app.test_client(use_cookies=False)
    submitters = [("198.51.100.77", "canary-user"), ("2001:db8::77", "canary-mail@example.org")]
    for address, user in submitters:
        cookie = webapp.session_cookie(webapp.login(app, name=user))
        job = webapp.text_job(email="canary-form@example.org")
        assert client.post("/account/submit", data=job, headers=webapp.headers(address, **cookie)).status_code == 303
    harness.run()
    reports = sorted((harness.state / "reports").iterdir())
    assert len(reports) == 2
    for path in reports:
        text = path.read_text(encoding="utf-8")
        assert json.loads(text)["status"] == "done"
        assert not any(personal in text for personal in ("198.51.100", "2001:db8", "canary", "example.org"))
