import fcntl
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import urllib.request
import zipfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from quality import QualityError
from quality.process import run
from quality.ruledata import RuleData, require

MANIFEST = "manifest.json"
FORMAT = 1
TRIVY_DIR = "trivy"
OSV_DIR = "osv"
LICENSE_DIR = "licenses"
LICENSE_INDEX = "index.json"
LICENSE_KEY = "licenses"
CONTENT_DIRS = (TRIVY_DIR, OSV_DIR, LICENSE_DIR)
TRIVY_DATABASES = (
    ("db_repository", "--download-db-only", "--db-repository"),
    ("java_db_repository", "--download-java-db-only", "--java-db-repository"),
)
TIMESTAMP = "%Y-%m-%dT%H:%M:%SZ"
UPDATE_HINT = "run `quality db update`"
COPY_CHUNK = 1 << 20
BUNDLE_MODE = 0o755
CACHE_MODE = 0o700
SHARED_WRITE = stat.S_IWGRP | stat.S_IWOTH
NETWORK_VARIABLES = (
    "HTTPS_PROXY",
    "https_proxy",
    "HTTP_PROXY",
    "http_proxy",
    "ALL_PROXY",
    "all_proxy",
    "NO_PROXY",
    "no_proxy",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "NIX_SSL_CERT_FILE",
)
ERROR_TAIL_LINES = 20
CREDENTIAL_PATTERNS = (
    (re.compile(r"(?i)\b(bearer|basic)\s+[^\s,;\"']+"), r"\1 ***"),
    (re.compile(r"(?i)([\w-]*(?:token|password|passwd|secret|api[_-]?key)[\w-]*\s*[=:]\s*)[^\s&,;\"']+"), r"\1***"),
    (re.compile(r"://[^/\s@]+@"), "://***@"),
)


@dataclass(frozen=True)
class Bundle:
    """
    Args:
        root: Bundle directory.
        date: Fetch time from the manifest.
        digest: Content digest from the manifest, verified when opened.
        handle: The manifest, open and shared-locked while the check runs;
            None for a bundle update() returns.
    """

    root: Path
    date: datetime
    digest: str
    handle: object

    def note(self) -> str:
        return f"vulnerability database: {self.date.strftime(TIMESTAMP)} {self.digest}"

    def trivy_cache(self) -> Path:
        return self.root / TRIVY_DIR

    def osv_cache(self) -> Path:
        return self.root / OSV_DIR


def location(option: str | None, environ: dict) -> Path:
    """
    Args:
        option: The --db value, or None.
        environ: The caller's environment.

    Returns:
        The bundle directory: --db, else $XDG_CACHE_HOME/quality/db.

    Raises:
        QualityError: Neither --db, an absolute XDG_CACHE_HOME nor an absolute HOME is given.
    """
    if option:
        return Path(option).absolute()
    cache = environ.get("XDG_CACHE_HOME", "")
    if os.path.isabs(cache):
        return Path(cache) / "quality" / "db"
    home = environ.get("HOME", "")
    if not os.path.isabs(home):
        raise QualityError("environment is missing key 'XDG_CACHE_HOME' and --db is not given")
    return Path(home) / ".cache" / "quality" / "db"


def write_manifest(root: Path, date: datetime, digest: str, licenses: str | None = None) -> None:
    """
    Args:
        root: Bundle directory.
        date: Fetch time.
        digest: tree_digest() of the content directories.
        licenses: file_digest() of LICENSE_DIR/LICENSE_INDEX, or None for a
            bundle without licence data.
    """
    document = {"format": FORMAT, "date": date.strftime(TIMESTAMP), "digest": digest}
    if licenses is not None:
        document[LICENSE_KEY] = f"sha256:{licenses}"
    (root / MANIFEST).write_text(json.dumps(document, indent=2, sort_keys=True) + "\n")


def unreadable(root: Path) -> QualityError:
    return QualityError(f"vulnerability database at {root} is unreadable: {UPDATE_HINT}")


