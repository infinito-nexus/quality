import time

import pytest

from quality.generic.delivery.inputs import documented, undocumented

PAGES = {"secrets": documented("| `HELD` | signs |\n`HELD_LONG`"), "vars": documented("`SWITCH`")}
PROVIDED = frozenset({"GITHUB_TOKEN"})
SIZE = 200_000
SECONDS = 5


@pytest.mark.parametrize(
    ("line", "missing"),
    [
        ("a: ${{ secrets.HELD }}", False),
        ("a: ${{ secrets.LOST }}", True),
        ("a: ${{ secrets.HELD || secrets.LOST }}", True),
        ("a: ${{ secrets.LONG }}", True),
        ("a: ${{ secrets.GITHUB_TOKEN }}", False),
        ("a: ${{ vars.SWITCH }}${{ vars.LOST }}", True),
        ("a: ${{ vars.HELD }}", True),
        ("if: vars.LOST == 'x'", True),
        ("- if: vars.SWITCH == 'x'", False),
        ("# a: ${{ secrets.LOST }}", False),
        ("run: cat secrets.yml", False),
        ("a: ${{ steps.secrets.LOST }}", False),
        ("a: ${{ secrets['LOST'] }}", True),
        ("a: ${{ secrets[ 'HELD' ] }}", False),
        ("a: ${{ format('{0}', secrets.LOST) }}", True),
        ("a: ${{ a }} secrets.LOST", False),
    ],
)
def test_a_read_input_is_documented(line, missing):
    assert undocumented(f"on: push\n  {line}\n", PAGES, PROVIDED) == ([2] if missing else [])


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("  if: >-\n    a &&\n\n    vars.LOST\n  run: vars.LOST\n", [4]),
        ("  - if: a &&\n      vars.LOST\n    run: vars.LOST\n", [2]),
        ("  - if: a\n    env: vars.LOST\n", []),
        ("  a: ${{ b &&\n    secrets.LOST ||\n    vars.LOST }}\n  c: secrets.LOST\n", [2, 3]),
        ("  if: a &&\n  # vars.LOST\n    vars.LOST\n", [3]),
    ],
    ids=["block", "plain", "one-line", "expression", "comment"],
)
def test_a_condition_or_an_expression_may_span_lines(text, expected):
    assert undocumented(text, PAGES, PROVIDED) == expected


def test_a_kind_without_a_page_is_not_judged():
    assert undocumented("a: ${{ vars.LOST }}\n", {"secrets": PAGES["secrets"]}, PROVIDED) == []


def test_a_hostile_line_takes_linear_time():
    started = time.monotonic()
    for piece in ("${{", "${{ secrets.a", "secrets.", " " * 8, "${{ }", "secrets[ ", "if:\n ", "${{ secrets.a }}\n"):
        undocumented(piece * (SIZE // len(piece)), PAGES, PROVIDED)
    assert time.monotonic() - started < SECONDS
