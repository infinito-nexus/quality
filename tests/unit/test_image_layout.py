import hashlib
import json
import os
import tarfile

import pytest

from quality.image.layout import packed

CAP = 4096
ESCAPE = "sha256:" + "../" * 21 + "x"


def stored(layout, content: bytes) -> dict:
    digest = hashlib.sha256(content).hexdigest()
    blobs = layout / "blobs" / "sha256"
    blobs.mkdir(parents=True, exist_ok=True)
    (blobs / digest).write_bytes(content)
    return {"digest": f"sha256:{digest}"}


def stored_document(layout, document: dict) -> dict:
    return stored(layout, json.dumps(document).encode())


@pytest.fixture
def layout(tmp_path):
    directory = tmp_path / "layout"
    manifest = {"config": stored(directory, b"config"), "layers": [stored(directory, b"first"), stored(directory, b"second")]}
    (directory / "index.json").write_text(json.dumps({"manifests": [stored_document(directory, manifest)]}), encoding="utf-8")
    return directory


def contents(layout, tmp_path) -> dict:
    with tarfile.open(packed(layout, tmp_path / "layout.tar", CAP)) as archive:
        return {member.name: archive.extractfile(member).read() for member in archive if member.isfile()}


def named(files: dict) -> list:
    image = json.loads(files["manifest.json"])[0]
    return [files[path] for path in (image["Config"], *image["Layers"])]


def test_an_oci_layout_gets_a_docker_manifest_that_names_its_blobs(layout, tmp_path):
    assert named(contents(layout, tmp_path)) == [b"config", b"first", b"second"]


def test_an_index_inside_the_index_is_followed(layout, tmp_path):
    inner = json.loads((layout / "index.json").read_text(encoding="utf-8"))
    (layout / "index.json").write_text(json.dumps({"manifests": [stored_document(layout, inner)]}), encoding="utf-8")
    assert named(contents(layout, tmp_path)) == [b"config", b"first", b"second"]


def test_a_directory_with_its_own_docker_manifest_keeps_it(layout, tmp_path):
    (layout / "manifest.json").write_bytes(b"[own]")
    assert contents(layout, tmp_path)["manifest.json"] == b"[own]"


@pytest.mark.parametrize(
    "index",
    ["not json", "[]", "{}", json.dumps({"manifests": []}), json.dumps({"manifests": [{"digest": ESCAPE}]})],
    ids=["no-json", "list", "empty", "no-manifest", "path-as-digest"],
)
def test_a_layout_that_names_no_image_is_packed_without_a_manifest(layout, tmp_path, index):
    (layout / "index.json").write_text(index, encoding="utf-8")
    files = contents(layout, tmp_path)
    assert "manifest.json" not in files and files["index.json"] == index.encode()


def test_an_index_that_is_a_pipe_is_packed_without_waiting_for_a_writer(layout, tmp_path):
    (layout / "index.json").unlink()
    os.mkfifo(layout / "index.json")
    assert "manifest.json" not in contents(layout, tmp_path)


def test_an_index_that_is_a_link_is_not_followed(layout, tmp_path):
    (layout / "index.json").rename(tmp_path / "index.json")
    (layout / "index.json").symlink_to(tmp_path / "index.json")
    with tarfile.open(packed(layout, tmp_path / "layout.tar", CAP)) as archive:
        assert "manifest.json" not in archive.getnames()


@pytest.mark.parametrize(("room", "written"), [(0, True), (-1, False)])
def test_an_index_over_the_cap_is_not_read(layout, tmp_path, room, written):
    cap = max(path.stat().st_size for path in layout.rglob("*") if path.is_file()) + room
    with tarfile.open(packed(layout, tmp_path / "layout.tar", cap)) as archive:
        assert ("manifest.json" in archive.getnames()) == written
