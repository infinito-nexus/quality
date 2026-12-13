import pytest

from quality.embedded.shell import Scanner


def heredocs(text: str) -> list:
    return [(body.name, body.text) for body in Scanner(text).scan()]


def test_heredocs_with_one_delimiter_each_end_at_their_own_next_delimiter():
    text = "bash <<A\nx\nA\nbash <<A\ny\nz\nA\n"
    assert heredocs(text) == [("bash", "x"), ("bash", "y\nz")]


def test_two_heredocs_of_one_line_read_their_bodies_in_order():
    assert heredocs("bash <<A; sh <<B\na\nA\nb\nB\n") == [("bash", "a"), ("sh", "b")]


def test_a_delimiter_above_the_heredoc_does_not_close_it():
    assert heredocs("A\nbash <<A\nx\n") == []


def test_an_indented_delimiter_closes_a_dash_heredoc():
    assert heredocs("bash <<-A\n\tx\n\tA\n") == [("bash", "\tx")]


@pytest.mark.parametrize("line", ["cat <<A\n", "bash <<A\nA x\n"])
def test_a_long_run_of_unclosed_heredocs_yields_no_body(line):
    assert heredocs(line * 100_000) == []
