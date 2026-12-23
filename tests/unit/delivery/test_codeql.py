from pathlib import Path

import pytest

from quality.generic.delivery.codeql import MOST_VALUES, scans
from tests.unit.delivery.support import rows
from tests.unit.timing import SLOWDOWN_LIMIT, slowdowns

LANGUAGES = "repo.bots.codeql-languages"
FIXTURES = Path(__file__).parents[1] / "fixtures" / "delivery"
CODEQL = ".github/workflows/codeql.yml"
ACTION = "github/codeql-action/init"
FROM_MATRIX = f"{{uses: {ACTION}@v4, with: {{languages: '${{{{ matrix.language }}}}'}}}}"


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        ({"a.py": "\n"}, [10]),
        ({"a.py": "\n", "a.go": "\n"}, []),
        ({"a.py": "\n", "a.go": "\n", "a.ts": "\n"}, [15]),
        ({"a.go": "\n", ".cache/a.ts": "\n"}, [7]),
    ],
    ids=["surplus", "equal", "missing", "matrix-list"],
)
def test_codeql_scans_the_languages_of_the_repository(tmp_path, files, expected):
    text = (FIXTURES / "codeql.yml").read_text(encoding="utf-8")
    assert rows(tmp_path, LANGUAGES, {CODEQL: text, **files}, [CODEQL]) == [(CODEQL, line) for line in expected]


@pytest.mark.parametrize(
    ("languages", "expected"),
    [
        ("languages: actions, python", []),
        ("languages: 'actions,javascript'", [5, 7]),
        ("languages: ${{ inputs.languages }}", []),
        ("languages: ${{ matrix.language }}", []),
        ("queries: security-extended", []),
    ],
    ids=["equal", "both", "expression", "no-matrix", "own-choice"],
)
def test_codeql_languages_may_stand_in_the_step(tmp_path, languages, expected):
    text = f"on: push\njobs:\n  a:\n    steps:\n      - uses: {ACTION}@v4\n        with:\n          {languages}\n"
    assert rows(tmp_path, LANGUAGES, {CODEQL: text, "a.py": "\n"}, [CODEQL]) == [(CODEQL, line) for line in expected]


def job(name: str, matrix: str, steps: str) -> str:
    return f"  {name}:\n    strategy: {{matrix: {matrix}}}\n    steps: {steps}\n"


def test_jobs_that_share_their_steps_scan_the_languages_of_both(tmp_path):
    text = "jobs:\n" + job("a", "{language: [actions]}", f"&s [{FROM_MATRIX}]") + job("b", "{language: [go]}", "*s")
    assert rows(tmp_path, LANGUAGES, {CODEQL: text, "a.py": "\n"}, [CODEQL]) == [(CODEQL, 4), (CODEQL, 6)]


@pytest.mark.parametrize("matrix", ["{language: '${{ inputs.all }}'}", "{language: ['${{ inputs.one }}']}", "'${{ inputs.all }}'", f"{{language: [{'go, ' * MOST_VALUES}go]}}"])
def test_a_matrix_an_expression_builds_or_past_the_bound_is_not_judged(matrix):
    assert scans(CODEQL, ("jobs:\n" + job("a", matrix, f"[{FROM_MATRIX}]")).encode(), ACTION) is None


def shared(size: int) -> bytes:
    values = f"x: &l [{'go, ' * min(size, MOST_VALUES - 1)}go]\n"
    return (values + "jobs:\n" + job("a", "{language: *l}", f"&s [{FROM_MATRIX}]") + "".join(job(f"b{number}", "{language: *l}", "*s") for number in range(size))).encode()


def shared_text(size: int) -> bytes:
    step = f"&s {{uses: {ACTION}@v4, with: {{languages: '{'go ' * size}'}}}}"
    return f"x: [{step}]\njobs:\n".encode() + b"".join(f"  b{number}: {{steps: [*s]}}\n".encode() for number in range(size))


@pytest.mark.parametrize(("build", "size"), [(shared, 60), (shared_text, 150)], ids=["matrix", "step"])
def test_languages_shared_by_many_jobs_are_read_once(build, size):
    assert scans(CODEQL, build(size), ACTION)[1]
    assert min(slowdowns(lambda data: scans(CODEQL, data, ACTION), size, build)) < SLOWDOWN_LIMIT
