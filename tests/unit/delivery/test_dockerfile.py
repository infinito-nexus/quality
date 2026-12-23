import time

import pytest

from quality.generic.dockerfile import (
    apt_without_retries,
    stale_apt_lists,
    undeclared_from_args,
)

SIZE = 200_000
SECONDS = 5


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("ARG A\nFROM ${A}\n", []),
        ("FROM ${A}\nARG A\n", [1]),
        ("ARG A\nFROM ${A} AS one\nARG B\nFROM ${B}\n", [4]),
        ("ARG A\nFROM ${B}:${A}\n", [2]),
        ("ARG A=1 B='x y' C\nFROM $A:$B-$C\n", []),
        ("ARG A='B=1'\nFROM $B\n", [2]),
        ("ARG A \\\n  B\nFROM \\\n  $A$B\n", []),
        ("from $a\n", [1]),
        ("FROM --platform=$BUILDPLATFORM go:1 AS a\nFROM go:1-${TARGETARCH}\n", []),
        ("FROM ${A:-debian:12}\nFROM ${A-x}\nFROM debian${A:+-slim}\n", []),
        ("FROM ${A:?set it}\n", [1]),
        ("FROM debian:12\nRUN <<EOF\nFROM ${A}\nEOF\nRUN echo \\\n  FROM ${A}\n# FROM ${A}\n", []),
        ("{% if a %}\nARG A\n{% endif %}\nFROM ${A}\nFROM {{ image['$x'] }}\n", []),
        ("FROM ${\nFROM\nARG\nARG \"\n", []),
    ],
    ids=[
        "declared",
        "declared-late",
        "declared-in-a-stage",
        "one-of-two",
        "several-per-arg",
        "name-inside-a-value",
        "continued",
        "lower-case",
        "platform",
        "own-default",
        "required",
        "no-instruction",
        "template",
        "broken",
    ],
)
def test_a_from_reads_only_args_declared_before_the_first_stage(text, expected):
    assert undeclared_from_args(text) == expected


@pytest.mark.parametrize("rows_of", [apt_without_retries, stale_apt_lists, undeclared_from_args])
@pytest.mark.parametrize("piece", ["{%", "apt-get -x ", "FROM ${a:?", "ARG \"'", "FROM <<a\n"], ids=["tags", "options", "variables", "quotes", "heredocs"])
def test_a_hostile_dockerfile_takes_linear_time(rows_of, piece):
    started = time.monotonic()
    rows_of("RUN apt-get update; " + piece * (SIZE // len(piece)))
    rows_of(piece * (SIZE // len(piece)))
    assert time.monotonic() - started < SECONDS


def test_a_long_run_of_purge_flags_takes_linear_time():
    started = time.monotonic()
    assert stale_apt_lists(f"RUN rm -{'r' * SIZE} x; apt-get update\n") == [1]
    assert stale_apt_lists(f"RUN rm -{'r' * SIZE} /var/lib/apt/lists/*; apt-get update\n") == []
    assert time.monotonic() - started < SECONDS
