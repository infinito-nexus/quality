import errno
from datetime import timedelta
from pathlib import Path

import pytest

from quality import QualityError, db, dbhome
from quality.agent.scratch import writable
from quality.legal import index
from tests.unit.deep.support import NOW, bundle_at


def test_location_prefers_option_then_xdg_state_then_home(tmp_path):
    assert dbhome.location(str(tmp_path / "x"), {}) == tmp_path / "x"
    state = {"XDG_STATE_HOME": "/s", "XDG_CACHE_HOME": "/c", "HOME": "/h"}
    assert dbhome.location(None, state) == Path("/s/quality/db")
    assert dbhome.location(None, {"XDG_STATE_HOME": "rel", "HOME": "/h"}) == Path("/h/.local/state/quality/db")


def test_location_without_any_root_names_the_key():
    with pytest.raises(QualityError, match="XDG_STATE_HOME"):
        dbhome.location(None, {"HOME": "relative"})


def test_legacy_bundle_is_copied_once_and_left_for_older_releases(tmp_path):
    cache = tmp_path / "cache"
    state = tmp_path / "state"
    old = bundle_at(cache / "quality" / "db", NOW)
    digest = db.tree_digest(old)
    environ = {"XDG_CACHE_HOME": str(cache), "XDG_STATE_HOME": str(state), "HOME": str(tmp_path)}
    root = dbhome.bundle_root(None, environ)
    assert root == state / "quality" / "db"
    assert db.open_bundle(old, 7, NOW).digest == digest
    assert db.open_bundle(root, 7, NOW).digest == digest
    assert sorted(path.name for path in root.parent.iterdir()) == ["db"]
    (root / db.TRIVY_DIR / "db" / "trivy.db").write_bytes(b"newer")
    db.write_manifest(root, NOW, db.tree_digest(root))
    assert dbhome.bundle_root(None, environ) == root
    assert (root / db.TRIVY_DIR / "db" / "trivy.db").read_bytes() == b"newer"


def test_legacy_bundle_that_is_corrupt_stays_and_is_not_copied(tmp_path):
    cache = tmp_path / "cache"
    old = bundle_at(cache / "quality" / "db", NOW)
    (old / db.TRIVY_DIR / "db" / "trivy.db").write_bytes(b"tampered")
    environ = {"XDG_CACHE_HOME": str(cache), "XDG_STATE_HOME": str(tmp_path / "state"), "HOME": str(tmp_path)}
    root = dbhome.bundle_root(None, environ)
    assert not root.exists()
    assert old.exists()


