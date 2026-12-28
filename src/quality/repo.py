import os
import shutil
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path

from quality import QualityError
from quality.patch import parse_added_lines
from quality.process import kill_group, run, tracked

CONFIG_OVERRIDES = (
    ("core.fsmonitor", "false"),
    ("core.hooksPath", os.devnull),
    ("core.attributesFile", os.devnull),
    ("core.excludesFile", os.devnull),
    ("core.sshCommand", "false"),
    ("core.pager", "cat"),
    ("diff.external", ""),
    ("safe.bareRepository", "explicit"),
)
OFFLINE = {"GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": "none"}
PASSED_VARIABLES = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
)
STATUS_NAMES = {
    "A": "added",
    "M": "modified",
    "D": "deleted",
    "R": "renamed",
    "C": "copied",
    "T": "type",
}
ZERO_MODE = "000000"
COPY_CHUNK = 1 << 20
IGNORE_FILE = ".qualityignore.yml"
NOCHECK_FILE = ".nocheck"


@dataclass(frozen=True)
class Entry:
    mode: str
    oid: str
    path: str


@dataclass(frozen=True)
class Change:
    status: str
    path: str
    old_path: str
    mode: str
    oid: str
    old_oid: str


def hardened_env(path_value: str, inherited: dict, trusted: Path | None) -> dict:
    """
    Args:
        path_value: Validated PATH.
        inherited: The caller's environment; only PASSED_VARIABLES survive it.
        trusted: The one work tree git may open although another user owns
            it, or None for none.

    Returns:
        The only environment git ever sees. It overrides repository config
        able to run commands.
    """
    overrides = list(CONFIG_OVERRIDES)
    if trusted is not None:
        overrides.append(("safe.directory", str(trusted)))
    env = {
        "PATH": path_value,
        "HOME": os.devnull,
        "LC_ALL": "C.UTF-8",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_NO_REPLACE_OBJECTS": "1",
        **OFFLINE,
        "GIT_PAGER": "cat",
        "GIT_CONFIG_COUNT": str(len(overrides)),
    }
    for index, (key, value) in enumerate(overrides):
        env[f"GIT_CONFIG_KEY_{index}"] = key
        env[f"GIT_CONFIG_VALUE_{index}"] = value
    for name in PASSED_VARIABLES:
        if name in inherited:
            env[name] = inherited[name]
    return env


def parse_raw_diff(raw: bytes) -> list:
    """
    Args:
        raw: `git diff-* --raw -z` output, NUL-separated with one or two paths per record.

    Returns:
        Change records. `path` is the new path, or the old one when deleted.
        `old_path` is empty when added; `old_oid` is the object the change
        starts from, all zeros when added.
    """
    tokens = iter(raw.split(b"\0"))
    changes = []
    for header in tokens:
        if not header:
            continue
        old_mode, new_mode, old_oid, new_oid, code = header.decode("ascii").lstrip(":").split(" ")
        letter = code[0]
        first = os.fsdecode(next(tokens))
        second = os.fsdecode(next(tokens)) if letter in "RC" else first
        status = STATUS_NAMES[letter]
        if letter == "M" and old_oid == new_oid and old_mode != new_mode:
            status = "mode"
        old_path = "" if old_mode == ZERO_MODE else first
        changes.append(Change(status, second, old_path, new_mode, new_oid, old_oid))
    return changes


def parse_combined_diff(raw: bytes) -> list:
    """
    Args:
        raw: `git diff-tree -c --raw -z` output: per record one mode and one
            object ID for each parent and the result, the status, then the path.

    Returns:
        Entry records of the result side, deleted paths left out.
    """
    tokens = iter(raw.split(b"\0"))
    entries = []
    for header in tokens:
        if not header:
            continue
        fields = header.decode("ascii").lstrip(":").split(" ")
        sides = len(fields) // 2
        path = os.fsdecode(next(tokens))
        mode, oid = fields[sides - 1], fields[2 * sides - 1]
        if mode != ZERO_MODE:
            entries.append(Entry(mode, oid, path))
    return entries


def parse_index_listing(raw: bytes) -> list:
    entries = []
    for token in raw.split(b"\0"):
        if token:
            meta, path = token.split(b"\t", 1)
            mode, oid, _stage = meta.decode("ascii").split(" ")
            entries.append(Entry(mode, oid, os.fsdecode(path)))
    return entries


def parse_tree_listing(raw: bytes) -> list:
    entries = []
    for token in raw.split(b"\0"):
        if token:
            meta, path = token.split(b"\t", 1)
            mode, _kind, oid = meta.decode("ascii").split(" ")
            entries.append(Entry(mode, oid, os.fsdecode(path)))
    return entries


