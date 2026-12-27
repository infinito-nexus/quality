import functools
import hashlib
import json
import os
import stat
from pathlib import Path

from quality import QualityError
from quality.db import (
    FORMAT,
    LICENSE_DIR,
    LICENSE_INDEX,
    LICENSE_KEY,
    MANIFEST,
    file_digest,
    locked_manifest,
    read_manifest,
    unreadable,
)
from quality.dbhome import location, refuse_checked, uncopied

LATEST = "*"
REBUILD_HINT = "run `quality db update --licenses <repo>`, which rebuilds it"


def write_index(root: Path, packages: dict) -> str:
    """
    Args:
        root: Bundle directory.
        packages: Ecosystem as osv-scanner names it (PyPI, npm, Packagist,
            crates.io, Go, RubyGems) to package name as gate.package_name()
            normalises it, to version, to the SPDX expression its registry
            declares. The version `*` holds the licence every release shares;
            a release whose licence differs carries its own key.

    Returns:
        The file_digest() of the written index, for db.write_manifest().
    """
    return written(root, (json.dumps({"format": FORMAT, "packages": packages}, sort_keys=True) + "\n").encode("utf-8"))


def written(root: Path, data: bytes) -> str:
    path = root / LICENSE_DIR / LICENSE_INDEX
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return file_digest(path)


def carried(root: Path):
    """
    Args:
        root: Bundle directory an update without --licenses replaces.

    Returns:
        A function for db.update() that writes the bundle's licence index
        unchanged into the staging directory and returns its file_digest(),
        so the new manifest keeps the old digest; None when root holds no
        index. Licence data never ages, so a refresh keeps it.

    Raises:
        QualityError: As verified_index().
    """
    data = verified_index(root)
    if data is None:
        return None
    return lambda work: written(work, data)


def read_index(root: Path) -> dict | None:
    """
    Args:
        root: Bundle directory.

    Returns:
        The `packages` map of write_index(), verified against the manifest's
        licenses digest; None when root holds no bundle or the bundle no
        index. Licence data never ages, so a bundle of any date serves it and
        a scan of staged changes still needs no bundle.

    Raises:
        QualityError: As verified_index(), or the index holds no packages map.
    """
    data = verified_index(root)
    if data is None:
        return None
    try:
        packages = json.loads(data)["packages"]
    except (ValueError, LookupError, TypeError):
        raise unreadable(root) from None
    if not isinstance(packages, dict):
        raise unreadable(root)
    return packages


def verified_index(root: Path) -> bytes | None:
    """
    Args:
        root: Bundle directory.

    Returns:
        The licence index file, matched against the manifest's licenses
        digest; None when root holds no bundle or the bundle no index.

    Raises:
        QualityError: The bundle is a link, or its index is no regular file
            or does not match the digest.
    """
    if root.is_symlink():
        raise QualityError(f"vulnerability database at {root} is a link: point --db at the directory itself")
    if not (root / MANIFEST).is_file():
        return None
    root = root.resolve()
    with locked_manifest(root) as handle:
        expected = read_manifest(handle, root).get(LICENSE_KEY)
        data = None if expected is None else index_bytes(root / LICENSE_DIR / LICENSE_INDEX, root)
    if data is None:
        return None
    if f"sha256:{hashlib.sha256(data).hexdigest()}" != expected:
        raise QualityError(f"licence index at {root} does not match its digest: {REBUILD_HINT}")
    return data


def index_bytes(path: Path, root: Path) -> bytes:
    try:
        regular = stat.S_ISREG(os.lstat(path).st_mode)
        data = path.read_bytes() if regular else None
    except OSError:
        raise unreadable(root) from None
    if data is None:
        raise unreadable(root)
    return data


def source(option: str | None, environ: dict, repository: str):
    """
    Args:
        option: The --db value, or None for the default location.
        environ: The caller's environment.
        repository: Root of the checked repository.

    Returns:
        A function without arguments that runs found_index() on its first
        call and returns the same result on every later one.
    """
    return functools.cache(lambda: found_index(option, environ, repository))


def found_index(option: str | None, environ: dict, repository: str) -> dict | None:
    """
    Args:
        option: The --db value, or None for the default location.
        environ: The caller's environment.
        repository: Root of the checked repository.

    Returns:
        read_index() of the bundle there or, while the default location does
        not exist, of the legacy bundle. Only the index is read and verified:
        copying the legacy bundle and hashing its databases is left to a
        check that opens them.

    Raises:
        QualityError: As refuse_checked() and read_index().
    """
    refuse_checked(option, environ, repository)
    root = location(option, environ)
    old = None if option else uncopied(root, environ)
    return read_index(old or root)


def entry(mapping, key: str):
    return mapping.get(key) if isinstance(mapping, dict) else None


def license_of(packages: dict | None, ecosystem: str, name: str, version: str) -> str | None:
    """
    Args:
        packages: The read_index() map, or None.
        ecosystem: Ecosystem as osv-scanner names it.
        name: Package name as gate.package_name() normalises it.
        version: Exact version, or empty for a range.

    Returns:
        The SPDX expression of that release, else the one every release
        shares, else None.
    """
    versions = entry(entry(packages, ecosystem), name)
    found = entry(versions, version) if version else None
    if not isinstance(found, str):
        found = entry(versions, LATEST)
    return found if isinstance(found, str) and found else None
