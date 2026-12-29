from quality.bots.automerge.jobs.workflows import NO_PIN
from tests.unit.bots.automerge.support import (
    APPROVED,
    HEAD,
    LABELED,
    job_of,
    judged,
    workflow,
)


def reasons(*lines: str) -> tuple:
    step = {"env": {"SHA": HEAD}, "run": "\n".join(lines)}
    ((_gate, pin),) = judged(workflow(LABELED, job_of(APPROVED, step)), {})
    return pin


def test_pin_a_loop_or_a_list_hands_on_is_still_a_pin():
    assert reasons("declare -l one", 'for one in "$SHA"; do gh pr merge --match-head-commit "$one" 5; done') == ()
    assert reasons('all=(--squash --match-head-commit "$SHA")', 'unset "all[0]"', 'gh pr merge "${all[@]}" 5') == ()


def test_words_the_test_of_a_loop_shifts_away_are_no_pin():
    merge = 'gh pr merge --match-head-commit "$1" 5'
    assert reasons('set -- "$SHA"', merge) == ()
    assert reasons('set -- a "$SHA"', 'while shift; do seen="$seen."; done', merge) == (NO_PIN,)
