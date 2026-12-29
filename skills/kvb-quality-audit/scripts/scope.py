import os
import re
import shlex
import stat
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path

from quality.agent import diff
from quality.agent.diff import QUIET, SEEN, DiffError, own_env, quiet, resolved
from quality.environment import with_overrides
from quality.repo import OFFLINE

TAGS = "v[0-9]*.[0-9]*.[0-9]*"
RELEASE = re.compile(r"v[0-9]+\.[0-9]+\.[0-9]+")
MOVE_FIELDS = 3
CHANGE_FIELDS = 2
SETTING_FIELDS = 2
NOT_IGNORED = 1
POINTERS = frozenset({"120000", "160000"})
UNSCANNED = "NOT-COVERED"
SHARED_WRITE = 0o022
PRIVATE = 0o700
WRITTEN = 0o600


STORE = "GIT_OBJECT_DIRECTORY"
ALTERNATES = "GIT_ALTERNATE_OBJECT_DIRECTORIES"
OBJECTS: dict[str, str] = {}
PATTERNS = {f"GIT_{kind}_PATHSPECS": "0" for kind in ("LITERAL", "GLOB", "NOGLOB", "ICASE")}
GIT_ENV = {"GIT_NO_REPLACE_OBJECTS": "1", "GIT_CONFIG_NOSYSTEM": "1", **PATTERNS, **OFFLINE}
SIGNATURE_TRUST = r"^gpg\.([a-z0-9]+\.)?(program|allowedsignersfile|revocationfile|mintrustlevel)$"
OWN_CONFIG = frozenset({"local", "worktree"})


class Usage(Exception):
    pass


class Unreadable(Usage):
    pass


def audit_env() -> dict:
    """
    Returns:
        GIT_ENV and SEEN over the caller's environment, so no replace ref and
        no commit graph of the clone and no system config steers what the
        audit reads, and git fetches nothing a partial clone left out; with
        OBJECTS over it, once genuine() filled its store.
    """
    return with_overrides({**own_env(), **GIT_ENV, **OBJECTS}, SEEN)


def ran(root: Path, *args: str, **options) -> subprocess.CompletedProcess:
    """
    Args:
        root: The repository.
        args: The git command and its arguments.
        options: As quiet() of quality.agent.diff takes them.

    Returns:
        What quiet() gives with audit_env().
    """
    try:
        return quiet(root, args, audit_env(), **options)
    except DiffError as error:
        raise Usage(str(error)) from None


def git(root: Path, *args: str) -> str:
    """
    Raises:
        Usage: git exits non-zero.
        Unreadable: What it prints, such as the name of a file, is no UTF-8.
    """
    try:
        result = ran(root, *args, text=True)
    except UnicodeDecodeError:
        raise Unreadable(f"git {args[0]} names or holds something that is no UTF-8") from None
    if result.returncode != 0:
        raise Usage(f"git {' '.join(args)} exited {result.returncode}: {result.stderr.strip()}")
    return result.stdout


def agent_git(root: Path) -> dict:
    """
    Args:
        root: The repository.

    Returns:
        The two git calls an audit agent may use in it, by the path of the
        git that resolved() names, and the variables both run with.
    """
    path, program = resolved(root)
    return {
        "env": with_overrides({"PATH": path, "GIT_CONFIG_COUNT": "0", "GIT_OPTIONAL_LOCKS": "0", **GIT_ENV, **OBJECTS}, [*QUIET, *SEEN]),
        "diff": [program, "--no-pager", "diff", "--no-ext-diff", "--no-textconv", "--submodule=short", "--ignore-submodules=none"],
        "blob": [program, "--no-pager", "cat-file", "blob"],
    }


def blob(root: Path, commit: str, path: str) -> bytes:
    """
    Returns:
        The bytes of path at commit, undecoded.
    """
    result = ran(root, "cat-file", "blob", f"{commit}:{path}")
    if result.returncode != 0:
        raise Usage(f"git cat-file blob {commit}:{path} exited {result.returncode}")
    return result.stdout


def toplevel(repo: str) -> Path:
    try:
        return diff.toplevel(Path(repo), git(Path(repo), "rev-parse", "--show-toplevel"))
    except diff.DiffError as error:
        raise Usage(str(error)) from None


