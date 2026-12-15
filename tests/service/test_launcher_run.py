import base64
import errno
import json
import os
import subprocess
import sys
import time

import pytest

from tests.service import webapp
from tests.service.support import REPORT, Harness, ident, load_launcher

launcher = load_launcher()
BUNDLE_DIGEST = "sha256:" + "ab" * 32
SANDBOX_FLAGS = {
    "--read-only",
    "--user=65534:65534",
    "--cap-drop=ALL",
    "--security-opt=no-new-privileges",
    "--pids-limit=512",
    "--memory=4g",
    "--cpus=2",
    "--tmpfs=/tmp:size=268435456",
    "--runtime=runc",
}


def text_job(content="import os\n", **extra):  # nocheck: clean.default-value -- the one-line upload every job test starts from
    """
    Args:
        content: Python source of the job; an unused import by default, the smallest text that yields a finding.
        extra: Further job fields.
    """
    return {"kind": "text", "language": "python", "content": base64.b64encode(content.encode()).decode(), **extra}


def step_of(call):
    return next(arg for arg in call["argv"] if arg.startswith("--name=")).rsplit("-", 1)[-1]


@pytest.fixture
def harness(tmp_path):
    return Harness(tmp_path)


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


def test_fetch_argv(harness):
    harness.submit(1, {"kind": "url", "url": "https://example.org/a/b"})
    harness.run()
    fetch = harness.runs()[0]["argv"]
    assert step_of(harness.runs()[0]) == "fetch"
    assert {"--env=https_proxy=http://10.213.0.2:3128", "--network=quality-check-fetch"} <= set(fetch)
    assert set(launcher.FETCH_ENVIRONMENT) <= set(fetch)
    assert not any(proxy in arg.lower() for arg in fetch for proxy in ("no_proxy", "all_proxy", "http_proxy="))
    script = fetch[fetch.index("-c") + 1]
    for setting in ("http.followRedirects=false", "transfer.fsckObjects=true", "http.userAgent=$2"):
        assert setting in script
    assert '--depth 1 --no-checkout --single-branch -- "$1"' in script
    assert fetch[-2:] == ["https://example.org/a/b", harness.config["fetch"]["user_agent"]]
    report = harness.report(1)
    assert (report["status"], report["commit"], report["history"]) == ("done", "0123abc", "HEAD only: history not scanned")


def test_fetch_tries_dot_git(harness):
    harness.step(fetch=(128, ""))
    harness.submit(1, {"kind": "url", "url": "https://example.org/a/b"})
    harness.run()
    tried = [call["argv"][-2] for call in harness.runs()]
    assert tried == ["https://example.org/a/b", "https://example.org/a/b.git"]
    assert harness.report(1)["reason"] == "not reachable"


def test_fetch_too_large(harness):
    harness.step(fetch=(launcher.TOO_LARGE_EXIT, ""))
    harness.submit(1, {"kind": "url", "url": "https://example.org/a/b"})
    harness.run()
    assert [step_of(call) for call in harness.runs()] == ["fetch"]
    assert harness.report(1)["reason"] == "too large"


FAKE_GIT = """#!/bin/sh
for word in "$@"; do
  case "$word" in
    clone) [ -z "$STDERR" ] || { printf '%s\\n' "$STDERR" >&2; exit 128; };;
    rev-parse) echo "$SHA"; exit 0;;
  esac
done
"""
SHA = "0123456789abcdef0123456789abcdef01234567"


@pytest.mark.parametrize(
    ("stderr", "code", "stdout"),
    [
        ("", 0, SHA),
        ("fatal: write error: No space left on device", launcher.TOO_LARGE_EXIT, ""),
        ("fatal: repository not found", 1, ""),
        ("remote: fatal: No space left on device", 1, ""),
        ("fatal: remote error: No space left on device", 1, ""),
    ],
)
def test_fetch_script_exit(tmp_path, stderr, code, stdout):
    git = tmp_path / "git"
    git.write_text(FAKE_GIT, encoding="utf-8")
    git.chmod(0o755)
    script = launcher.FETCH_SCRIPT.replace("/tmp/fetch.log", str(tmp_path / "fetch.log"))  # nocheck: security.temp-path -- the fetch step's log path inside its container, swapped for tmp_path here
    environment = {"PATH": f"{tmp_path}:/usr/bin:/bin", "STDERR": stderr, "SHA": SHA}
    done = subprocess.run(["sh", "-c", script, "sh", "https://example.org/a/b", "agent"], env=environment, capture_output=True, text=True, check=False)
    assert (done.returncode, done.stdout.strip()) == (code, stdout)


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
        assert SANDBOX_FLAGS <= set(argv)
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
    target.write_text("canary-target", encoding="utf-8")
    spool = harness.state / "spool"
    (spool / f"2-{ident(1)}.json").symlink_to(target)
    os.mkfifo(spool / f"2-{ident(2)}.json")
    (spool / f"2-{ident(3)}.json").mkdir()
    harness.submit(4, "x" * (harness.config["limits"]["job_bytes"] + 1))
    harness.submit(5, text_job())
    harness.run()
    assert [harness.report(number)["status"] for number in range(1, 6)] == ["failed"] * 4 + ["done"]
    assert target.read_text(encoding="utf-8") == "canary-target"
    assert not any("canary" in (call["stdin"] or "") for call in harness.calls_made())
    assert list(spool.iterdir()) == [] and list((harness.state / "claimed").iterdir()) == []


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


def test_report_store_evicts_oldest_reports_over_its_share(harness):
    held = harness.state / "reports"
    for number, age in ((11, 300), (12, 200), (13, 100)):
        path = held / f"{ident(number)}.json"
        path.write_text("x" * 1000, encoding="utf-8")
        os.utime(path, (time.time() - age, time.time() - age))
    harness.config["limits"]["state_bytes"] = 5000
    harness.submit(1, text_job())
    harness.run()
    stored = {path.name: path.stat().st_size for path in held.glob("*.json")}
    assert f"{ident(11)}.json" not in stored
    assert f"{ident(13)}.json" in stored and f"{ident(1)}.json" in stored
    assert sum(stored.values()) <= 5000 // 2
    assert harness.report(1)["status"] == "done"


def test_jobs_beyond_the_run_budget_return_to_the_spool(harness):
    harness.config["limits"].update(concurrency=1, jobs_per_run=3, run_seconds=100)
    for number in (1, 2, 3):
        harness.submit(number, text_job())
    harness.run()
    assert harness.runs() == []
    assert sorted(path.name for path in (harness.state / "spool").iterdir()) == [f"2-{ident(n)}.json" for n in (1, 2, 3)]
    assert list((harness.state / "claimed").iterdir()) == []
    assert list((harness.state / "reports").iterdir()) == []