def test_legacy_copy_that_changed_while_copying_is_dropped(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    old = bundle_at(cache / "quality" / "db", NOW)
    environ = {"XDG_CACHE_HOME": str(cache), "XDG_STATE_HOME": str(tmp_path / "state"), "HOME": str(tmp_path)}
    real_copytree = dbhome.shutil.copytree

    def copytree(source, target, *args, **options):
        copied = real_copytree(source, target, *args, **options)
        if Path(source) == old:
            swapped = Path(target) / db.TRIVY_DIR / "db" / "trivy.db"
            swapped.chmod(0o600)
            swapped.write_bytes(b"half-swapped")
        return copied

    monkeypatch.setattr(dbhome.shutil, "copytree", copytree)
    root = dbhome.bundle_root(None, environ)
    assert not root.exists()
    assert list(root.parent.iterdir()) == []
    assert dbhome.intact(old)


def test_read_only_legacy_bundle_is_copied_without_leaving_staging_behind(tmp_path):
    cache = tmp_path / "cache"
    old = bundle_at(cache / "quality" / "db", NOW)
    for directory in [*(path for path in old.rglob("*") if path.is_dir()), old]:
        directory.chmod(0o555)
    environ = {"XDG_CACHE_HOME": str(cache), "XDG_STATE_HOME": str(tmp_path / "state"), "HOME": str(tmp_path)}
    root = dbhome.bundle_root(None, environ)
    assert db.open_bundle(root, 7, NOW).digest == db.tree_digest(old)
    assert sorted(path.name for path in root.parent.iterdir()) == ["db"]
    writable(old, None)


@pytest.mark.needs("a user bound by file modes")
def test_unwritable_state_directory_leaves_the_bundle_missing_without_crashing(tmp_path):
    cache = tmp_path / "cache"
    bundle_at(cache / "quality" / "db", NOW)
    parent = tmp_path / "state" / "quality"
    parent.mkdir(parents=True, mode=0o700)
    parent.chmod(0o500)
    environ = {"XDG_CACHE_HOME": str(cache), "XDG_STATE_HOME": str(tmp_path / "state"), "HOME": str(tmp_path)}
    try:
        root = dbhome.bundle_root(None, environ)
        assert not root.exists()
    finally:
        parent.chmod(0o700)


def test_option_never_migrates(tmp_path):
    cache = tmp_path / "cache"
    old = bundle_at(cache / "quality" / "db", NOW)
    environ = {"XDG_CACHE_HOME": str(cache), "XDG_STATE_HOME": str(tmp_path / "state")}
    assert dbhome.bundle_root(str(tmp_path / "other"), environ) == tmp_path / "other"
    assert old.exists()


def homes(root: Path, state: str, cache: str) -> dict:
    return {"XDG_STATE_HOME": str(root / state), "XDG_CACHE_HOME": str(root / cache), "HOME": str(root)}


@pytest.mark.parametrize(
    ("state", "cache", "bundle"),
    [("checked/state", "cache", None), ("link", "cache", None), ("state", "checked/cache", "checked/cache"), ("checked/state", "cache", "cache")],
    ids=["by-name", "behind-a-link", "legacy", "copied-into-it"],
)
def test_a_bundle_in_the_checked_repository_is_refused_unless_the_caller_names_it(tmp_path, state, cache, bundle):
    checked = tmp_path / "checked"
    checked.mkdir()
    (tmp_path / "link").symlink_to(checked)
    if bundle is not None:
        bundle_at(tmp_path / bundle / "quality" / "db", NOW)
    environ = homes(tmp_path, state, cache)
    with pytest.raises(QualityError, match="lies in the checked repository"):
        index.source(None, environ, str(checked))()
    dbhome.refuse_checked(str(checked / "db"), environ, str(checked))


def test_a_bundle_outside_is_taken_although_a_legacy_place_inside_could_hold_one(tmp_path):
    dbhome.refuse_checked(None, homes(tmp_path, "state", "checked/cache"), str(tmp_path / "checked"))


def at_now():
    return NOW


def test_missing_bundle_runs_the_update_once_then_opens_it(tmp_path):
    root = tmp_path / "db"
    calls = []

    def heal():
        calls.append(1)
        bundle_at(root, NOW)

    assert dbhome.open_healed(root, 7, at_now, heal).root == root
    assert calls == [1]


def test_a_bundle_dated_while_the_update_ran_opens(tmp_path):
    root = tmp_path / "db"
    clock = iter([NOW, NOW + timedelta(minutes=5)])
    bundle = dbhome.open_healed(root, 7, lambda: next(clock), lambda: bundle_at(root, NOW + timedelta(minutes=4)))
    assert bundle.date == NOW + timedelta(minutes=4)


def test_a_bundle_dated_after_the_update_is_refused(tmp_path):
    root = tmp_path / "db"
    clock = iter([NOW, NOW + timedelta(minutes=5)])
    with pytest.raises(QualityError, match="in the future"):
        dbhome.open_healed(root, 7, lambda: next(clock), lambda: bundle_at(root, NOW + timedelta(minutes=6)))


def test_failed_update_keeps_the_loud_error_with_the_hint(tmp_path):
    def heal():
        raise QualityError("could not fetch https://x: URLError")

    with pytest.raises(QualityError, match="no vulnerability database at .*run `quality db update`.*could not fetch"):
        dbhome.open_healed(tmp_path / "absent", 7, at_now, heal)


@pytest.mark.parametrize("failure", [QualityError("in use by a running check"), OSError(errno.ENOTEMPTY, "Directory not empty")])
def test_failed_update_opens_the_bundle_a_parallel_check_fetched(tmp_path, failure):
    root = tmp_path / "db"

    def heal():
        bundle_at(root, NOW)
        raise failure

    assert dbhome.open_healed(root, 7, at_now, heal).root == root


def test_without_an_update_function_a_missing_bundle_is_refused(tmp_path):
    with pytest.raises(QualityError, match="run `quality db update`"):
        dbhome.open_healed(tmp_path / "absent", 7, at_now, None)


def test_stale_bundle_is_not_healed(tmp_path):
    root = bundle_at(tmp_path / "db", NOW - timedelta(days=30))
    with pytest.raises(QualityError, match="older than"):
        dbhome.open_healed(root, 7, at_now, lambda: pytest.fail("healed a stale bundle"))


def test_corrupt_bundle_is_not_healed(tmp_path):
    root = bundle_at(tmp_path / "db", NOW)
    (root / db.TRIVY_DIR / "db" / "trivy.db").write_bytes(b"tampered")
    with pytest.raises(QualityError, match="does not match its digest"):
        dbhome.open_healed(root, 7, at_now, lambda: pytest.fail("healed a corrupt bundle"))
