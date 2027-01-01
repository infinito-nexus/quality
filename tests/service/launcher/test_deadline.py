import json
import time

import pytest

from tests.service.support import TEXT_JOB, ident, load_launcher, step_of

launcher = load_launcher()


def names_in(harness, folder):
    return sorted(path.name for path in (harness.state / folder).iterdir())


def miss_the_deadline(late, names):
    late.start_by = time.monotonic() - 1
    for name in names:
        late.run_job(name)


def test_jobs_beyond_the_run_budget_return_to_the_spool(harness):
    for number in (1, 2, 3):
        harness.submit(number, TEXT_JOB)
    late = launcher.Launcher(harness.config)
    miss_the_deadline(late, late.claim())
    assert harness.calls_made() == []
    assert names_in(harness, "spool") == [f"2-{ident(number)}.json" for number in (1, 2, 3)]
    assert names_in(harness, "claimed") == [] and names_in(harness, "reports") == []


def test_a_job_whose_place_in_the_spool_is_taken_fails_and_stops_no_other_job(harness, capsys):
    for number in (1, 2):
        harness.submit(number, TEXT_JOB)
    late = launcher.Launcher(harness.config)
    claimed = late.claim()
    (harness.state / "spool" / f"2-{ident(1)}.json").mkdir()
    miss_the_deadline(late, claimed)
    assert f"job {ident(1)} not returned to the queue (Is a directory)" in capsys.readouterr().err
    assert harness.report(1)["status"] == "failed"
    assert names_in(harness, "claimed") == [f"2-{ident(1)}.json"]
    assert harness.run() == 0
    assert harness.report(2)["status"] == "done" and names_in(harness, "spool") == []


def test_returned_job_with_a_leftover_running_marker_resumes_under_its_link(harness):
    harness.submit(1, TEXT_JOB)
    (harness.state / "reports" / f"{ident(1)}.running").write_text("", encoding="utf-8")
    harness.run()
    assert harness.report(1)["status"] == "done"
    assert names_in(harness, "reports") == [f"{ident(1)}.json"]


@pytest.mark.parametrize("short", [0, 1])
def test_run_budget_without_a_start_window_is_refused(harness, short):
    reserve = launcher.start_reserve(harness.config["limits"]["timeouts"])
    harness.config["limits"]["run_seconds"] = reserve - short
    harness.submit(1, TEXT_JOB)
    with pytest.raises(SystemExit) as refused:
        harness.run()
    assert "limits.run_seconds" in str(refused.value.code)
    assert harness.calls_made() == []
    assert names_in(harness, "spool") == [f"2-{ident(1)}.json"] and names_in(harness, "reports") == []


def test_deferred_anonymous_job_over_the_queue_cap_fails_as_queue_full(harness):
    harness.config["limits"]["anonymous_queue"] = 1
    harness.submit(1, TEXT_JOB, tier=2)
    harness.submit(2, TEXT_JOB, tier=0)
    late = launcher.Launcher(harness.config)
    claimed = late.claim()
    harness.submit(3, TEXT_JOB, tier=2)
    miss_the_deadline(late, claimed)
    assert names_in(harness, "spool") == [f"0-{ident(2)}.json", f"2-{ident(3)}.json"]
    assert harness.report(1)["reason"] == "queue full"
    assert names_in(harness, "claimed") == [f"2-{ident(1)}.json"] and names_in(harness, "reports") == [f"{ident(1)}.json"]


@pytest.mark.parametrize(("step", "check"), [(600, 570), (31, 1), (5, 1)])
def test_a_scan_stops_itself_before_its_step_is_ended(harness, step, check):
    harness.config["limits"]["timeouts"]["scan"] = step
    harness.submit(1, TEXT_JOB)
    harness.run()
    [scan] = [call["argv"] for call in harness.runs() if step_of(call) == "scan"]
    assert scan[-1] == str(check)
    assert scan[scan.index("timeout") + 1] == str(step)


OPEN = [{"rule": "clean.comment", "file": "src/a.py"}, {"rule": "clean.clones", "file": None}, {"tool": "ruff", "files": 12}, {"tool": "git", "files": None}]


def test_a_scan_at_its_limit_names_what_was_open_and_frees_the_slot(harness):
    harness.step(scan=(2, json.dumps({"stopped": {"seconds": 570, "open": OPEN}})))
    harness.submit(1, TEXT_JOB)
    harness.run()
    assert harness.report(1)["status"] == "failed"
    assert harness.report(1)["reason"] == (
        "timeout after 570 seconds, still open: rule clean.comment at src/a.py, rule clean.clones, tool ruff with 12 file(s), tool git"
    )
    assert names_in(harness, "spool") == [] and names_in(harness, "reports") == [f"{ident(1)}.json"]


