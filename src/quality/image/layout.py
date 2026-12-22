import io
import json
import re
import tarfile
from pathlib import Path

DOCKER_MANIFEST = "manifest.json"
DIGEST = re.compile(r"sha256:([0-9a-f]{64})")
MAX_NESTING = 4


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


def image_manifest(layout: Path) -> dict:
    """
    Args:
        layout: An OCI layout directory.

    Returns:
        The manifest of its first image, the one trivy reads too; an index
        inside index.json is followed.

    Raises:
        ValueError: Indexes nest deeper than MAX_NESTING.
    """
    document = json.loads((layout / "index.json").read_bytes())
    for _ in range(MAX_NESTING):
        if "manifests" not in document:
            return document
        document = json.loads((layout / blob(document["manifests"][0]["digest"])).read_bytes())
    raise ValueError("indexes nest too deep")


def docker_manifest(layout: Path) -> bytes | None:
    """
    Args:
        layout: An OCI layout directory.

    Returns:
        The `manifest.json` of a `docker save` tar that names the layout's
        blobs, or None when the layout names no readable image.
    """
    try:
        manifest = image_manifest(layout)
        layers = [blob(layer["digest"]) for layer in manifest["layers"]]
        image = {"Config": blob(manifest["config"]["digest"]), "RepoTags": [], "Layers": layers}
    except (OSError, ValueError, LookupError, TypeError, RecursionError):
        return None
    return json.dumps([image]).encode("utf-8")


def packed(layout: Path, archive: Path) -> Path:
    """
    Args:
        layout: An OCI layout directory, or an unpacked `docker save` tar.
        archive: Path of the tar to write.

    Returns:
        archive: the directory's files plus docker_manifest() when it holds no
        `manifest.json`, without which osv-scanner reads no image.
    """
    with tarfile.open(archive, "w") as bundle:
        for item in sorted(layout.iterdir()):
            bundle.add(item, arcname=item.name)
        manifest = None if (layout / DOCKER_MANIFEST).exists() else docker_manifest(layout)
        if manifest is not None:
            member = tarfile.TarInfo(DOCKER_MANIFEST)
            member.size = len(manifest)
            bundle.addfile(member, io.BytesIO(manifest))
    return archive
