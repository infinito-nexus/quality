import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from quality.legal import answers

ANSWER = {"file": {"holders": ["Zoë"]}, "rules": []}
ROOM = 1 << 20


@pytest.fixture
def store(tmp_path):
    return answers.opened(tmp_path / "cache" / "quality" / "scancode", ROOM)


def cut(path: Path) -> None:
    path.write_bytes(path.read_bytes()[:-9])


def damaged(path: Path) -> None:
    path.write_bytes(path.read_bytes().replace(b"holders", b"h0lders"))


def of_another_format(path: Path) -> None:
    path.write_text('{"file": {}, "rules": []}\n', encoding="utf-8")


def of_another_shape(path: Path) -> None:
    answers.Answers(path.parent, ROOM).write(path.name, {"file": {}})


def a_list(path: Path) -> None:
    answers.Answers(path.parent, ROOM).write(path.name, [*ANSWER])


def not_text(path: Path) -> None:
    path.write_bytes(b"\xff\xfe\n\x00")


def emptied(path: Path) -> None:
    path.write_bytes(b"")


def linked(path: Path) -> None:
    path.rename(path.with_name("elsewhere"))
    path.symlink_to("elsewhere")


def moved(path: Path) -> None:
    path.with_name("second").rename(path)


@pytest.mark.parametrize("change", [cut, damaged, of_another_format, of_another_shape, a_list, not_text, emptied, linked, moved])
def test_an_entry_that_is_not_the_written_one_counts_as_absent(store, change):
    store.write("first", ANSWER)
    store.write("second", {"file": {"holders": []}, "rules": []})
    assert store.read("first") == ANSWER
    change(store.root / "first")
    assert store.read("first") is None
    store.write("first", ANSWER)
    assert store.read("first") == ANSWER


def test_an_entry_of_another_user_counts_as_absent(store, monkeypatch):
    store.write("first", ANSWER)
    stranger = os.getuid() + 1
    monkeypatch.setattr(os, "getuid", lambda: stranger)
    assert store.read("first") is None


def test_only_its_user_can_read_the_store(store):
    previous = os.umask(0)
    try:
        store.write("first", ANSWER)
        other = answers.opened(store.root.with_name("other"), ROOM)
    finally:
        os.umask(previous)
    assert [path.stat().st_mode & 0o077 for path in (store.root, other.root, store.root / "first")] == [0, 0, 0]


@pytest.mark.parametrize("folder", ["quality", "quality/scancode"])
def test_a_folder_others_can_write_or_a_link_is_no_store(tmp_path, folder):
    place = tmp_path / "quality" / "scancode"
    assert answers.opened(place, ROOM) is not None
    (tmp_path / folder).chmod(0o777)
    assert answers.opened(place, ROOM) is None
    (tmp_path / folder).chmod(0o700)
    (tmp_path / folder).rename(tmp_path / "real")
    (tmp_path / folder).symlink_to(tmp_path / "real")
    assert answers.opened(place, ROOM) is None


def test_the_entries_nobody_used_for_the_longest_time_leave_a_full_store(store):
    names = ["never-used", "used-again", "youngest"]
    for age, name in enumerate(names):
        store.write(name, ANSWER)
        os.utime(store.root / name, (age, age))
    assert store.read("used-again") == ANSWER
    size = sum(size for _, size, _ in answers.by_age(store.root)) // len(names)
    answers.Answers(store.root, 3 * size).trim()
    assert sorted(path.name for path in store.root.iterdir()) == sorted(names)
    answers.Answers(store.root, 3 * size - 1).trim()
    assert sorted(path.name for path in store.root.iterdir()) == ["used-again", "youngest"]
    answers.Answers(store.root, size).trim()
    assert [path.name for path in store.root.iterdir()] == ["used-again"]


def test_a_small_entry_counts_with_the_room_it_takes_on_disk(store):
    path = store.root / "small"
    path.write_bytes(b"x")
    assert [size for _, size, _ in answers.by_age(store.root)] == [path.stat().st_blocks * answers.DISK_BLOCK]


def test_what_a_killed_run_left_half_written_is_removed_like_an_entry(store):
    (store.root / ".first.0123456789abcdef").write_bytes(b"half")
    answers.Answers(store.root, 0).trim()
    assert list(store.root.iterdir()) == []


def test_a_reader_never_meets_a_half_written_entry(store, monkeypatch):
    store.write("first", ANSWER)
    met = []
    real = os.replace

    def replace(*args, **options):
        met.append(store.read("first"))
        real(*args, **options)

    monkeypatch.setattr(os, "replace", replace)
    store.write("first", {"file": {}, "rules": []})
    assert met == [ANSWER]
    assert store.read("first") == {"file": {}, "rules": []}


def test_runs_side_by_side_leave_only_whole_entries(store):
    def work(turn: int) -> list:
        answers.opened(store.root, ROOM).write("shared", {"file": {"turn": turn}, "rules": []})
        found = store.read("shared")
        store.write(f"own-{turn}", ANSWER)
        answers.Answers(store.root, 20 * answers.DISK_BLOCK).trim()
        return found

    with ThreadPoolExecutor(8) as pool:
        found = list(pool.map(work, range(64)))
    assert all(answer is None or answer["file"]["turn"] in range(64) for answer in found)
    assert all(store.read(path.name) is not None for path in store.root.iterdir())


def test_a_store_that_cannot_be_written_takes_no_answer_and_stops_nothing(store):
    store.root.rename(store.root.with_name("gone"))
    store.write("first", ANSWER)
    store.trim()
    assert store.read("first") is None


def test_no_store_where_its_folder_cannot_be_made(tmp_path):
    (tmp_path / "quality").write_text("a file", encoding="utf-8")
    assert answers.opened(tmp_path / "quality" / "scancode", ROOM) is None


def test_the_store_lies_in_the_users_cache_and_nowhere_without_one(tmp_path):
    repository = str(tmp_path / "repository")
    assert answers.place(True, {"XDG_CACHE_HOME": "/c", "HOME": "/h"}, repository) == Path("/c/quality/scancode")
    assert answers.place(True, {"XDG_CACHE_HOME": "relative", "HOME": "/h"}, repository) == Path("/h/.cache/quality/scancode")
    assert answers.place(True, {"HOME": "relative"}, repository) is None
    assert answers.place(False, {"HOME": "/h"}, repository) is None


def test_a_folder_in_the_checked_repository_is_no_store(tmp_path):
    repository = tmp_path / "repository"
    (repository / "cache").mkdir(parents=True)
    (tmp_path / "behind").symlink_to(repository / "cache")
    (tmp_path / "alias").symlink_to(repository)
    for home in (repository / "cache", tmp_path / "behind", tmp_path / "alias", tmp_path / "x" / ".." / "repository"):
        assert answers.place(True, {"XDG_CACHE_HOME": str(home)}, str(repository)) is None
    (repository / "out").symlink_to(tmp_path)
    for way in (repository, tmp_path / "alias"):
        assert answers.place(True, {"XDG_CACHE_HOME": str(way / "out")}, str(repository)) is None
