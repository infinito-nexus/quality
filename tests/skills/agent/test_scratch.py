import os
import shutil
import signal
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

import quality
from quality.agent.scratch import MARKER, Scratch, identity

PREFIX = "quality-"
HOLDER = """
import sys, time
from pathlib import Path
from quality.agent.scratch import Scratch

with Scratch(sys.argv[1], Path(sys.argv[2])) as folder:
    (folder / "home").mkdir()
    (folder / "home" / "copy").write_text("x", encoding="utf-8")
    (folder / "home").chmod(int(sys.argv[3], 8))
    print(folder.parent, flush=True)
    time.sleep(60)
"""


@contextmanager
def holder(home: Path, mode: str):
    """
    Args:
        home: Where another process creates a Scratch.
        mode: The octal mode of a folder in it.

    Yields:
        The process and its Scratch. The process is killed at the end.
    """
    env = {"PYTHONPATH": str(Path(quality.__file__).parents[1])}
    argv = [sys.executable, "-B", "-c", HOLDER, PREFIX, str(home), mode]
    with subprocess.Popen(argv, env=env, stdout=subprocess.PIPE, text=True) as process:
        try:
            yield process, Path(process.stdout.readline().strip())
        finally:
            process.kill()


def killed(home: Path) -> Path:
    """
    Returns:
        The Scratch a killed process left in home.
    """
    with holder(home, "755") as (process, left):
        process.send_signal(signal.SIGKILL)
        process.wait(timeout=30)
    return left


def names(home: Path) -> set:
    return {path.name for path in home.iterdir()}


@pytest.mark.parametrize("mode", ["755", "555"])
def test_folder_of_a_killed_process_is_removed_by_the_next_one(tmp_path, mode):
    with holder(tmp_path, mode) as (process, left):
        with Scratch(PREFIX, tmp_path) as folder:
            assert names(tmp_path) == {left.name, folder.parent.name}
        process.send_signal(signal.SIGKILL)
        process.wait(timeout=30)
        assert names(tmp_path) == {left.name}
        with Scratch(PREFIX, tmp_path) as folder:
            assert names(tmp_path) == {folder.parent.name}
    assert names(tmp_path) == set()


def test_folder_of_a_killed_process_stays_for_another_prefix(tmp_path):
    left = killed(tmp_path)
    with Scratch(f"{PREFIX}image-", tmp_path):
        assert left.is_dir()


@pytest.mark.parametrize("keep", [shutil.copytree, shutil.move])
def test_copied_or_renamed_folder_of_a_killed_process_stays(tmp_path, keep):
    kept = tmp_path / f"{PREFIX}kept"
    keep(killed(tmp_path), kept)
    with Scratch(PREFIX, tmp_path):
        pass
    assert names(tmp_path) == {kept.name}


def test_copy_that_keeps_the_name_in_another_folder_stays(tmp_path):
    left = killed(tmp_path)
    kept = shutil.copytree(left, tmp_path / "backup" / left.name)
    with Scratch(PREFIX, kept.parent):
        pass
    assert (kept / "work" / "home" / "copy").read_text(encoding="utf-8") == "x"


@pytest.mark.parametrize(
    ("made", "now", "stays"),
    [
        (("boot", "machine"), ("boot", ""), False),
        (("boot", "machine"), ("later", "machine"), False),
        (("boot", "machine"), ("other", "another"), True),
        (("", ""), ("", ""), True),
        (("boot", "uninitialized"), ("other", "uninitialized"), True),
    ],
    ids=["another container of this machine", "this machine after a restart", "another machine", "no machine has an id", "no machine has one yet"],
)
def test_only_a_folder_made_on_this_machine_is_left(tmp_path, monkeypatch, made, now, stays):
    left = killed(tmp_path)
    marker = left / MARKER
    inode, _, _, name = marker.read_text(encoding="utf-8").split(" ")
    marker.write_text(" ".join([inode, *made, name]), encoding="utf-8")
    for source, text in zip(("BOOT", "MACHINE"), now, strict=True):
        path = tmp_path / source
        monkeypatch.setattr(f"quality.agent.scratch.{source}", path)
        if text:
            path.write_text(f"{text}\n", encoding="ascii")
    with Scratch(PREFIX, tmp_path):
        assert left.is_dir() is stays


@pytest.mark.parametrize(
    ("answer", "code", "stays"),
    [(b"start", 0, False), (b"later", 0, True), (b"start", -1, True)],
    ids=["same start", "another start", "no answer"],
)
def test_a_system_without_the_files_tells_its_start_by_a_call(tmp_path, monkeypatch, answer, code, stays):
    def call(_name, found, _size, _new, _new_size) -> int:
        found.value = answer
        return code

    left = killed(tmp_path)
    marker = left / MARKER
    inode, _, _, name = marker.read_text(encoding="utf-8").split(" ")
    marker.write_text(f"{inode} start  {name}", encoding="utf-8")
    for source in ("BOOT", "MACHINE"):
        monkeypatch.setattr(f"quality.agent.scratch.{source}", tmp_path / "missing")
    monkeypatch.setattr("ctypes.CDLL", lambda _name: SimpleNamespace(sysctlbyname=call))
    with Scratch(PREFIX, tmp_path):
        assert left.is_dir() is stays


