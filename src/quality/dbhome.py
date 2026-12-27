import json
import os
import shutil
import sys
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from quality import QualityError, db
from quality.agent.scratch import writable
from quality.dbswap import staging


def location(option: str | None, environ: dict) -> Path:
    """
    Args:
        option: The --db value, or None.
        environ: The caller's environment.

    Returns:
        The bundle directory: --db, else $XDG_STATE_HOME/quality/db.

    Raises:
        QualityError: Neither --db, an absolute XDG_STATE_HOME nor an absolute HOME is given.
    """
    if option:
        return Path(option).absolute()
    state = environ.get("XDG_STATE_HOME", "")
    if os.path.isabs(state):
        return Path(state) / "quality" / "db"
    home = environ.get("HOME", "")
    if not os.path.isabs(home):
        raise QualityError("environment is missing key 'XDG_STATE_HOME' and --db is not given")
    return Path(home) / ".local" / "state" / "quality" / "db"


def cache_home(environ: dict) -> Path | None:
    """
    Args:
        environ: The caller's environment.

    Returns:
        quality's folder below the user's cache, $XDG_CACHE_HOME/quality, or
        None when neither an absolute XDG_CACHE_HOME nor an absolute HOME is
        given.
    """
    cache = environ.get("XDG_CACHE_HOME", "")
    if os.path.isabs(cache):
        return Path(cache) / "quality"
    home = environ.get("HOME", "")
    if os.path.isabs(home):
        return Path(home) / ".cache" / "quality"
    return None


def legacy_location(environ: dict) -> Path | None:
    """
    Args:
        environ: The caller's environment.

    Returns:
        Where releases before the move to the state directory kept the bundle,
        db in cache_home(), or None without one.
    """
    home = cache_home(environ)
    return None if home is None else home / "db"


def within(folder: Path, repository: str) -> bool:
    """
    Args:
        folder: An absolute path.
        repository: Root of the checked repository.

    Returns:
        Whether the way to the folder leads through the repository, by name
        or by a link.
    """
    root = os.path.realpath(repository)
    return any(Path(os.path.realpath(part)).is_relative_to(root) for part in (folder, *folder.parents))


def refuse_checked(option: str | None, environ: dict, repository: str) -> None:
    """
    Args:
        option: The --db value, or None. A folder the caller names itself is
            taken as it is.
        environ: The caller's environment.
        repository: Root of the checked repository.

    Raises:
        QualityError: As location(), and when the bundle a check would read
            lies in the repository it judges.
    """
    if option:
        return
    root = location(None, environ)
    old = uncopied(root, environ)
    folder = root if old is None or not old.exists() else old
    if within(root, repository) or within(folder, repository):
        raise QualityError(f"the vulnerability database at {folder} lies in the checked repository; point XDG_STATE_HOME outside of it or name the folder with --db")


def intact(root: Path) -> bool:
    """
    Args:
        root: Bundle directory.

    Returns:
        True when its manifest has the known format and its content matches
        the manifest digest.
    """
    try:
        document = json.loads((root / db.MANIFEST).read_bytes())
        return isinstance(document, dict) and document.get("format") == db.FORMAT and db.tree_digest(root) == document.get("digest")
    except (OSError, ValueError, QualityError):
        return False


def uncopied(root: Path, environ: dict) -> Path | None:
    """
    Args:
        root: The default bundle directory, $XDG_STATE_HOME/quality/db.
        environ: The caller's environment.

    Returns:
        legacy_location() while root does not exist, unverified and maybe
        missing; None once root exists and where the legacy one is a link.
    """
    old = legacy_location(environ)
    if old is None or old == root or root.exists() or root.is_symlink() or old.is_symlink():
        return None
    return old


def migrate_legacy(root: Path, environ: dict) -> None:
    """
    Args:
        root: The default bundle directory, $XDG_STATE_HOME/quality/db.
        environ: The caller's environment.

    Raises:
        QualityError: The state directory is a link, belongs to another user
            or is writable by others.
    """
    old = uncopied(root, environ)
    if old is None or not intact(old):
        return
    try:
        db.guard_cache(root.parent)
        copy_legacy(old, root)
    except OSError:
        return


def copy_legacy(old: Path, root: Path) -> None:
    """
    Args:
        old: The valid legacy bundle, which older releases go on reading and
            therefore stays where it is.
        root: The default bundle directory, which does not exist yet.
    """
    with staging(root) as folder:
        copy = folder / root.name
        shutil.copytree(old, copy, symlinks=True)
        writable(copy, None)
        if intact(copy):
            copy.rename(root)


def bundle_root(option: str | None, environ: dict) -> Path:
    """
    Args:
        option: The --db value, or None.
        environ: The caller's environment.

    Returns:
        location(), after a valid bundle at the legacy cache location was
        copied to a missing default location, once. A copy that cannot be
        written leaves the default location missing. --db never migrates.

    Raises:
        QualityError: As location() and migrate_legacy().
    """
    root = location(option, environ)
    if not option:
        migrate_legacy(root, environ)
    return root


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def open_healed(root: Path, max_age_days: int, clock: Callable, heal: Callable | None) -> db.Bundle:
    """
    Args:
        root: Bundle directory.
        max_age_days: Age from limits.yml after which the bundle is refused.
        clock: Function without arguments that returns the UTC time, read
            again after heal(), whose bundle is dated later than the check.
        heal: Function without arguments that runs the database update, or
            None to refuse a missing bundle as db.open_bundle() does.

    Returns:
        The bundle db.open_bundle() returns; a missing one is fetched once by
        heal() and opened again, also when heal() failed because a parallel
        check fetched it first. A corrupt, stale or foreign bundle is never
        healed.

    Raises:
        QualityError: As db.open_bundle(); when heal() fails and the bundle is
            still missing, the missing-bundle message with the failure appended.
    """
    try:
        return db.open_bundle(root, max_age_days, clock())
    except db.MissingBundle as missing:
        if heal is None:
            raise
        sys.stderr.write(f"quality: no vulnerability database at {root}, running `quality db update` now\n")
        try:
            heal()
        except (QualityError, OSError) as failure:
            try:
                return db.open_bundle(root, max_age_days, clock())
            except db.MissingBundle:
                raise QualityError(f"{missing} (automatic update failed: {failure})") from None
    return db.open_bundle(root, max_age_days, clock())