def locked_manifest(root: Path):
    """
    Args:
        root: Bundle directory.

    Returns:
        The manifest file, open and shared-locked, still the one at root.

    Raises:
        QualityError: The manifest is missing, unreadable, or was replaced
            between opening and locking it.
    """
    path = root / MANIFEST
    try:
        handle = path.open("rb")
    except (FileNotFoundError, NotADirectoryError):
        raise QualityError(f"no vulnerability database at {root}: {UPDATE_HINT}") from None
    except OSError:
        raise unreadable(root) from None
    fcntl.flock(handle, fcntl.LOCK_SH)
    opened = os.fstat(handle.fileno())
    try:
        current = path.stat()
    except OSError:
        current = None
    if current is None or (current.st_dev, current.st_ino) != (opened.st_dev, opened.st_ino):
        handle.close()
        raise QualityError(f"vulnerability database at {root} was replaced while opening it: run the check again")
    return handle


def read_manifest(handle, root: Path) -> dict:
    try:
        document = json.loads(handle.read())
    except (OSError, ValueError):
        raise unreadable(root) from None
    if not isinstance(document, dict) or document.get("format") != FORMAT:
        raise QualityError(f"vulnerability database at {root} has another format: {UPDATE_HINT}")
    return document


def checked_bundle(root: Path, handle, max_age_days: int, now: datetime) -> Bundle:
    document = read_manifest(handle, root)
    try:
        date = datetime.strptime(document["date"], TIMESTAMP).replace(tzinfo=timezone.utc)
        digest = document["digest"]
    except (KeyError, TypeError, ValueError):
        raise unreadable(root) from None
    if date > now:
        raise QualityError(
            f"vulnerability database at {root} is dated {document['date']}, in the future: {UPDATE_HINT}"
        )
    if now - date > timedelta(days=max_age_days):
        raise QualityError(
            f"vulnerability database from {document['date']} is older than "
            f"{max_age_days} days: {UPDATE_HINT}"
        )
    try:
        actual = tree_digest(root)
    except OSError:
        raise unreadable(root) from None
    if actual != digest:
        raise QualityError(f"vulnerability database at {root} does not match its digest: {UPDATE_HINT}")
    return Bundle(root, date, digest, handle)


def open_bundle(root: Path, max_age_days: int, now: datetime) -> Bundle:
    """
    Args:
        root: Bundle directory.
        max_age_days: Age from limits.yml after which the bundle is refused.
        now: Current UTC time.

    Returns:
        The bundle, its content verified against the manifest digest and
        locked until the process ends. Its root is resolved once, before the
        digest.

    Raises:
        QualityError: The bundle is missing, a link, unreadable, dated in the
            future, older than the limit, or its content does not match its digest.
    """
    if root.is_symlink():
        raise QualityError(
            f"vulnerability database at {root} is a link, which can be retargeted after the digest: "
            "point --db at the directory itself"
        )
    root = root.resolve()
    handle = locked_manifest(root)
    try:
        return checked_bundle(root, handle, max_age_days, now)
    except QualityError:
        handle.close()
        raise


def warn_if_aging(bundle: Bundle, warn_age_days: int, max_age_days: int, now: datetime) -> None:
    """
    Args:
        bundle: The opened bundle.
        warn_age_days: Age from limits.yml after which stderr gets a warning.
        max_age_days: Age from limits.yml after which the bundle is refused.
        now: Current UTC time.
    """
    if now - bundle.date > timedelta(days=warn_age_days):
        expires = (bundle.date + timedelta(days=max_age_days)).strftime(TIMESTAMP)
        sys.stderr.write(
            f"quality: warning: vulnerability database from {bundle.date.strftime(TIMESTAMP)} "
            f"expires on {expires}: {UPDATE_HINT}\n"
        )


