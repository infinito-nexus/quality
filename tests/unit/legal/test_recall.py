import json
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path

import pytest

from quality import QualityError, process
from quality.adapters import Collector, Runtime, scancode
from quality.adapters.base import checked_rules
from quality.adapters.memory import MIB
from quality.legal import answers, recall
from quality.legal.checks import NO_SCAN
from quality.process import Completed, ToolTimeout, Unfinished
from tests.unit.deep.support import DATA, bound_of, snapshot_of
from tests.unit.stubs import install_stub

ORIGIN = "legal.foreign-origin"
COPYRIGHT = "legal.foreign-copyright"
SITE = "lib/python3.14/site-packages"
FILES = {
    "LICENSE": "MIT License\n\nHOLDER Example Project\n",
    "a.py": "GPL\n",
    "b.py": "y = 1\nHOLDER Someone\n",
    "c.sh": "HOLDER Example Project\n",
    "d.py": "",
}
FOUND = [(COPYRIGHT, "b.py", 2), (ORIGIN, "a.py", 1)]
MID_YEAR = datetime(2026, 7, 1, tzinfo=timezone.utc)
STAGED = ["file", "file.py", "file.py", "file.py", "file.sh"]
SOFT_LIMIT = int(DATA.tool("scancode")["file_timeout"] / scancode.SOFT_SHARE)


@dataclass
class Machine:
    """
    Args:
        root: Folder of one test: the scanner, the store and the trees.
        store: The scan_store of its runs.
        settings: What its runs set in the place of tools.yml.
        scanner: Folder in root that holds the scanner.
    """

    root: Path
    store: Path | None
    settings: dict
    scanner: str

    def packages(self) -> Path:
        return self.root / self.scanner / SITE

    def scans(self) -> list:
        log = self.root / "log"
        return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []

    def hits(self, name: str, files: dict) -> list:
        """
        Args:
            name: Folder of the tree, new for each call.
            files: Path to text.

        Returns:
            The findings of both rules over those files, from the program
            itself.
        """
        path_value = os.pathsep.join([str(self.root / self.scanner / "bin"), os.environ["PATH"]])
        resources = {"threads": 1, "memory_share": 0.5, "scan_store": self.store, **self.settings}
        runtime = Runtime(path_value, {"PATH": path_value}, self.root / "empty", self.root / "repository", False, resources)
        kinds = dict.fromkeys((path for path in files if path != "LICENSE"), "any")
        bound = [bound_of(ORIGIN, "scancode", kinds), bound_of(COPYRIGHT, "scancode", kinds)]
        return Collector(DATA, runtime).run_tool("scancode", bound, snapshot_of(self.root / "trees" / name / "head", files))

    def check(self, name: str, files: dict) -> tuple:
        """
        Args:
            name, files: As hits() takes them.

        Returns:
            The findings as (rule, path, line) and the names of the files the
            scanner was given.
        """
        before = len(self.scans())
        found = sorted((hit.rule.id, hit.path, hit.line) for hit in self.hits(name, files))
        return found, sorted(name for scan in self.scans()[before:] for name in scan["names"])


@pytest.fixture
def machine(tmp_path, monkeypatch):
    monkeypatch.setattr(recall, "utc_now", lambda: MID_YEAR)
    made = Machine(tmp_path, tmp_path / "cache" / "quality" / "scancode", {}, "scanner")
    install_stub(tmp_path / "scanner" / "bin", "scancode", "python/scancode.py", {"log": tmp_path / "log", "errors": "", "exit": 0})
    index = made.packages() / recall.RULE_INDEX
    index.parent.mkdir(parents=True)
    index.write_bytes(b"rules")
    (made.packages() / "scanner-1.0.dist-info").mkdir()
    return made


def test_a_second_run_finds_the_same_and_starts_no_scanner(machine):
    assert machine.check("first", FILES) == (FOUND, STAGED)
    assert machine.check("second", FILES) == (FOUND, [])
    assert len(machine.scans()) == 1
    machine.store = None
    assert machine.check("without", FILES) == (FOUND, STAGED)


def test_only_a_changed_file_is_scanned_again(machine):
    machine.check("first", FILES)
    changed = {**FILES, "c.sh": "HOLDER Somebody Else\n"}
    assert machine.check("second", changed) == ([(COPYRIGHT, "b.py", 2), (COPYRIGHT, "c.sh", 1), (ORIGIN, "a.py", 1)], ["file.sh"])


