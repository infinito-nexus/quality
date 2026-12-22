import io
import json
import os
import re
import stat
import tarfile
from pathlib import Path

DOCKER_MANIFEST = "manifest.json"
DIGEST = re.compile(r"sha256:([0-9a-f]{64})")
INDEX_DEPTH = 4
READ_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


def blob(digest: str) -> str:
    """
    Args:
        digest: Digest of an OCI descriptor.

    Returns:
        The blob's path inside its layout.

    Raises:
        ValueError: It is no sha256 digest.
    """
    found = DIGEST.fullmatch(digest)
    if found is None:
        raise ValueError(f"{digest!r} is no sha256 digest")
    return f"blobs/sha256/{found[1]}"


def document(path: Path, cap: int) -> dict:
    """
    Args:
        path: A JSON file of a layout.
        cap: The most bytes it may have.

    Returns:
        What it holds.

    Raises:
        OSError: It is missing or a link.
        ValueError: It is no regular file, too large or no JSON.
    """
    with open(os.open(path, READ_FLAGS), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > cap:
            raise ValueError(f"{path.name} is no regular file of at most {cap} bytes")
        return json.loads(stream.read(cap))


def image_manifest(layout: Path, cap: int) -> dict:
    """
    Args:
        layout: An OCI layout directory.
        cap: The most bytes an index or manifest may have.

    Returns:
        The manifest of its first image, the one trivy reads too; an index
        inside index.json is followed.

    Raises:
        ValueError: Indexes nest deeper than INDEX_DEPTH.
    """
    found = document(layout / "index.json", cap)
    for _ in range(INDEX_DEPTH):
        if "manifests" not in found:
            return found
        found = document(layout / blob(found["manifests"][0]["digest"]), cap)
    raise ValueError("indexes nest too deep")


def docker_manifest(layout: Path, cap: int) -> bytes | None:
    """
    Args:
        layout: An OCI layout directory.
        cap: The most bytes an index or manifest may have.

    Returns:
        The `manifest.json` of a `docker save` tar that names the layout's
        blobs, or None when the layout names no readable image.
    """
    try:
        manifest = image_manifest(layout, cap)
        layers = [blob(layer["digest"]) for layer in manifest["layers"]]
        image = {"Config": blob(manifest["config"]["digest"]), "RepoTags": [], "Layers": layers}
    except (OSError, ValueError, LookupError, TypeError, RecursionError):
        return None
    return json.dumps([image]).encode("utf-8")


def packed(layout: Path, archive: Path, cap: int) -> Path:
    """
    Args:
        layout: An OCI layout directory, or an unpacked `docker save` tar.
        archive: Path of the tar to write.
        cap: The most bytes an index or manifest may have.

    Returns:
        archive: the directory's files plus docker_manifest() when it holds no
        `manifest.json`, without which osv-scanner reads no image.
    """
    with tarfile.open(archive, "w") as bundle:
        for item in sorted(layout.iterdir()):
            bundle.add(item, arcname=item.name)
        manifest = None if (layout / DOCKER_MANIFEST).exists() else docker_manifest(layout, cap)
        if manifest is not None:
            member = tarfile.TarInfo(DOCKER_MANIFEST)
            member.size = len(manifest)
            bundle.addfile(member, io.BytesIO(manifest))
    return archive