class Repo:
    def __init__(self, root: str, env: dict, timeout: float, git: str):
        self.root = root
        self.env = env
        self.timeout = timeout
        self.git = git
        self.known_sizes = {}

    @classmethod
    def open(cls, cwd: str, env: dict, timeout: float, git: str):
        result = run([git, "rev-parse", "--show-toplevel"], cwd, env, timeout)
        if result.code != 0:
            raise QualityError("not inside a git work tree")
        return cls(os.fsdecode(result.stdout.rstrip(b"\n")), env, timeout, git)

    def _capture(self, *args: str):
        return run([self.git, *args], self.root, self.env, self.timeout)

    def _output(self, *args: str) -> bytes:
        result = self._capture(*args)
        if result.code != 0:
            raise QualityError(f"git {args[0]} failed with exit {result.code}")
        return result.stdout

    def head(self) -> str | None:
        result = self._capture("rev-parse", "--quiet", "--verify", "HEAD^{commit}")
        return result.stdout.decode("ascii").strip() if result.code == 0 else None

    def branch(self) -> str | None:
        result = self._capture("symbolic-ref", "--quiet", "HEAD")
        return result.stdout.decode("utf-8", "replace").strip().removeprefix("refs/heads/") if result.code == 0 else None

    def merge_head(self) -> str | None:
        result = self._capture("rev-parse", "--quiet", "--verify", "MERGE_HEAD^{commit}")
        return result.stdout.decode("ascii").strip() if result.code == 0 else None

    def empty_tree(self) -> str:
        result = run(
            [self.git, "hash-object", "-t", "tree", "--stdin"],
            self.root,
            self.env,
            self.timeout,
            b"",
        )
        if result.code != 0:
            raise QualityError("git hash-object failed")
        return result.stdout.decode("ascii").strip()

    def assert_no_conflict(self) -> None:
        if self._output("ls-files", "--unmerged", "-z"):
            raise QualityError("unresolved conflict in the index")

    def is_shallow(self) -> bool:
        return self._output("rev-parse", "--is-shallow-repository").strip() == b"true"

    def remote_urls(self) -> list:
        """
        Returns:
            The URL of every remote as the repository's own config names it.
        """
        result = self._capture("config", "-z", "--get-regexp", r"^remote\..*\.url$")
        if result.code not in (0, 1):
            raise QualityError(f"git config failed with exit {result.code}")
        records = [record.split(b"\n", 1) for record in result.stdout.split(b"\0")]
        return [os.fsdecode(record[1]) for record in records if len(record) == 2]

    def index_entries(self) -> list:
        return parse_index_listing(self._output("ls-files", "--stage", "-z"))

    def index_tree(self) -> str | None:
        """
        Returns:
            The tree id of HEAD when the index matches it, else None; read
            without writing a tree object or the index.
        """
        head = self.head()
        if head is None or self._capture("diff-index", "--cached", "--quiet", head, "--").code != 0:
            return None
        return self._output("rev-parse", f"{head}^{{tree}}").decode("ascii").strip()

    def tree_entries(self, rev: str) -> list:
        return parse_tree_listing(self._output("ls-tree", "-r", "-z", "--full-tree", rev))

    def staged_changes(self, rev: str) -> list:
        raw = self._output(
            "diff-index",
            "--cached",
            "-M",
            "-z",
            "--raw",
            "--no-ext-diff",
            "--no-textconv",
            rev,
            "--",
        )
        return parse_raw_diff(raw)

    def range_changes(self, old: str, new: str) -> list:
        raw = self._output(
            "diff-tree",
            "-r",
            "-M",
            "-z",
            "--raw",
            "--no-ext-diff",
            "--no-textconv",
            old,
            new,
            "--",
        )
        return parse_raw_diff(raw)

    def added_lines(self, old: str, new: str | None, paths: list) -> dict:
        """
        Args:
            old: Commit or tree the change starts from.
            new: Commit the change ends at, or None for the index.
            paths: Paths to diff, taken literally; both sides of a rename
                belong in it.

        Returns:
            parse_added_lines of the patch between both sides; every file
            is diffed as text, so a `-diff` or `binary` attribute hides
            none of its lines.
        """
        command = ("diff-index", "--cached", old) if new is None else ("diff-tree", "-r", old, new)
        flags = ("-p", "-U0", "-M", "--text", "--no-color", "--no-ext-diff", "--no-textconv")
        result = self._capture("--literal-pathspecs", command[0], *flags, *command[1:], "--", *paths)
        if result.code != 0:
            raise QualityError(f"git {command[0]} failed with exit {result.code}")
        return parse_added_lines(result.stdout)

    def merge_base(self, ref: str) -> str:
        if self.is_shallow():
            raise QualityError("no merge base: shallow clone, fetch full history for --base")
        resolved = self._capture(
            "rev-parse", "--quiet", "--verify", "--end-of-options", f"{ref}^{{commit}}"
        )
        if resolved.code != 0:
            raise QualityError(f"no merge base: {ref} does not resolve to a commit")
        base = self._capture("merge-base", resolved.stdout.decode("ascii").strip(), "HEAD")
        if base.code != 0:
            raise QualityError(f"no merge base between {ref} and HEAD")
        return base.stdout.decode("ascii").strip()

    def commits(self, base: str) -> list:
        raw = self._output("rev-list", "--reverse", f"{base}..HEAD", "--")
        return raw.decode("ascii").split()

    def commit_entries(self, commit: str) -> list:
        """
        Args:
            commit: One commit.

        Returns:
            Every entry the commit holds in a version none of its parents has;
            for a merge only what it resolved itself, never what it took
            over unchanged from the merged side.
        """
        raw = self._output(
            "diff-tree",
            "--root",
            "--no-commit-id",
            "-r",
            "-c",
            "--no-renames",
            "-z",
            "--raw",
            commit,
            "--",
        )
        return parse_combined_diff(raw)

    def touched_paths(self, commit: str) -> list:
        """
        Args:
            commit: One commit.

        Returns:
            Every path the commit adds, deletes, modifies, or changes the type
            or mode of, both sides of a rename included; for a merge only the
            paths it resolved itself.
        """
        raw = self._output(
            "diff-tree",
            "--root",
            "--no-commit-id",
            "-r",
            "-c",
            "--no-renames",
            "-z",
            "--name-only",
            commit,
            "--",
        )
        return [os.fsdecode(path) for path in raw.split(b"\0") if path]

    def blob_at(self, rev: str, path: str, limit: int) -> bytes | None:
        """
        Args:
            rev: A commit or tree.
            path: Path of a file, from the root.
            limit: The most bytes to read.

        Returns:
            Its content there, or None where it is no regular file of at most
            that size.
        """
        entries = parse_tree_listing(self._output("ls-tree", "-z", rev, "--", path))
        regular = [entry for entry in entries if entry.mode.startswith("100")]
        if not regular or self.sizes({regular[0].oid})[regular[0].oid] > limit:
            return None
        request = f"{regular[0].oid}\n".encode("ascii")
        result = run(
            [self.git, "cat-file", "--batch"], self.root, self.env, self.timeout, request
        )
        if result.code != 0:
            raise QualityError(f"git cat-file failed with exit {result.code}")
        return result.stdout.split(b"\n", 1)[1].removesuffix(b"\n")

    def sizes(self, oids: set) -> dict:
        """
        Args:
            oids: Object IDs to look up.

        Returns:
            A map of object ID to size in bytes, read without inflating any
            blob; git is asked only for the IDs no earlier call of this
            repository looked up.

        Raises:
            QualityError: An object is missing.
        """
        missing = sorted(set(oids) - self.known_sizes.keys())
        if missing:
            self.known_sizes |= self.looked_up(missing)
        return {oid: self.known_sizes[oid] for oid in oids}

    def looked_up(self, oids: list) -> dict:
        request = "".join(f"{oid}\n" for oid in oids).encode("ascii")
        result = run(
            [self.git, "cat-file", "--batch-check"],
            self.root,
            self.env,
            self.timeout,
            request,
        )
        if result.code != 0:
            raise QualityError(f"git cat-file failed with exit {result.code}")
        found = {}
        for line in result.stdout.decode("ascii").splitlines():
            fields = line.split(" ")
            if len(fields) != 3:
                raise QualityError("git object missing from the repository")
            found[fields[0]] = int(fields[2])
        return found

    def export_blobs(self, targets: dict, request_file: Path) -> None:
        """
        Args:
            targets: Map of object ID to the destination paths of that blob,
                streamed.
            request_file: Scratch file carrying the object IDs to git's stdin.

        Raises:
            QualityError: git failed or ended before delivering every blob.
        """
        request_file.write_text("".join(f"{oid}\n" for oid in targets), encoding="ascii")
        with request_file.open("rb") as stdin:
            proc = subprocess.Popen(
                [self.git, "cat-file", "--batch"],
                cwd=self.root,
                env=self.env,
                stdin=stdin,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        timer = threading.Timer(self.timeout, kill_group, (proc,))
        timer.start()
        with tracked(proc, os.path.basename(self.git)):
            try:
                for oid in targets:
                    copy_one_blob(proc.stdout, oid, targets[oid])
            finally:
                timer.cancel()
                proc.stdout.close()
                code = proc.wait()
        if code != 0:
            raise QualityError(f"git cat-file ended with exit {code}")


def copy_one_blob(stream, oid: str, destinations: list) -> None:
    """
    Args:
        stream: The output of `git cat-file --batch` at the start of a blob.
        oid: Object ID of that blob.
        destinations: Paths to write it to. The first is written from the
            stream and copied to the others one by one, so many equal files
            never exhaust the open file limit.

    Raises:
        QualityError: The stream holds another object or ends early.
    """
    fields = stream.readline().decode("ascii", "replace").split(" ")
    if len(fields) != 3 or fields[0] != oid:
        raise QualityError("git cat-file ended before delivering every blob")
    first, *others = destinations
    with create_exclusive(first) as output:
        remaining = int(fields[2])
        while remaining:
            chunk = stream.read(min(remaining, COPY_CHUNK))
            if not chunk:
                raise QualityError("git cat-file ended inside a blob")
            remaining -= len(chunk)
            output.write(chunk)
    for path in others:
        with first.open("rb") as source, create_exclusive(path) as output:
            shutil.copyfileobj(source, output, COPY_CHUNK)
    stream.read(1)


def create_exclusive(path: Path):
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    return os.fdopen(os.open(path, flags, 0o600), "wb")
