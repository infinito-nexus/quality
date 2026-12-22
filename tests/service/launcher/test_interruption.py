from tests.service.launcher.stopping import StopBefore, Stopped
from tests.service.support import TEXT_JOB, Harness, ident, load_launcher

launcher = load_launcher()
SUBMISSION = TEXT_JOB["content"].encode()
MEMBER, ANONYMOUS = 0, 2


def charged(harness):
    return {tier: len(launcher.reports.held(harness.state, tier)) for tier in launcher.TIERS}


def stop(harness, monkeypatch, number):
    """
    Returns:
        True when the run was stopped before change number, False when it made fewer changes.
    """
    with monkeypatch.context() as patches:
        StopBefore(patches, launcher, number)
        try:
            harness.run()
        except Stopped:
            return True
    return False


def test_a_job_stopped_before_any_change_ends_as_one_report_charged_to_its_own_tier(tmp_path, monkeypatch):
    number, stopped = 0, True
    while stopped:
        harness = Harness(tmp_path / str(number))
        harness.submit(1, TEXT_JOB, tier=MEMBER)
        stopped = stop(harness, monkeypatch, number)
        harness.run()
        assert harness.report(1)["reason"] in (None, "interrupted"), number
        assert charged(harness) == {"member": 1, "registered": 0, "anonymous": 0}, number
        assert [path.name for path in (harness.state / "reports").iterdir()] == [f"{ident(1)}.json"], number
        assert not any(SUBMISSION in path.read_bytes() for path in harness.state.rglob("*") if path.is_file()), number
        number += 1
    assert number > len(("claim", "publish", "clean up"))