def test_a_changed_licence_file_is_scanned_again_and_judges_the_kept_answers_anew(machine):
    machine.check("first", FILES)
    changed = {**FILES, "LICENSE": "MIT License\n\nHOLDER Someone\n"}
    assert machine.check("second", changed) == ([(COPYRIGHT, "c.sh", 1), (ORIGIN, "a.py", 1)], ["file"])


def test_the_place_of_a_file_does_not_matter_but_the_name_the_scanner_sees_does(machine):
    machine.check("first", {"a.py": "GPL\n"})
    assert machine.check("moved", {"deep/z.py": "GPL\n"}) == ([(ORIGIN, "deep/z.py", 1)], [])
    assert machine.check("renamed", {"a.sh": "GPL\n"}) == ([(ORIGIN, "a.sh", 1)], ["file.sh"])


def new_version(machine: Machine) -> None:
    (machine.packages() / "scanner-1.0.dist-info").rename(machine.packages() / "scanner-1.1.dist-info")


def new_place(machine: Machine) -> None:
    (machine.root / machine.scanner).rename(machine.root / "another")
    machine.scanner = "another"


def new_rules(machine: Machine) -> None:
    (machine.packages() / recall.RULE_INDEX).write_bytes(b"other rules")


def new_score(machine: Machine) -> None:
    machine.settings = {"license_score": DATA.tool("scancode")["license_score"] - 1}


def new_timeout(machine: Machine) -> None:
    machine.settings = {"file_timeout": DATA.tool("scancode")["file_timeout"] + 1}


@pytest.mark.parametrize("change", [new_version, new_place, new_rules, new_score, new_timeout])
def test_another_scanner_or_option_scans_every_file_again(machine, change):
    machine.check("first", FILES)
    change(machine)
    assert machine.check("second", FILES) == (FOUND, STAGED)
    assert machine.check("third", FILES) == (FOUND, [])


def test_the_thread_cap_is_no_option_an_answer_hangs_on(machine, monkeypatch):
    monkeypatch.setattr(scancode, "unix_sockets", lambda: True)
    many = {f"{number}.py": f"y = {number}\n" for number in range(2 * scancode.FILES_PER_PROCESS)}
    machine.settings = {"threads": 2}
    machine.check("first", many)
    machine.settings = {"threads": 1}
    assert machine.check("second", {**many, "new.py": "GPL\n"}) == ([(ORIGIN, "new.py", 1)], ["file.py"])
    machine.settings = {"threads": 2}
    assert machine.check("third", {**many, "newer.py": "GPL\n\n"}) == ([(ORIGIN, "newer.py", 1)], ["file.py"])
    given = [scan["argv"][scan["argv"].index("--processes") + 1] for scan in machine.scans()]
    assert given == ["2", "0", "0"]


@pytest.mark.parametrize(
    ("before", "after", "again"),
    [("2026-07-01", "2026-07-02", []), ("2026-07-01", "2027-07-01", STAGED), ("2026-12-31", "2026-12-31", STAGED), ("2027-01-01", "2027-01-01", STAGED)],
    ids=["same-year", "next-year", "last-day", "first-day"],
)
def test_a_new_year_scans_every_file_again(machine, monkeypatch, before, after, again):
    monkeypatch.setattr(recall, "utc_now", lambda: datetime.fromisoformat(before).replace(tzinfo=timezone.utc))
    assert machine.check("first", FILES) == (FOUND, STAGED)
    monkeypatch.setattr(recall, "utc_now", lambda: datetime.fromisoformat(after).replace(tzinfo=timezone.utc))
    assert machine.check("second", FILES) == (FOUND, again)


@pytest.mark.parametrize(
    ("text", "found"),
    [(f"SECONDS {SOFT_LIMIT}\n", [(COPYRIGHT, "a.py", None), (ORIGIN, "a.py", None)]), ("ELSEWHERE\n", [(ORIGIN, "a.py", 1)])],
    ids=["past-its-soft-limit", "answer-of-another-file"],
)
def test_an_answer_that_may_lack_or_borrow_something_is_never_kept(machine, text, found):
    files = {"a.py": text, "b.py": f"SECONDS {SOFT_LIMIT - 0.1}\n"}
    assert machine.check("first", files) == (found, ["file.py", "file.py"])
    assert machine.check("second", files) == (found, ["file.py"])