def shell_word(text: str) -> str:
    """
    Args:
        text: One argument of a command line shown to the operator, such as a file name.

    Returns:
        One printable bash word that bash expands back to the bytes of text:
        shlex quoting for printable text, else ANSI-C quoting with each
        non-printable character, quote and backslash as its file system
        bytes in \\xHH form, independent of the locale.
    """
    if text.isprintable():
        return shlex.quote(text)
    return "$'" + "".join(
        char if char.isprintable() and char not in "'\\" else "".join(f"\\x{byte:02x}" for byte in os.fsencode(char))
        for char in text
    ) + "'"


def maps_root(uid_map: str) -> bool:
    """
    Args:
        uid_map: The text of /proc/self/uid_map.

    Returns:
        True when a range of the map covers uid 0 inside the namespace.
    """
    for row in uid_map.splitlines():
        inside, _, count = (int(field) for field in row.split())
        if inside <= 0 < inside + count:
            return True
    return False


def overflow() -> int | None:
    """
    Returns:
        The overflow uid in a user namespace that maps no root, None
        elsewhere: there root's and every other user's directories show up as
        that uid, so it never proves who owns a directory.
    """
    try:
        if maps_root(Path("/proc/self/uid_map").read_text(encoding="utf-8")):
            return None
        return int(Path("/proc/sys/kernel/overflowuid").read_text(encoding="utf-8"))
    except OSError:
        return None


def foreign(status: os.stat_result, unmapped: int | None) -> bool:
    """
    Args:
        status: The stat of a directory above --out.
        unmapped: The overflow uid of a namespace without root, else None.

    Returns:
        True when another user can change the directory: it belongs to
        neither root nor the caller, or others can write it without the
        sticky bit; an unmapped owner counts only for a directory nobody but
        its owner can write, sticky or not.
    """
    writable = status.st_mode & SHARED_WRITE
    if unmapped is not None and status.st_uid == unmapped:
        return bool(writable)
    shared = writable and not status.st_mode & stat.S_ISVTX
    return status.st_uid not in {0, os.getuid()} or bool(shared)


def unlinked(path: Path) -> None:
    """
    Args:
        path: The --out value made absolute, never resolved.

    Raises:
        Usage when the path or a directory on the way to it is a symbolic
        link: the link may point elsewhere by the time attest resolves it
        again, so prepare and attest would read different directories.
    """
    walked = Path(path.anchor)
    for part in path.parts[1:]:
        walked = walked / part
        try:
            status = walked.lstat()
        except OSError:
            return
        if stat.S_ISLNK(status.st_mode):
            raise Usage(f"--out {path} passes the symbolic link {walked}: name the directory itself")


def output_dir(root: Path, out: str) -> Path:
    """
    Args:
        root: The target's work tree.
        out: The --out value.

    Returns:
        The directory, created private when missing. Neither --out nor a
        directory on its way may be a symbolic link, a path inside the tree
        must be ignored by git, the directory must belong to the caller and
        be writable by no one else, and no directory above it may be
        foreign(), so no other user can swap it once checked.
    """
    unlinked(Path(out).absolute())
    folder = Path(out).resolve()
    if folder.is_relative_to(root):
        ignored = ran(root, "check-ignore", "-q", "--", str(folder), text=True)
        if ignored.returncode not in {0, NOT_IGNORED}:
            raise Usage(f"git check-ignore exited {ignored.returncode}: {ignored.stderr.strip()}")
        if ignored.returncode == NOT_IGNORED:
            raise Usage(f"--out {folder} lies in the tracked tree: use a git-ignored directory or one under your home")
    folder.mkdir(mode=PRIVATE, parents=True, exist_ok=True)
    unmapped = overflow()
    for ancestor in folder.parents:
        if foreign(ancestor.stat(), unmapped):
            raise Usage(f"--out {folder} lies under {ancestor}, which another user can change")
    owned(folder, folder.lstat())
    return folder


