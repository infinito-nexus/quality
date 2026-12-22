from tests.workflows.pins import commit_pinned, runs_unless_cancelled, version_commented


def test_a_pin_needs_owner_name_and_a_full_hex_sha_and_a_digit_in_every_version_component():
    assert commit_pinned("actions/checkout@" + "a1" * 20)
    assert not commit_pinned("actions/checkout@" + "z" * 40)
    assert not commit_pinned("actions/checkout@" + "a" * 39)
    assert not commit_pinned("checkout@" + "a1" * 20)
    assert not commit_pinned("/checkout@" + "a1" * 20)
    assert not commit_pinned("actions/checkout" + "a1" * 20)
    assert version_commented(" # v4.2.1")
    assert not version_commented(" # v1..2")
    assert not version_commented(" # v1.2.")
    assert not version_commented(" # 1.2")


def test_an_upload_condition_must_hold_the_cancellation_predicate():
    assert runs_unless_cancelled("${{ !cancelled() && steps.analyze.outcome == 'success' }}")
    assert not runs_unless_cancelled("${{ !success() && steps.analyze.outcome == 'success' }}")
    assert not runs_unless_cancelled("${{ always() }}")