def test_a_file_the_scanner_gave_up_on_stays_unchecked_in_every_run(machine):
    files = {"a.py": "STUCK\n", "b.py": "GPL\n"}
    for name, scanned in (("first", ["file.py", "file.py"]), ("second", ["file.py"])):
        before = len(machine.scans())
        hits = machine.hits(name, files)
        assert sorted((hit.rule.id, hit.path, NO_SCAN in hit.ids) for hit in hits) == [(COPYRIGHT, "a.py", True), (ORIGIN, "a.py", True), (ORIGIN, "b.py", False)]
        assert machine.scans()[before]["names"] == scanned


@pytest.mark.parametrize(
    ("behaviour", "message"),
    [({"errors": "Timeout waiting for resource. Path unknown.\n", "exit": 0}, "reported an error"), ({"errors": "", "exit": 3}, "undocumented code 3")],
    ids=["error-without-a-file", "exit-code"],
)
def test_a_run_quality_refuses_leaves_no_answer(machine, behaviour, message):
    program = machine.root / "scanner" / "bin"
    install_stub(program, "scancode", "python/scancode.py", {"log": machine.root / "log", **behaviour})
    with pytest.raises(QualityError, match=message):
        machine.check("first", FILES)
    install_stub(program, "scancode", "python/scancode.py", {"log": machine.root / "log", "errors": "", "exit": 0})
    assert machine.check("second", FILES) == (FOUND, STAGED)


@pytest.mark.parametrize(
    ("line", "message"),
    [("BROKEN", "could not scan a file"), ("UNLISTED", "does not document"), ("UNTIMED", "does not document"), ("UNREFERENCED", "does not document")],
    ids=["error-that-is-no-timeout", "file-left-out", "file-without-its-times", "match-without-its-rule"],
)
def test_a_report_the_adapter_refuses_leaves_no_answer(machine, line, message):
    with pytest.raises(QualityError, match=message):
        machine.check("first", {**FILES, "z.py": f"{line}\n"})
    assert list(machine.store.iterdir()) == []
    assert machine.check("second", FILES) == (FOUND, STAGED)


def test_the_answer_of_a_file_with_an_spdx_identifier_is_kept(machine):
    files = {**FILES, "e.py": "SPDX\n"}
    first = machine.check("first", files)
    assert machine.check("second", files) == (first[0], [])


def test_a_scan_in_parts_finds_the_same_as_one(machine):
    machine.settings = {"part_files": 2}
    assert machine.check("first", FILES) == (FOUND, STAGED)
    assert [len(scan["names"]) for scan in machine.scans()] == [2, 2, 1]
    assert machine.check("second", FILES) == (FOUND, [])
    machine.store = None
    assert machine.check("without", FILES) == (FOUND, STAGED)
    assert len(machine.scans()) == 4


def test_only_files_without_an_answer_fill_a_part(machine):
    machine.check("first", FILES)
    machine.settings = {"part_files": 2}
    changed = {**FILES, "new.py": "GPL\n\n", "newer.py": "y = 2\n"}
    assert machine.check("second", changed) == ([*FOUND, (ORIGIN, "new.py", 1)], ["file.py", "file.py"])
    assert len(machine.scans()) == 2


@pytest.mark.parametrize(("pool", "given"), [(True, [("2", 16), ("2", 16), ("0", 4)]), (False, [("0", 8)] * 4 + [("0", 4)])], ids=["pool", "in-process"])
def test_a_part_grows_with_the_workers_that_share_it(machine, monkeypatch, pool, given):
    monkeypatch.setattr(scancode, "unix_sockets", lambda: pool)
    machine.settings = {"threads": 2, "part_files": scancode.FILES_PER_PROCESS}
    machine.check("first", {f"{number}.py": f"y = {number}\n" for number in range(36)})
    assert [(scan["argv"][scan["argv"].index("--processes") + 1], len(scan["names"])) for scan in machine.scans()] == given


def ended(argv: list, cwd: str, env: dict, timeout: float) -> Completed:
    raise Unfinished("scancode was killed by signal 9")


