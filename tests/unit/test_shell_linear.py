import itertools
import re
import sys
import time
from re import _constants as sre
from re import _parser

import pytest

from quality import linearre
from quality.embedded import shell
from quality.embedded.logic import logic_lines, shell_logic
from quality.embedded.shell import Scanner, argv_findings, embedded_bodies
from quality.embedded.workflow import shell_runs
from quality.shellview import continued

GROWTH_LIMIT = 6
LEVEL_GROWTH_LIMIT = 1.5
TIMED_GROWTH_LIMIT = 8
CPU_FLOOR = 0.005
LONG_WORD = "/" + "x" * 10000 + "/sh"


def lines_run(call) -> int:
    """
    Args:
        call: Function to run.

    Returns:
        How many lines of the quality package it ran, counted by a tracer, so
        the figure does not depend on the speed of the host.
    """
    count = 0

    def local(frame, event, _arg):
        nonlocal count
        count += event == "line"
        return local

    def trace(frame, _event, _arg):
        return local if "/quality/" in frame.f_code.co_filename else None

    sys.settrace(trace)
    try:
        call()
    finally:
        sys.settrace(None)
    return count


def cpu_seconds(call) -> float:
    """
    Args:
        call: Function to run.

    Returns:
        The least CPU time of three runs.
    """
    least = None
    for _ in range(3):
        start = time.process_time()
        call()
        spent = time.process_time() - start
        least = spent if least is None or spent < least else least
    return least


def test_a_long_run_of_semicolons_or_blanks_before_the_last_character_is_trimmed_in_linear_time():
    for run in (b";", b" "):
        small = cpu_seconds(lambda: continued(b"bash -c \"" + run * 5000 + b"x"))
        large = cpu_seconds(lambda: continued(b"bash -c \"" + run * 20000 + b"x"))
        assert large < max(small, CPU_FLOOR) * TIMED_GROWTH_LIMIT


@pytest.mark.parametrize(
    ("view", "code"),
    [
        (b"a ; ;  ", b"a"),
        (b"a ;# note", b"a"),
        (b"a (#note", b"a ("),
        (b"a#b ;", b"a#b"),
        (b"", b""),
    ],
)
def test_continued_drops_the_trailing_comment_and_separators(view, code):
    assert continued(view) == continued(code)
    assert continued(view).startswith(code)


def test_many_quotes_on_one_line_are_scanned_in_linear_time():
    small = lines_run(lambda: Scanner(" ".join(['""'] * 500)).scan())
    assert lines_run(lambda: Scanner(" ".join(['""'] * 2000)).scan()) < small * GROWTH_LIMIT


@pytest.mark.parametrize("command", ["x", "bash"])
def test_many_quoted_option_values_on_one_line_are_scanned_in_linear_time(command):
    small = lines_run(lambda: Scanner(command + ' -o ""' * 250).scan())
    assert lines_run(lambda: Scanner(command + ' -o ""' * 1000).scan()) < small * GROWTH_LIMIT


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('bash -o "" -o "" -c "a | b"', [("bash", "a | b")]),
        ('x -o "" bash -o "" -c "a | b"', [("bash", "a | b")]),
        ('bash -o "" -o "" "a | b"', []),
        ('echo bash -c "a | b"', []),
        ('python -c "" sh -c "a | b"', [("python", ""), ("sh", "a | b")]),
        ("bash -o x <<<'a | b'", [("bash", "a | b")]),
    ],
)
def test_a_quote_after_option_values_goes_to_the_interpreter_holding_the_code_flag(text, expected):
    assert [(body.name, body.text) for body in Scanner(text).scan()] == expected


def test_many_unclosed_braced_parameters_on_one_line_are_scanned_in_linear_time():
    small = cpu_seconds(lambda: Scanner("${" * 5000).scan())
    assert cpu_seconds(lambda: Scanner("${" * 20000).scan()) < max(small, CPU_FLOOR) * TIMED_GROWTH_LIMIT


def test_a_braced_parameter_closed_on_a_later_line_is_not_one_and_a_closed_one_is():
    open_text = 'x=${a\nsh -c "echo $b"\n}\n'
    closed_text = 'x=${a} sh -c "echo $b"\n'
    assert [body.text for body in Scanner(open_text).scan()] == ["echo $b"]
    assert [body.text for body in Scanner(closed_text).scan()] == ["echo $b"]


def test_an_argument_list_of_many_options_is_scanned_in_linear_time():
    small = lines_run(lambda: argv_findings(["x"] + ["-a"] * 500, 1))
    assert lines_run(lambda: argv_findings(["x"] + ["-a"] * 2000, 1)) < small * GROWTH_LIMIT


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (["sh", "-x", "-c", "a | b"], "sh"),
        (["env", "-S", "bash", "-c", "a | b"], "bash"),
        (["python", "-W", "ignore", "-c", "print(1)"], "python"),
        (["sh", "-x", "a | b"], None),
        (["echo", "sh", "-c", "a | b"], None),
        (["sh", "-c", None], None),
    ],
)
def test_an_argument_list_hands_its_word_after_the_code_flag_to_the_interpreter(argv, expected):
    found = argv_findings(argv, 7)
    assert [name for _, name, _ in found][:1] == ([] if expected is None else [expected])


