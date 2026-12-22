from types import SimpleNamespace

import pytest

from quality import suppress
from quality.embedded import recipes
from quality.ignorefile import folder_lines
from quality.snapshot import Snapshot
from tests.unit.deep.support import DATA
from tests.unit.test_shell_linear import CPU_FLOOR, TIMED_GROWTH_LIMIT, cpu_seconds

SIZE = 200
GROWTH_LIMIT = 8


class Copies(str):
    copied = 0

    def __getitem__(self, key):
        found = super().__getitem__(key)
        Copies.copied += len(found)
        return found


class Searches:
    def __init__(self, pattern):
        self.pattern = pattern
        self.read = 0

    def search(self, text):
        self.read += len(text)
        return self.pattern.search(text)


class Trims(str):
    trimmed = 0

    def rstrip(self, *chars):
        Trims.trimmed += len(self)
        return super().rstrip(*chars)


class Dockerfile(str):
    def split(self, *args):
        return [Trims(line) for line in super().split(*args)]


def commented(path, text: str) -> Snapshot:
    (path / "a.yml").write_text(text, encoding="utf-8")
    return Snapshot(path, {"a.yml": None}, [], set(), DATA.kinds, set(), {}, None, {})


def copied(size: int) -> int:
    Copies.copied = 0
    assert suppress.line_comment(Copies("x#" * size), "#") is None
    return Copies.copied


def searched(folder, monkeypatch, size: int) -> int:
    folder.mkdir()
    snapshot = commented(folder, "a: b # nocheck: coding.x -- " + "y" * size + "\n")
    rule = SimpleNamespace(id="coding.x", hard=False, unwaivable=False, waived_from_base=lambda: False)
    hits = [SimpleNamespace(rule=rule, path="a.yml", line=1) for _ in range(size)]
    counted = Searches(suppress.NOCHECK)
    with monkeypatch.context() as patch:
        patch.setattr(suppress, "NOCHECK", counted)
        kept, applied, withheld = suppress.split_nocheck(hits, snapshot, None)
    assert (kept, [item.rule for item in applied], withheld) == ([], ["coding.x"], [])
    return counted.read


def trimmed(size: int) -> int:
    Trims.trimmed = 0
    text = Dockerfile("RUN " + "x" * size + "\\ \n" + "\n" * size + "y\n")
    assert [line for line, _ in recipes.run_bodies(text)] == [1]
    return Trims.trimmed


def test_a_line_of_hashes_without_a_blank_copies_each_character_a_fixed_number_of_times():
    assert copied(4 * SIZE) < GROWTH_LIMIT * copied(SIZE)


@pytest.mark.parametrize(
    ("text", "expected"),
    [("# a", "# a"), ("\N{ZERO WIDTH NO-BREAK SPACE}# a", "# a"), ("x# a", None), ("x # a", "# a"), ("xy# a", None)],
)
def test_a_hash_opens_a_comment_at_the_line_start_behind_a_byte_order_mark_or_a_blank(text, expected):
    assert suppress.line_comment(text, "#") == expected


def test_findings_on_one_line_read_its_comment_once(tmp_path, monkeypatch):
    small = searched(tmp_path / "small", monkeypatch, SIZE)
    assert searched(tmp_path / "large", monkeypatch, 4 * SIZE) < GROWTH_LIMIT * small


def test_a_continuation_followed_by_empty_lines_trims_its_line_once():
    assert trimmed(4 * SIZE) < GROWTH_LIMIT * trimmed(SIZE)


def test_empty_and_comment_lines_stay_inside_a_continuation():
    assert recipes.run_bodies("RUN a \\ \n\n# note\nb\nRUN c\n") == [(1, " a \\ \nb"), (5, " c")]


def test_a_folder_waiver_with_a_long_run_of_blanks_in_its_reason_is_read_in_linear_time():
    def lines(size: int) -> list:
        return folder_lines(("# nocheck: coding.x -- a" + " " * size + "b\n").encode())

    small = cpu_seconds(lambda: lines(5000))
    assert cpu_seconds(lambda: lines(20000)) < max(small, CPU_FLOOR) * TIMED_GROWTH_LIMIT


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        (" # nocheck: coding.x -- a  b \t", ("coding.x", "a  b")),
        ("#nocheck:coding.x", ("coding.x", None)),
        ("# nocheck: coding.x -- ", None),
        ("a # nocheck: coding.x -- b", None),
    ],
)
def test_a_folder_waiver_line_names_a_rule_and_its_reason(line, expected):
    found = [(match["rule"], match["reason"]) for _, match in folder_lines(line.encode())]
    assert found == ([] if expected is None else [expected])