def test_folder_is_gone_although_its_lock_fails_to_close(tmp_path):
    def fail() -> None:
        raise OSError("stale file handle")

    with Scratch(PREFIX, tmp_path) as folder:
        assert folder.is_dir()
        scratch = Scratch(PREFIX, tmp_path)
        lock, scratch.lock = scratch.lock, SimpleNamespace(close=fail)
        with scratch:
            pass
        lock.close()
        assert names(tmp_path) == {folder.parent.name}


def test_folder_of_another_user_stays(tmp_path, monkeypatch):
    left = killed(tmp_path)
    monkeypatch.setattr(os, "getuid", lambda: left.stat().st_uid + 1)
    with Scratch(PREFIX, tmp_path):
        assert left.is_dir()


def test_link_put_in_place_of_the_handed_out_folder_is_not_followed(tmp_path):
    target = tmp_path / "target"
    target.mkdir()
    target.chmod(0o555)
    home = tmp_path / "home"
    home.mkdir()
    with Scratch(PREFIX, home) as folder:
        folder.rmdir()
        folder.symlink_to(target)
    assert target.stat().st_mode & 0o777 == 0o555
    assert names(home) == set()


def test_link_put_in_place_of_the_whole_folder_is_not_followed(tmp_path):
    victim = tmp_path / "victim"
    (victim / "work").mkdir(parents=True)
    (victim / "work" / "file").touch()
    with Scratch(PREFIX, tmp_path) as folder:
        moved = folder.parent.rename(tmp_path / "moved")
        folder.parent.symlink_to(victim)
    assert (victim / "work" / "file").is_file()
    assert names(moved) == set()


@pytest.mark.parametrize(
    "kind", ["unmarked", "marker with other words", "linked marker", "marker with a second name", "marker that is a folder", "link", "file"]
)
def test_anything_else_under_the_name_stays(tmp_path, kind):
    home, elsewhere = tmp_path / "home", tmp_path / "elsewhere"
    named = home / f"{PREFIX}notes"
    for folder in (home, elsewhere):
        folder.mkdir()
    if kind == "link":
        named.symlink_to(elsewhere)
    elif kind == "file":
        named.touch()
    else:
        named.mkdir()
        (named / "text").touch()
    descriptor = os.open(named, os.O_RDONLY)
    (elsewhere / MARKER).write_text(" ".join(identity(named.name, descriptor)), encoding="utf-8")
    os.close(descriptor)
    if kind == "linked marker":
        (named / MARKER).symlink_to(elsewhere / MARKER)
    elif kind == "marker with a second name":
        (named / MARKER).hardlink_to(elsewhere / MARKER)
    elif kind == "marker that is a folder":
        (named / MARKER).mkdir()
    elif kind == "marker with other words":
        (named / MARKER).write_text("notes", encoding="utf-8")
    before = sorted(tmp_path.rglob("*"))
    killed(home)
    with Scratch(PREFIX, home):
        pass
    assert sorted(tmp_path.rglob("*")) == before


def test_folder_is_private_and_gone_after_a_failure(tmp_path):
    with pytest.raises(ValueError, match="failed"), Scratch(PREFIX, tmp_path) as folder:
        assert [path.stat().st_mode & 0o777 for path in (folder.parent, folder)] == [0o700, 0o700]
        (folder / "read-only").mkdir()
        (folder / "read-only" / "file").touch()
        (folder / "read-only").chmod(0o555)
        raise ValueError("failed")
    assert names(tmp_path) == set()


@pytest.mark.needs("a user bound by file modes")
def test_what_cannot_be_removed_yet_is_removed_by_a_later_process(tmp_path):
    with Scratch(PREFIX, tmp_path) as folder:
        closed = folder / "closed"
        closed.mkdir()
        (closed / "file").touch()
        closed.chmod(0)
    assert closed.is_dir()
    closed.chmod(0o700)
    with Scratch(PREFIX, tmp_path):
        assert not closed.exists()
    assert names(tmp_path) == set()


def test_folder_too_deep_to_remove_stops_nobody(tmp_path, monkeypatch):
    def too_deep(*_args, **_options):
        raise RecursionError

    monkeypatch.setattr("quality.agent.scratch.shutil.rmtree", too_deep)
    with Scratch(PREFIX, tmp_path) as first:
        pass
    with Scratch(PREFIX, tmp_path) as second:
        assert first.is_dir()
        assert second.is_dir()


def test_folder_that_cannot_be_marked_is_removed_at_once(tmp_path, monkeypatch):
    def full(_name, _folder):
        raise OSError("no space left on device")

    monkeypatch.setattr("quality.agent.scratch.marked", full)
    with pytest.raises(OSError, match="no space left"):
        Scratch(PREFIX, tmp_path)
    assert names(tmp_path) == set()


def test_folder_that_cannot_be_listed_still_takes_a_new_one(tmp_path):
    tmp_path.chmod(0o300)
    try:
        with Scratch(PREFIX, tmp_path) as folder:
            assert folder.is_dir()
        assert not folder.parent.exists()
    finally:
        tmp_path.chmod(0o700)


def test_folder_that_cannot_be_locked_is_never_taken_for_a_left_one(tmp_path, monkeypatch):
    def refuse(_handle):
        raise OSError("no locks available")

    monkeypatch.setattr("quality.agent.nofollow.try_lock", refuse)
    with Scratch(PREFIX, tmp_path) as first:
        monkeypatch.undo()
        with Scratch(PREFIX, tmp_path):
            assert first.is_dir()
    assert names(tmp_path) == set()
