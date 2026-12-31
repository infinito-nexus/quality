import errno
import os
import subprocess
import sys
from datetime import timedelta
from itertools import count
from pathlib import Path

import pytest

from quality import QualityError, db, dbswap
from quality.ruledata import load
from tests.unit.deep.support import NOW, RULES, bundle_at

OLD = NOW - timedelta(days=1)
KILLED_CODE = 9
KILLED_SWAP = f"""
import os, shutil, sys
from pathlib import Path
from quality import dbswap

source, root, steps = Path(sys.argv[1]), Path(sys.argv[2]), [int(sys.argv[3])]


def counted(call):
    def step(*args, **options):
        if not steps[0]:
            os._exit({KILLED_CODE})
        steps[0] -= 1
        return call(*args, **options)
    return step


with dbswap.staging(root) as work:
    shutil.copytree(source, work, dirs_exist_ok=True)
    for owner, name in ((os, "rename"), (os, "unlink"), (os, "rmdir"), (dbswap, "exchanged")):
        setattr(owner, name, counted(getattr(owner, name)))
    dbswap.replace_bundle(work, root)
"""


def refused_fetch(_work: Path, *_args) -> None:
    raise QualityError("no network")


def in_three_steps(monkeypatch) -> None:
    monkeypatch.setattr(dbswap, "exchanged", lambda _first, _second: False)


def dates(*bundles: Path) -> list:
    return [db.open_bundle(bundle, 7, NOW).date for bundle in bundles]


@pytest.fixture
def pair(tmp_path):
    return bundle_at(tmp_path / "work", NOW), bundle_at(tmp_path / "db", OLD)


def test_a_swap_killed_at_any_step_leaves_a_bundle_and_at_most_an_empty_folder(tmp_path, monkeypatch):
    env = {"PYTHONPATH": str(Path(db.__file__).parents[1])}
    monkeypatch.setattr(db, "fetch_trivy", refused_fetch)
    for step in count():
        home = tmp_path / str(step)
        root = bundle_at(home / "db", OLD)
        source = bundle_at(tmp_path / "source" / str(step), NOW)
        argv = [sys.executable, "-B", "-c", KILLED_SWAP, str(source), str(root), str(step)]
        code = subprocess.run(argv, env=env, check=False).returncode
        with pytest.raises(QualityError, match="no network"):
            db.update(root, load(RULES), os.environ["PATH"], {})
        assert dates(root) == [NOW if step else OLD]
        assert [path.name for path in home.iterdir() if any(path.iterdir())] == ["db"]
        if code == 0:
            break
        assert code == KILLED_CODE
    assert step > 2


@pytest.mark.parametrize("one_step", [True, False])
def test_the_two_bundles_change_places(pair, monkeypatch, one_step):
    if not one_step:
        in_three_steps(monkeypatch)
    dbswap.replace_bundle(*pair)
    assert dates(*pair) == [OLD, NOW]
    assert {path.name for path in pair[0].parent.iterdir()} == {"db", "work"}


@pytest.mark.parametrize(
    ("failing", "renamed", "stands"),
    [(1, False, OLD), (1, True, OLD), (2, False, OLD), (2, True, NOW)],
    ids=["before the first", "after the first", "before the second", "after the second"],
)
def test_a_signal_during_the_swap_in_three_steps_leaves_a_bundle(pair, monkeypatch, failing, renamed, stands):
    rename = os.rename
    calls = []

    def interrupted(*args, **options) -> None:
        calls.append(args)
        if len(calls) != failing or renamed:
            rename(*args, **options)
        if len(calls) == failing:
            raise KeyboardInterrupt

    in_three_steps(monkeypatch)
    monkeypatch.setattr(os, "rename", interrupted)
    with pytest.raises(KeyboardInterrupt):
        dbswap.replace_bundle(*pair)
    assert dates(pair[1]) == [stands]


def test_a_bundle_that_took_the_place_before_the_lock_stays(pair, monkeypatch):
    work, root = pair
    lock = dbswap.fcntl.flock

    def locked_too_late(handle, operation) -> None:
        monkeypatch.undo()
        root.rename(root.with_name("moved"))
        bundle_at(root, OLD)
        lock(handle, operation)

    monkeypatch.setattr(dbswap.fcntl, "flock", locked_too_late)
    with pytest.raises(QualityError, match="was replaced during the update"):
        dbswap.replace_bundle(work, root)
    assert dates(work, root) == [NOW, OLD]


def test_what_came_to_an_empty_place_at_the_last_moment_stays(tmp_path, monkeypatch):
    work, root = bundle_at(tmp_path / "work", NOW), tmp_path / "db"

    def checked_too_early(path: Path) -> None:
        path.mkdir()
        (path / "notes.txt").touch()

    monkeypatch.setattr(dbswap, "refuse_foreign", checked_too_early)
    with pytest.raises(QualityError, match="cannot replace .*: Directory not empty"):
        dbswap.replace_bundle(work, root)
    assert (root / "notes.txt").is_file()
    assert dates(work) == [NOW]


def test_bundle_of_another_user_stays_in_place(pair, monkeypatch):
    def refuse(_fd: int, _mode: int) -> None:
        raise PermissionError(errno.EPERM, "Operation not permitted")

    monkeypatch.setattr(os, "fchmod", refuse)
    with pytest.raises(QualityError, match="cannot replace .*: Operation not permitted"):
        dbswap.replace_bundle(*pair)
    assert dates(*pair) == [NOW, OLD]


def test_open_bundle_keeps_update_from_swapping_it(pair):
    work, root = pair
    bundle = db.open_bundle(root, 7, NOW)
    with pytest.raises(QualityError, match="in use by a running check"):
        dbswap.replace_bundle(work, root)
    assert dates(work) == [NOW]
    bundle.handle.close()
    dbswap.replace_bundle(work, root)
    assert dates(root) == [NOW]


def test_a_bundle_on_a_file_system_without_locks_fails_closed(tmp_path, monkeypatch):
    def unlocked(_handle, _operation):
        raise OSError(errno.ENOLCK, os.strerror(errno.ENOLCK))

    root = bundle_at(tmp_path / "b", NOW)
    monkeypatch.setattr(db.fcntl, "flock", unlocked)
    with pytest.raises(QualityError, match=f"cannot lock the vulnerability database at .*: {os.strerror(errno.ENOLCK)}"):
        db.open_bundle(root, 7, NOW)