def owned(folder: Path, status: os.stat_result) -> None:
    if not stat.S_ISDIR(status.st_mode) or status.st_uid != os.getuid() or status.st_mode & SHARED_WRITE:
        raise Usage(f"--out {folder} must be a directory of yours, writable by no one else and no symbolic link")


def single(path: Path, status: os.stat_result) -> None:
    if not stat.S_ISREG(status.st_mode) or status.st_nlink != 1:
        raise Usage(f"{path} must be a regular file with one link: a hard link would carry the write elsewhere")


@contextmanager
def held(folder: Path, above: int | None) -> Iterator[int]:
    """
    Args:
        folder: A directory output_dir() returned, or one inside it.
        above: Descriptor of the directory it lies in, or None to open it by
            its path.

    Returns:
        A descriptor of the directory for the time of the block.

    Raises:
        Usage when the directory turned into a symbolic link or changed hands
        since output_dir() checked it.
    """
    try:
        directory = os.open(folder if above is None else folder.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=above)
    except OSError as error:
        raise Usage(f"--out {folder} changed since it was checked ({error.strerror})") from None
    try:
        owned(folder, os.fstat(directory))
        yield directory
    finally:
        os.close(directory)


def put(folder: Path, name: str, text: str) -> None:
    with held(folder, None) as directory:
        put_at(directory, folder, name, text)


def put_at(directory: int, folder: Path, name: str, text: str) -> None:
    """
    Args:
        directory: Descriptor held() gave for the folder.
        folder: Its path, for messages.
        name: The file name inside it.
        text: The content.

    Raises:
        Usage when the file is no regular file or has a second hard link. The
        write goes through the descriptor of the checked directory, never
        through its path again, into a new file beside it, which takes its
        place in one step: an interrupted write leaves the earlier one whole.
    """
    beside = f".{name}.{os.urandom(8).hex()}.new"
    try:
        with suppress(FileNotFoundError):
            single(folder / name, os.stat(name, dir_fd=directory, follow_symlinks=False))
        handle = os.open(beside, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, WRITTEN, dir_fd=directory)
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(text)
                stream.flush()
                os.fsync(handle)
            os.replace(beside, name, src_dir_fd=directory, dst_dir_fd=directory)
        finally:
            with suppress(FileNotFoundError):
                os.unlink(beside, dir_fd=directory)
    except OSError as error:
        raise Usage(f"{folder / name} cannot be written without following a link ({error.strerror})") from None


def beside(setting: str) -> bool:
    """
    Args:
        setting: A SIGNATURE_TRUST key and its value as written, as git
            config --null prints them.

    Returns:
        True when git may look the value up inside the repository it runs in:
        a file neither absolute nor below a home, or a program by a relative
        path, where not every git reads `~` as a home.
    """
    key, _, value = setting.partition("\n")
    if key.endswith("file"):
        return not value.startswith(("/", "~"))
    return "/" in value and not value.startswith("/")


def own_trust(root: Path) -> None:
    """
    Raises:
        Usage: The repository itself says how a signature is checked or whose
            counts: by its own config, or since the caller's names a relative
            path, which git looks up in the repository.
    """
    trust = ran(root, "config", "--null", "--show-scope", "--get-regexp", SIGNATURE_TRUST, text=True)
    if trust.returncode not in {0, 1}:
        raise Usage(f"git config exited {trust.returncode}: {trust.stderr.strip()}")
    for scope, setting in zip(*[iter(trust.stdout.split("\0"))] * SETTING_FIELDS):
        if scope in OWN_CONFIG or beside(setting):
            raise Usage("the repository would say how signatures are checked or whose count: keep gpg settings in your global config, with absolute paths, or pass --range <a>..<b>")


def signed(root: Path, tag: str, oid: str) -> bool:
    """
    Args:
        root: The repository.
        tag: The tag name its header must carry.
        oid: The tag object id, resolved once, so verification, header and
            the peeled commit all read the same object.

    Raises:
        Usage: As own_trust().
    """
    own_trust(root)
    if ran(root, "verify-tag", oid).returncode != 0:
        return False
    header = ran(root, "cat-file", "tag", oid)
    return header.returncode == 0 and b"\ntag " + tag.encode() + b"\n" in b"\n" + header.stdout.partition(b"\n\n")[0] + b"\n"