def file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(COPY_CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


def content_files(root: Path) -> list:
    """
    Args:
        root: Bundle directory.

    Returns:
        Every file below the content directories, sorted.

    Raises:
        QualityError: An entry anywhere in the bundle is a symbolic link or
            neither a directory nor a regular file.
    """
    files = []
    for directory, folders, names in os.walk(root):
        for name in [*folders, *names]:
            path = Path(directory) / name
            mode = os.lstat(path).st_mode
            if not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
                raise QualityError(
                    f"vulnerability database at {root} holds {path.relative_to(root).as_posix()}, "
                    f"which is no regular file: {UPDATE_HINT}"
                )
        files += [Path(directory) / name for name in names]
    content = [root / name for name in CONTENT_DIRS]
    return sorted(path for path in files if any(path.is_relative_to(top) for top in content))


def tree_digest(root: Path) -> str:
    """
    Args:
        root: Bundle directory.

    Returns:
        One sha256 over the path and content digest of every file below the
        content directories.

    Raises:
        QualityError: The bundle holds a link or a special file.
    """
    outer = hashlib.sha256()
    for path in content_files(root):
        outer.update(f"{file_digest(path)}  {path.relative_to(root).as_posix()}\n".encode())
    return f"sha256:{outer.hexdigest()}"


def network_variables(environ: dict) -> dict:
    """
    Args:
        environ: The caller's environment.

    Returns:
        Only its proxy and certificate variables, the one part of it a fetch may see.
    """
    return {name: environ[name] for name in NETWORK_VARIABLES if name in environ}


def network_env(path_value: str, home: Path, environ: dict) -> dict:
    passed = network_variables(environ)
    return {
        "PATH": path_value,
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home),
        "XDG_CACHE_HOME": str(home),
        "TMPDIR": str(home),
        "LC_ALL": "C.UTF-8",
        **passed,
    }


def fetch_trivy(work: Path, data: RuleData, path_value: str, environ: dict) -> None:
    settings = data.tool("trivy")
    binary = shutil.which("trivy", path=path_value)
    if binary is None:
        raise QualityError("missing tool: trivy")
    timeout = require(settings, "update_timeout", "tools.yml trivy")
    home = work / "home"
    home.mkdir()
    for key, only, option in TRIVY_DATABASES:
        repository = require(settings, key, "tools.yml trivy")
        argv = [
            binary,
            "image",
            only,
            "--cache-dir",
            str(work / TRIVY_DIR),
            option,
            repository,
            "--timeout",
            f"{timeout}s",
            "--no-progress",
            "--quiet",
            "--disable-telemetry",
            "--skip-version-check",
        ]
        result = run(argv, str(work), network_env(path_value, home, environ), timeout)
        if result.code != 0:
            said = masked_tail(result.stderr)
            reason = f": {said}" if said else ""
            raise QualityError(f"trivy could not fetch {repository} (exit {result.code}){reason}")
    shutil.rmtree(home)


def masked_tail(stream: bytes) -> str:
    """
    Args:
        stream: A tool's captured error output.

    Returns:
        Its last ERROR_TAIL_LINES non-blank lines, whitespace collapsed and
        joined by " | ", with every credential-like value replaced by ***.
    """
    lines = [" ".join(line.split()) for line in stream.decode("utf-8", "replace").splitlines() if line.strip()]
    text = " | ".join(lines[-ERROR_TAIL_LINES:])
    for pattern, replacement in CREDENTIAL_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def download(url: str, destination: Path, timeout: int) -> None:
    if not url.startswith("https://"):
        raise QualityError(f"rule data: osv-scanner offline_url must use https, not {url}")
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            with destination.open("wb") as stream:
                shutil.copyfileobj(response, stream, COPY_CHUNK)
    except OSError as error:
        raise QualityError(f"could not fetch {url}: {type(error).__name__}") from None
    if not zipfile.is_zipfile(destination):
        raise QualityError(f"{url} did not return a zip archive")