def counted(function, sizes: list):
    """
    Args:
        function: Function of one word.
        sizes: Gets the length of every word it is called with.

    Returns:
        The function, counting.
    """

    def call(word):
        sizes.append(len(word))
        return function(word)

    return call


@pytest.mark.parametrize(
    "read",
    [
        lambda count: Scanner(LONG_WORD + " <<a" * count).scan(),
        lambda count: Scanner(LONG_WORD + "/cat" + ' ""' * count).scan(),
        lambda count: argv_findings([LONG_WORD] + ["-x"] * count + ["-c", "a"], 1),
    ],
    ids=["heredocs", "quotes", "argv"],
)
def test_a_long_command_word_is_parsed_once_whatever_follows_it(monkeypatch, read):
    sizes = []
    monkeypatch.setattr(shell, "interpreter_name", counted(shell.interpreter_name, sizes))
    monkeypatch.setattr(shell, "PurePosixPath", counted(shell.PurePosixPath, sizes))
    read(10)
    small = sum(sizes)
    sizes.clear()
    read(1000)
    assert sum(sizes) < small * LEVEL_GROWTH_LIMIT


def nested_heredocs(depth: int, body: int) -> str:
    opening = "".join(f"cat <<A{level}\n" for level in range(depth))
    closing = "".join(f"A{level}\n" for level in reversed(range(depth)))
    return opening + "x\n" * body + closing


def test_nested_heredoc_bodies_are_not_indexed_again_at_every_level():
    small = lines_run(lambda: embedded_bodies(nested_heredocs(10, 2000), 1, 1))
    assert lines_run(lambda: embedded_bodies(nested_heredocs(40, 2000), 1, 1)) < small * LEVEL_GROWTH_LIMIT


def test_a_run_of_parentheses_in_command_position_is_scanned_in_linear_time():
    small = lines_run(lambda: shell_logic("(" * 500))
    assert lines_run(lambda: shell_logic("(" * 2000)) < small * GROWTH_LIMIT


@pytest.mark.parametrize("opener", ["$(", '"$('])
def test_nested_unclosed_substitutions_scan_the_text_after_them_once(opener):
    small = lines_run(lambda: shell_logic(opener * 25 + "()" * 1000))
    assert lines_run(lambda: shell_logic(opener * 100 + "()" * 1000)) < small * LEVEL_GROWTH_LIMIT


def workflow(size: int) -> bytes:
    root = "".join(f"k{index}: 1\n" for index in range(size))
    steps = "      - run: make | cat\n" * size
    return f"{root}jobs:\n  a:\n    steps:\n{steps}".encode()


def test_a_workflow_of_many_root_keys_and_steps_is_resolved_in_linear_time():
    small = lines_run(lambda: shell_runs(workflow(250)))
    assert lines_run(lambda: shell_runs(workflow(1000))) < small * GROWTH_LIMIT


@pytest.mark.parametrize(
    ("root", "job", "step", "expected"),
    [
        ("pwsh", None, None, []),
        ("pwsh", "bash", None, ["|"]),
        (None, "pwsh", "bash", ["|"]),
        ("bash", "pwsh", None, []),
    ],
)
def test_the_step_shell_beats_the_job_default_and_that_the_workflow_default(root, job, step, expected):
    top = "" if root is None else f"defaults:\n  run:\n    shell: {root}\n"
    own = "" if job is None else f"    defaults:\n      run:\n        shell: {job}\n"
    mine = "" if step is None else f"        shell: {step}\n"
    data = f"on: push\n{top}jobs:\n  a:\n{own}    steps:\n      - name: x\n{mine}        run: make | cat\n".encode()
    lines = logic_lines(shell_runs(data))
    assert [kind for _, kind in lines] == expected


def unbounded(item) -> bool:
    return item[0] == sre.MAX_REPEAT and item[1][1] == sre.MAXREPEAT


def holds(parsed, repeat, char: str) -> bool:
    inner = repeat[1][2]
    return linearre.single(inner[0][0], inner[0][1], parsed.state, parsed.state.flags).match(char) is not None


@pytest.mark.parametrize("flag", shell.FLAGS, ids=lambda flag: flag.pattern)
def test_a_code_flag_pattern_keeps_two_stars_apart_by_a_character_the_first_refuses(flag):
    parsed = _parser.parse(flag.pattern, 0)
    items = list(parsed)
    stars = [place for place, item in enumerate(items) if unbounded(item)]
    for first, second in itertools.pairwise(stars):
        between = [item for item in items[first + 1 : second] if item[0] == sre.LITERAL]
        assert between
        assert not holds(parsed, items[first], chr(between[0][1]))


@pytest.mark.parametrize("word", ["".join(chars) for size in range(1, 6) for chars in itertools.product("-cCa+!", repeat=size)])
def test_the_shell_flag_matches_the_words_it_always_matched(word):
    assert (shell.SHELL_FLAG.fullmatch(word) is not None) is (re.fullmatch(r"-[A-Za-z]*c[A-Za-z]*", word) is not None)
