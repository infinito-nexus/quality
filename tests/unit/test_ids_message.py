from quality.ids.checks import DEFINE, id_message, repeated_rows


class Counted(list):
    """
    Args:
        steps: Filled with how many items iteration yielded.
    """

    steps = 0

    def __iter__(self):
        for item in super().__iter__():
            Counted.steps += 1
            yield item


def test_the_message_names_the_first_other_lines_and_counts_the_rest():
    rows = list(range(1, 11))
    assert id_message(7, 4, rows) == f"id 7 also on line 1, 2, 3 and 6 more; {DEFINE}"
    assert id_message(7, 1, rows) == f"id 7 also on line 2, 3, 4 and 6 more; {DEFINE}"


def test_a_line_alone_is_reported_as_repeating_on_this_line():
    assert id_message(7, 4, [4]) == f"id 7 repeats on this line; {DEFINE}"


def test_one_message_costs_a_handful_of_steps_not_one_per_row():
    rows = Counted(range(1, 5001))
    Counted.steps = 0
    id_message(7, 1, rows)
    assert Counted.steps <= 10


def test_each_line_keeps_the_message_of_its_lowest_id_and_counts_the_ids():
    found = repeated_rows({9: [1, 2], 3: [2, 3], 5: [8]})
    assert found == {
        1: [f"id 9 also on line 2; {DEFINE}", 1],
        2: [f"id 3 also on line 3; {DEFINE}", 2],
        3: [f"id 3 also on line 2; {DEFINE}", 1],
    }