def fetch_osv(work: Path, data: RuleData) -> None:
    settings = data.tool("osv-scanner")
    url = require(settings, "offline_url", "tools.yml osv-scanner")
    layout = require(settings, "offline_path", "tools.yml osv-scanner")
    timeout = require(settings, "update_timeout", "tools.yml osv-scanner")
    for ecosystem in require(settings, "ecosystems", "tools.yml osv-scanner"):
        destination = work / OSV_DIR / layout.format(ecosystem=ecosystem)
        destination.parent.mkdir(parents=True, exist_ok=True)
        download(url.format(ecosystem=ecosystem), destination, timeout)


def guard_cache(directory: Path) -> None:
    """
    Args:
        directory: Cache directory that holds the default bundle location.

    Raises:
        QualityError: It is a link, belongs to another user, or others may write to it.
    """
    directory.mkdir(mode=CACHE_MODE, parents=True, exist_ok=True)
    info = os.lstat(directory)
    if stat.S_ISLNK(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & SHARED_WRITE:
        raise QualityError(
            f"cache directory {directory} is a link, belongs to another user or is writable by others: "
            "remove it or point --db at a directory only you can write"
        )


def refuse_foreign(root: Path) -> None:
    if root.is_symlink() or (root.exists() and not root.is_dir()):
        raise QualityError(f"{root} is not a directory, refusing to replace it")
    if root.is_dir() and any(root.iterdir()) and not (root / MANIFEST).is_file():
        raise QualityError(f"{root} holds no vulnerability database, refusing to replace it")


def exclusive_manifest(root: Path):
    """
    Args:
        root: Bundle directory about to be replaced.

    Returns:
        Its manifest, open and exclusively locked.

    Raises:
        QualityError: A running check holds the bundle open.
    """
    handle = (root / MANIFEST).open("rb")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        raise QualityError(
            f"vulnerability database at {root} is in use by a running check: {UPDATE_HINT} when it ends"
        ) from None
    return handle


def replace_bundle(work: Path, root: Path) -> None:
    if not (root / MANIFEST).is_file():
        retire(work, root)
        return
    with exclusive_manifest(root):
        retire(work, root)


def retire(work: Path, root: Path) -> None:
    if not root.exists():
        work.rename(root)
        return
    retired = root.with_name(f"{work.name}.retired")
    root.rename(retired)
    if retired.is_symlink() or not retired.is_dir():
        raise QualityError(f"{root} turned into a link or file during the update, left it at {retired}")
    work.rename(root)
    for directory in [retired, *(path for path in retired.rglob("*") if path.is_dir() and not path.is_symlink())]:
        directory.chmod(directory.stat().st_mode | stat.S_IWUSR)
    shutil.rmtree(retired)


def update(root: Path, data: RuleData, path_value: str, environ: dict, licenses=None) -> Bundle:
    """
    Args:
        root: Bundle directory to create or replace.
        data: Rule data naming the trivy repository and the osv-scanner ecosystems.
        path_value: Validated PATH the tools are resolved from.
        environ: The caller's environment; only proxy and certificate variables pass.
        licenses: Function that writes the licence index into the staging
            directory it is given and returns the index's file_digest(), or
            None for a bundle without licence index.

    Returns:
        The new bundle. The old one stays in place until the new one is complete.

    Raises:
        QualityError: A fetch failed, root holds something else, or its
            directory is not writable, as in a read-only container whose
            mount point is root itself.
    """
    refuse_foreign(root)
    try:
        root.parent.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix=f".{root.name}.", dir=root.parent))
    except OSError as error:
        raise QualityError(
            f"cannot stage the update next to {root} ({error.strerror}), since only a rename "
            "in the same directory swaps it whole: point --db at a directory inside a writable one"
        ) from None
    try:
        work.chmod(BUNDLE_MODE)
        fetch_trivy(work, data, path_value, environ)
        fetch_osv(work, data)
        index_digest = None if licenses is None else licenses(work)
        date = datetime.now(timezone.utc).replace(microsecond=0)
        digest = tree_digest(work)
        write_manifest(work, date, digest, index_digest)
        replace_bundle(work, root)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return Bundle(root, date, digest, None)
