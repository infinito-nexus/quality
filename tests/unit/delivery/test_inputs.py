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
    ],
)
def test_a_read_input_is_documented(line, missing):
    assert undocumented(f"on: push\n  {line}\n", PAGES, PROVIDED) == ([2] if missing else [])


def test_a_kind_without_a_page_is_not_judged():
    assert undocumented("a: ${{ vars.LOST }}\n", {"secrets": PAGES["secrets"]}, PROVIDED) == []


def test_a_hostile_line_takes_linear_time():
    started = time.monotonic()
    for piece in ("${{", "${{ secrets.a", "secrets.", " " * 8):
        undocumented(piece * (SIZE // len(piece)), PAGES, PROVIDED)
    assert time.monotonic() - started < SECONDS