def test_a_scan_stopped_between_two_steps_says_that_nothing_was_open(harness):
    harness.step(scan=(2, json.dumps({"stopped": {"seconds": 570, "open": []}})))
    harness.submit(1, TEXT_JOB)
    harness.run()
    assert harness.report(1)["reason"].endswith("still open: no rule and no tool")


def test_a_long_list_of_open_steps_is_cut(harness):
    harness.step(scan=(2, json.dumps({"stopped": {"seconds": 570, "open": OPEN * 1000}})))
    harness.submit(1, TEXT_JOB)
    harness.run()
    assert len(harness.report(1)["reason"]) == harness.config["limits"]["report_text_chars"]


@pytest.mark.parametrize(
    "printed",
    [
        "",
        "[" * 100_000,
        json.dumps({"stopped": {"seconds": "570", "open": []}}),
        json.dumps({"stopped": {"seconds": 570, "open": [{"rule": "r"}]}}),
        json.dumps({"stopped": {"seconds": 570, "open": [{"rule": ["r"], "file": None}]}}),
        json.dumps({"stopped": {"seconds": 570, "open": []}, "findings": []}),
    ],
)
def test_any_other_answer_of_a_failed_scan_stays_not_checked(harness, printed):
    harness.step(scan=(2, printed))
    harness.submit(1, TEXT_JOB)
    harness.run()
    assert harness.report(1)["reason"] == "not checked"


def without_database(harness, monkeypatch, states):
    harness.config["database"].update(update_hours=24, max_age_hours=168)
    (harness.root / "db").mkdir()
    harness.behaviour.update(states=states, logs="Downloading\n\x1b[31mFATAL no route\x07 to host\n")
    monkeypatch.setattr(launcher.job_storage, "POLL_SECONDS", 0)


def test_a_first_download_runs_in_a_container_of_its_own_with_a_time_of_its_own(harness, monkeypatch):
    without_database(harness, monkeypatch, [None, "running 0", "exited 0"])
    assert harness.run() == 0
    [started] = [call["argv"] for call in harness.runs()]
    assert {"--detach", "--name=quality-check-first-database", "--read-only", "--cap-drop=ALL"} <= set(started)
    assert not any(flag.startswith("--label=") or flag == "--rm" for flag in started)
    assert started[started.index("timeout") + 1] == str(harness.config["limits"]["timeouts"]["first_database"])
    assert (harness.root / "db" / ".updated").is_file()
    assert ["rm", "-f", "quality-check-first-database"] in [call["argv"] for call in harness.calls_made()]


def test_a_first_download_that_is_slow_fails_no_run_and_holds_up_no_job(harness, monkeypatch, capsys):
    without_database(harness, monkeypatch, [None, "running 0"])
    harness.config["limits"]["timeouts"]["database"] = 1
    harness.submit(1, TEXT_JOB)
    waiting = launcher.Launcher.waiting

    def another(self):
        if harness.report(1) is not None and harness.report(2) is None:
            harness.submit(2, TEXT_JOB)
        return waiting(self)

    monkeypatch.setattr(launcher.Launcher, "waiting", another)
    assert harness.run() == 0
    assert [harness.report(number)["reason"] for number in (1, 2)] == ["no database yet"] * 2
    assert "no database yet, its first download goes on" in capsys.readouterr().err
    assert harness.run() == 0
    assert len(harness.runs()) == 1


@pytest.mark.parametrize(("code", "exit_code"), [(124, 0), (1, 1)], ids=["out-of-time", "failed"])
def test_a_first_download_that_ended_says_why_and_starts_anew(harness, monkeypatch, capsys, code, exit_code):
    without_database(harness, monkeypatch, [f"exited {code}", None, "running 0"])
    harness.config["limits"]["timeouts"]["database"] = 0
    assert harness.run() == exit_code
    shown = capsys.readouterr().err
    assert f"the database download ended with exit {code}, " in shown
    assert "It said: Downloading | [31mFATAL no route to host\n" in shown
    assert ("limits.timeouts.first_database" in shown) == (code == 124)
    assert harness.runs() == []
    assert harness.run() == 0
    assert len(harness.runs()) == 1


def test_a_first_download_that_never_starts_ends_the_run_with_its_reason(harness, monkeypatch, capsys):
    without_database(harness, monkeypatch, [None])
    harness.step(database=(125, ""))
    assert harness.run() == 1
    assert "the database download ended with exit 125" in capsys.readouterr().err


def test_what_a_download_said_is_cut_to_its_last_lines_and_a_fixed_length():
    said = launcher.job_storage.said
    assert said("\n".join(map(str, range(30)))) == " | ".join(map(str, range(20, 30)))
    assert len(said("x" * 10_000)) == launcher.job_storage.SAID_CHARS
