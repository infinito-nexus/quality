import pytest

from tests.service.launcher.storage_faults import Stopped, stop_after
from tests.service.support import TEXT_JOB, Harness, ident, load_launcher

launcher = load_launcher()
SUBMISSION = TEXT_JOB["content"].encode()
MEMBER = 0


def submitted(harness):
    harness.submit(1, TEXT_JOB, tier=MEMBER)


def stored_by_v1_7(harness):
    report = harness.state / "reports" / f"{ident(1)}.json"
    report.write_text('{"reason": null}', encoding="utf-8")
    ledger = harness.state / "ledger" / "member"
    ledger.mkdir(parents=True)
    (ledger / report.name).hardlink_to(report)


def stop(harness, monkeypatch, number):
    """
    Returns:
        True when the run was stopped after number changes, False when it made fewer.
    """
    with monkeypatch.context() as patches:
        stop_after(patches, launcher, number)
        try:
            harness.run()
        except Stopped:
            return True
    return False


@pytest.mark.parametrize("arrange", [submitted, stored_by_v1_7])
def test_a_run_stopped_before_any_change_ends_as_one_report_charged_to_its_own_tier(tmp_path, monkeypatch, arrange):
    number, stopped = 0, True
    while stopped:
        harness = Harness(tmp_path / str(number))
        arrange(harness)
        stopped = stop(harness, monkeypatch, number)
        harness.run()
        assert harness.report(1)["reason"] in (None, "interrupted"), number
        assert set(launcher.reports.held(harness.state, harness.config["limits"], None)) == {("member", ident(1))}, number
        assert [path.name for path in (harness.state / "reports").iterdir()] == [f"{ident(1)}.json"], number
        assert not any(SUBMISSION in path.read_bytes() for path in harness.state.rglob("*") if path.is_file()), number
        number += 1
    assert number > len(("adopt", "remove"))
