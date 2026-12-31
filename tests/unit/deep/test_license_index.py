from pathlib import Path

import pytest

from quality import QualityError, db, dbhome
from quality.legal import index
from tests.unit.deep.support import NOW, bundle_at

PACKAGES = {"PyPI": {"alpha": {"1.0": "MIT", "*": "MIT"}}}


def licensed_bundle(root: Path, packages: dict) -> Path:
    (root / db.TRIVY_DIR).mkdir(parents=True)
    licenses = index.write_index(root, packages)
    db.write_manifest(root, NOW, db.tree_digest(root), licenses)
    return root


def test_license_index_round_trips_and_is_covered_by_the_bundle_digest(tmp_path):
    root = licensed_bundle(tmp_path / "bundle", PACKAGES)
    assert index.read_index(root) == PACKAGES
    before = db.tree_digest(root)
    (root / db.LICENSE_DIR / db.LICENSE_INDEX).write_text('{"format": 1, "packages": {}}\n', encoding="utf-8")
    assert db.tree_digest(root) != before
    with pytest.raises(QualityError, match="licence index .* does not match its digest"):
        index.read_index(root)


def test_license_index_is_absent_without_a_bundle_or_an_index(tmp_path):
    assert index.read_index(tmp_path / "absent") is None
    assert index.read_index(bundle_at(tmp_path / "old", NOW)) is None


def legacy_environment(root: Path) -> dict:
    return {"XDG_CACHE_HOME": str(root / "cache"), "XDG_STATE_HOME": str(root / "state"), "HOME": str(root)}


def test_license_index_source_reads_a_legacy_bundle_before_and_after_its_copy(tmp_path, monkeypatch):
    licensed_bundle(tmp_path / "cache" / "quality" / "db", PACKAGES)
    environ = legacy_environment(tmp_path)
    with monkeypatch.context() as patched:
        patched.setattr(db, "tree_digest", lambda root: pytest.fail(f"hashed every database at {root}"))
        assert index.source(None, environ, str(tmp_path / "checked"))() == PACKAGES
    assert not (tmp_path / "state").exists()
    copied = dbhome.bundle_root(None, environ)
    assert index.read_index(copied) == PACKAGES
    index.write_index(tmp_path / "cache" / "quality" / "db", {})
    assert index.source(None, environ, str(tmp_path / "checked"))() == PACKAGES


@pytest.mark.parametrize("home", ["cache", "state"])
def test_a_changed_license_index_is_refused_at_the_legacy_and_the_default_place(tmp_path, home):
    index.write_index(licensed_bundle(tmp_path / home / "quality" / "db", PACKAGES), {})
    with pytest.raises(QualityError, match="licence index .* does not match its digest"):
        index.source(None, legacy_environment(tmp_path), str(tmp_path / "checked"))()


def test_license_index_refuses_a_link_and_a_linked_index(tmp_path):
    root = licensed_bundle(tmp_path / "bundle", PACKAGES)
    (tmp_path / "link").symlink_to(root)
    with pytest.raises(QualityError, match="is a link"):
        index.read_index(tmp_path / "link")
    target = root / db.LICENSE_DIR / db.LICENSE_INDEX
    target.rename(tmp_path / "moved.json")
    target.symlink_to(tmp_path / "moved.json")
    with pytest.raises(QualityError, match="unreadable"):
        index.read_index(root)
