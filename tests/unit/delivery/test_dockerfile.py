import time

import pytest

from quality.adapters.builtin import run_builtin
from quality.generic.dockerfile import (
    apt_without_retries,
    inline_pip_pins,
    stale_apt_lists,
    undeclared_from_args,
)
from tests.unit.deep.support import bound_of, snapshot_of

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
        ("FROM go:1-${TARGETOSVERSION} AS $TARGETSTAGE\nFROM go:1-${BUILDSTAGE}\n", [2]),
        ("FROM ${A:-debian:12}\nFROM ${A-x}\nFROM debian${A:+-slim}\n", []),
        ("FROM ${A:?set it}\n", [1]),
        ("FROM debian:12\nRUN <<EOF\nFROM ${A}\nEOF\nRUN echo \\\n  FROM ${A}\n# FROM ${A}\n", []),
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
        "version-and-stage",
        "own-default",
        "required",
        "no-instruction",
        "broken",
    ],
)
def test_a_from_reads_only_args_declared_before_the_first_stage(text, expected):
    assert undeclared_from_args(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("RUN pip install a==1\n", [1]),
        ("RUN pip install \\\n  a==1 \\\n  b \\\n  'c[d]==2'\n", [2, 4]),
        ("RUN pip install \\\n  # a==1 is there\n\n  b==2\n", [4]),
        ("RUN pip install -r r.txt \\\n  && echo a==1\n", []),
        ("RUN pip install a==1; pip install b; pip install c==2\n", [1]),
        ("RUN apt-get update && /v/bin/pip --quiet install \\\n  a==1\n", [2]),
        ("RUN pip install -r r.txt # a==1\n", []),
        ("RUN pip install a\nRUN echo b==1\n", []),
        ("RUN pip install -r - <<EOF\na==1\nEOF\n", []),
        ("RUN <<EOF\npip install a==1\nEOF\n", [2]),
        ("RUN pip install a=={{ version }} b==$B 'c>=1,<2' d===x\n", []),
        ("RUN pip download a==1\n", []),
    ],
    ids=[
        "one-line",
        "every-line",
        "comment-inside",
        "next-command",
        "several-commands",
        "options",
        "comment-behind",
        "next-instruction",
        "requirements-heredoc",
        "script-heredoc",
        "no-literal",
        "no-install",
    ],
)
def test_every_pin_of_a_pip_install_is_named_on_its_line(text, expected):
    assert inline_pip_pins(text) == expected


@pytest.mark.parametrize(
    ("rule", "text", "file", "template"),
    [
        ("coding.dockerfile-arg-scope", "{% if a %}\nARG A\n{% endif %}\nFROM ${A}\nFROM {{ image['$x'] }}\n", [5], []),
        ("version.dockerfile-pip-pin", "RUN pip install \\\n{% if x %}\n  a==1 \\\n{% endif %}\n  b==2\n", [], [3, 5]),
        ("coding.apt-no-retries", "RUN docker inspect -f '{{ .A }} apt-get update {{ .B }}'\n", [1], [1]),
        ("security.apt-stale-lists", "RUN echo '{{ a }}'; apt-get update\n", [1], [1]),
    ],
)
def test_only_a_template_loses_what_its_tags_hold(tmp_path, rule, text, file, template):
    kinds = {"Dockerfile": file, "Dockerfile.j2": template}
    for name, expected in kinds.items():
        item = bound_of(rule, "builtin", {name: "dockerfile"})
        assert [hit.line for hit in run_builtin(item, snapshot_of(tmp_path, {name: text}), {})] == expected


@pytest.mark.parametrize("rows_of", [apt_without_retries, inline_pip_pins, stale_apt_lists, undeclared_from_args])
@pytest.mark.parametrize(
    "piece",
    ["{%", "apt-get -x ", "FROM ${a:?", "ARG \"'", "FROM <<a\n", " -pip", "pip install a[", "pip install \\\n#\n"],
    ids=["tags", "options", "variables", "quotes", "heredocs", "pip-options", "extras", "continuations"],
)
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