def refused(argv: list, cwd: str, env: dict, timeout: float) -> Completed:
    return replace(process.run(argv, cwd, env, timeout), code=3)


def cut_off(argv: list, cwd: str, env: dict, timeout: float) -> Completed:
    return replace(process.run(argv, cwd, env, timeout), stdout=b'{"headers": []')


@pytest.mark.parametrize("last", [ended, refused, cut_off])
def test_a_scan_that_fails_halfway_keeps_the_answers_of_its_finished_parts(machine, monkeypatch, last):
    machine.settings = {"part_files": 2}
    runs = iter([process.run, last])
    monkeypatch.setattr(recall, "run", lambda *args: next(runs)(*args))
    with pytest.raises(QualityError):
        machine.check("first", FILES)
    monkeypatch.setattr(recall, "run", process.run)
    first = machine.scans()[0]["names"]
    found, again = machine.check("second", FILES)
    assert found == FOUND
    assert sorted([*first, *again]) == STAGED


def test_a_part_past_the_timeout_scans_no_finished_file_again(machine, monkeypatch):
    def late(*_args) -> Completed:
        raise ToolTimeout("scancode exceeded its timeout of 1 s and was killed")

    machine.settings = {"part_files": 2}
    runs = iter([process.run, late])
    monkeypatch.setattr(recall, "run", lambda *args: next(runs, process.run)(*args))
    assert machine.check("first", FILES) == (FOUND, STAGED)
    assert next(runs, None) is None


def test_each_run_cuts_the_store_back_to_its_bound(machine):
    machine.check("first", FILES)
    [youngest, *_] = [size for _, size, _ in answers.by_age(machine.store)]
    assert len(list(machine.store.iterdir())) == len(FILES)
    machine.settings = {"store_mib": youngest / MIB}
    machine.check("second", {"new.py": "GPL\n\n"})
    assert len(list(machine.store.iterdir())) == 1


@pytest.mark.parametrize(
    ("now", "scanned"),
    [(MID_YEAR, []), (datetime(2026, 12, 31, tzinfo=timezone.utc), STAGED)],
    ids=["all-answers-from-the-store", "turn-of-the-year"],
)
def test_a_check_that_keeps_no_new_answer_cuts_the_store_back_too(machine, monkeypatch, now, scanned):
    machine.check("first", FILES)
    monkeypatch.setattr(recall, "utc_now", lambda: now)
    machine.settings = {"store_mib": 0}
    assert machine.check("second", FILES) == (FOUND, scanned)
    assert list(machine.store.iterdir()) == []


def test_a_damaged_entry_is_scanned_again_and_replaced(machine):
    machine.check("first", FILES)
    for path in machine.store.iterdir():
        path.write_bytes(path.read_bytes()[:-1])
    assert machine.check("second", FILES) == (FOUND, STAGED)
    assert machine.check("third", FILES) == (FOUND, [])


def test_a_scanner_nothing_tells_apart_gets_no_store(machine):
    (machine.packages() / recall.RULE_INDEX).unlink()
    assert machine.check("first", FILES) == (FOUND, STAGED)
    assert machine.check("second", FILES) == (FOUND, STAGED)


def test_two_runs_at_once_find_what_one_finds(machine):
    with ThreadPoolExecutor(2) as pool:
        found = list(pool.map(lambda name: sorted((hit.rule.id, hit.path, hit.line) for hit in machine.hits(name, FILES)), ["left", "right"]))
    assert found == [FOUND, FOUND]
    assert machine.check("after", FILES) == (FOUND, [])


def test_the_store_keeps_what_the_scanner_said_and_nothing_quality_made_of_it(machine):
    machine.check("first", {"a.py": "GPL\nHOLDER Someone\n"})
    [entry] = machine.store.iterdir()
    _seal, _, body = entry.read_text(encoding="utf-8").partition("\n")
    kept = json.loads(body)
    assert kept["file"]["holders"] == [{"holder": "Someone", "start_line": 2}]
    assert kept["rules"] == [{"identifier": "gpl.RULE", "is_license_text": False, "is_license_notice": True}]
    words = {rule.id for item in [bound_of(ORIGIN, "scancode", {"a.py": "any"})] for rule in checked_rules(scancode.Command([], [], [item]))}
    assert not any(word in body for word in [*words, "a.py", str(machine.root)])
