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
