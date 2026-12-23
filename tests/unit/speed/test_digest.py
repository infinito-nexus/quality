import hashlib
import shutil
import threading

import pytest

from quality import QualityError, db
from tests.unit.deep.support import NOW
from tests.unit.speed.support import called_with

CONTENT = {"trivy/db/trivy.db": b"a" * 3, "trivy/java-db/java.db": b"", "osv/PyPI/all.zip": b"c", "licenses/index.json": b"{}"}


@pytest.fixture
def bundle(tmp_path):
    root = tmp_path / "bundle"
    for name, data in CONTENT.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(data)
    lines = "".join(f"{hashlib.sha256(data).hexdigest()}  {name}\n" for name, data in sorted(CONTENT.items()))
    db.write_manifest(root, NOW, f"sha256:{hashlib.sha256(lines.encode()).hexdigest()}")
    return root


def test_opening_a_bundle_hashes_each_file_once(bundle, monkeypatch):
    hashed = called_with(monkeypatch, db, "file_digest")
    assert db.open_bundle(bundle, 7, NOW).root == bundle
    assert sorted(path.relative_to(bundle).as_posix() for path in hashed) == sorted(CONTENT)


def test_the_files_are_hashed_side_by_side(bundle, monkeypatch):
    every_file = threading.Barrier(len(CONTENT))
    digest = db.file_digest

    def meeting(path):
        every_file.wait(timeout=30)
        return digest(path)

    monkeypatch.setattr(db, "file_digest", meeting)
    assert db.open_bundle(bundle, 7, NOW).root == bundle


@pytest.mark.parametrize("name", sorted(CONTENT))
def test_a_change_of_any_file_is_refused(bundle, name):
    (bundle / name).write_bytes(CONTENT[name] + b"x")
    with pytest.raises(QualityError, match="does not match its digest"):
        db.open_bundle(bundle, 7, NOW)


def test_two_files_that_swap_their_content_are_refused(bundle):
    first, second = bundle / "trivy/db/trivy.db", bundle / "osv/PyPI/all.zip"
    kept = bundle.parent / "kept"
    shutil.move(first, kept)
    shutil.move(second, first)
    shutil.move(kept, second)
    with pytest.raises(QualityError, match="does not match its digest"):
        db.open_bundle(bundle, 7, NOW)