def release_start(root: Path) -> str:
    """
    Returns:
        The commit id, read from refs/tags/ so no same-named ref can
        shadow it, of the newest vX.Y.Z tag on the first-parent line of HEAD whose
        signature `git verify-tag` accepts: a tag on a merged side commit
        never moves the start past that commit, a prerelease, nightly or
        four-part tag never counts as a release, and neither does an
        unsigned or unverifiable tag, which anyone who can write the clone
        could set to shrink the range.
    """
    line = set(git(root, "rev-list", "--first-parent", "HEAD").split())
    for tag in git(root, "tag", "--merged", "HEAD", "--list", TAGS, "--sort=-v:refname").split():
        if not RELEASE.fullmatch(tag):
            continue
        oid = git(root, "rev-parse", f"refs/tags/{tag}").strip()
        commit = git(root, "rev-parse", f"{oid}^{{commit}}").strip()
        if commit in line and signed(root, tag, oid):
            return commit
    raise Usage("no vX.Y.Z tag that git verify-tag accepts lies on the first-parent line of HEAD: pass --range <a>..<b>")


def resolved_range(root: Path, option: str | None) -> tuple[str, str]:
    """
    Returns:
        The range's start, a commit or a tree such as the empty tree of a
        first release, and its end, a commit; Usage for any other.
    """
    if option is None:
        start, end = release_start(root), "HEAD"
    else:
        start, separator, end = option.partition("..")
        if not separator or not start or not end or start.startswith("-") or end.startswith("-"):
            raise Usage(f"--range wants <a>..<b>, got {option!r}")
    git(root, "rev-parse", "--verify", "--quiet", f"{start}^{{tree}}")
    git(root, "rev-parse", "--verify", "--quiet", f"{end}^{{commit}}")
    return start, end


def pinned(root: Path, start: str, end: str) -> tuple[str, str]:
    """
    Args:
        root: The work tree.
        start: The range start of resolved_range().
        end: The range end of resolved_range().

    Returns:
        The tree id of start and the commit id of end, resolved once, so a
        ref that moves while the plan is derived cannot change its files.
    """
    tree = git(root, "rev-parse", "--verify", "--quiet", f"{start}^{{tree}}").strip()
    return tree, git(root, "rev-parse", "--verify", "--quiet", f"{end}^{{commit}}").strip()


def names(output: str) -> list[str]:
    return sorted(name for name in output.split("\0") if name)


def changed(root: Path, start: str, end: str) -> list[str]:
    """
    Returns:
        Every path the range adds, changes or deletes; a rename counts as the
        deletion of its source and the addition of its target, so neither
        side escapes the reviewed-path gate.
    """
    return names(git(root, "diff", "--name-only", "--no-renames", "--ignore-submodules=none", "-z", start, end))


def deleted(root: Path, start: str, end: str) -> list[str]:
    return names(git(root, "diff", "--name-only", "--no-renames", "--ignore-submodules=none", "--diff-filter=D", "-z", start, end))


def pointers(root: Path, start: str, end: str) -> dict[str, str]:
    """
    Returns:
        Every symbolic link and submodule the range adds or changes, moved
        ones too since a link may point elsewhere from its new place, with
        the id of the object it holds.
    """
    output = git(root, "diff", "--raw", "--no-abbrev", "--no-renames", "--ignore-submodules=none", "-z", start, end)
    rows = [(change.split(), name) for change, name in zip(*[iter(output.split("\0"))] * CHANGE_FIELDS)]
    return {name: change[3] for change, name in rows if change[1] in POINTERS}


def moved(root: Path, start: str, end: str) -> set[str]:
    """
    Returns:
        Every path that holds the bytes and the mode of a path the range
        deletes; a copy, an edit and a changed mode are none.
    """
    output = git(root, "diff", "--raw", "--find-renames=100%", "--ignore-submodules=none", "--diff-filter=R", "-z", start, end)
    rows = zip(*[iter(output.split("\0"))] * MOVE_FIELDS)
    return {target for modes, _source, target in rows if modes.removeprefix(":").split()[0] == modes.split()[1]}
