import bisect
import codecs
import posixpath
import re
import threading
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path, PurePosixPath

from quality import QualityError
from quality.declared import content
from quality.kinds import KindMap
from quality.repo import IGNORE_FILE, NOCHECK_FILE, Repo
from quality.suppress import marker_comments, nocheck_rule, python_comments

REGULAR_MODES = ("100644", "100755", "100664")
LINK_MODE = "120000"
GITLINK_MODE = "160000"
READABLE_MODES = (*REGULAR_MODES, LINK_MODE)
OVER_LIMIT = "is over the size limit"
SUBMODULE = "is a submodule, whose content no rule reads"
BINARY = "holds binary content, which no text rule can vouch for"
CONTROL_NAME = "has a control character in its name, which no file pattern of a rule matches"
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
LINE_BREAK = re.compile(rb"\r?\n")
BLANKS = re.compile(r"\s+")
FIRST_LINE_BYTES = 256
PYTHON_KIND = "python"
UNCLASSIFIED = "unclassified"
WIDE_ENCODINGS = (
    (codecs.BOM_UTF32_LE, "utf-32"),
    (codecs.BOM_UTF32_BE, "utf-32"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)


def textual(data: bytes) -> bytes | None:
    """
    Args:
        data: Content of one blob.

    Returns:
        The bytes a text rule reads: UTF-16 or UTF-32 behind a byte order mark
        as UTF-8, anything else, Latin-1 included, unchanged. None when
        those bytes hold a NUL.
    """
    encoding = next((name for bom, name in WIDE_ENCODINGS if data.startswith(bom)), None)
    if encoding is not None:
        try:
            data = data.decode(encoding).encode("utf-8")
        except UnicodeDecodeError:
            return None
    return None if b"\0" in data else data


def labelled(kinds: frozenset, path: str) -> frozenset:
    """
    Args:
        kinds: Kinds of the file.
        path: Path of the file.

    Returns:
        The kinds, or for a file of no kind one label `unclassified` with its
        extension, or with its name when it has none.
    """
    if kinds:
        return kinds
    pure = PurePosixPath(path)
    name = f"*{pure.suffix}" if pure.suffix else pure.name
    return frozenset({f"{UNCLASSIFIED} {name}"})


def safe_path(path: str) -> str:
    parts = path.split("/")
    unsafe = {"", ".", ".."}
    hostile = path == "-" or path.startswith("/")
    if hostile or any(p in unsafe or p.lower() == ".git" for p in parts):
        raise QualityError(f"unsafe path in the git tree: {path!r}")
    return path


@dataclass(eq=False)
class Snapshot:
    root: Path
    files: dict
    unchecked: list
    irregular: set
    kind_map: KindMap
    links: set
    unread: dict
    repo: Repo
    pending: dict
    line_cache: dict = field(default_factory=dict)
    key_cache: dict = field(default_factory=dict)
    comment_cache: dict = field(default_factory=dict)
    nocheck_cache: dict = field(default_factory=dict)
    blank_cache: dict = field(default_factory=dict)
    indent_cache: dict = field(default_factory=dict)
    automata: dict = field(default_factory=dict)
    markup_cache: dict = field(default_factory=dict)
    document_cache: dict = field(default_factory=dict)
    settings_cache: dict = field(default_factory=dict)
    built_cache: dict = field(default_factory=dict)
    unparsed: set = field(default_factory=set)
    deep: set = field(default_factory=set)
    suspects: dict = field(default_factory=dict)
    ran: dict = field(default_factory=dict)
    tools: set = field(default_factory=set)
    uncovered: dict = field(default_factory=dict)
    unjudged: set = field(default_factory=set)
    lock: threading.Lock = field(default_factory=threading.Lock)
    before: Callable = tuple

    def paths(self) -> list:
        return sorted(self.files)

    @cached_property
    def ordered(self) -> list:
        return sorted(self.files)

    @cached_property
    def tracked(self) -> frozenset:
        return frozenset((*self.files, *self.unchecked, *self.irregular))

    @cached_property
    def basenames(self) -> frozenset:
        return frozenset(posixpath.basename(path) for path in self.tracked)

    def file_under(self, folder: str) -> str | None:
        """
        Args:
            folder: A folder relative to the root.

        Returns:
            The first file of the snapshot below that folder in path order,
            or None when the folder holds no file.
        """
        index = bisect.bisect_left(self.ordered, f"{folder}/")
        if index < len(self.ordered) and self.ordered[index].startswith(f"{folder}/"):
            return self.ordered[index]
        return None

    def export(self, paths) -> None:
        """
        Args:
            paths: Files a reader needs on disk, each written with the folders
                above it. One already written, and a path no pending blob
                backs, is skipped.

        Raises:
            QualityError: See Repo.export_blobs. The files of the failed
                request are removed and stay pending.
        """
        with self.lock:
            wanted = sorted(set(paths) & self.pending.keys())
            targets = {}
            for path in wanted:
                targets.setdefault(self.pending[path].oid, []).append(self.root / path)
            if not targets:
                return
            for folder in sorted({posixpath.dirname(path) for path in wanted} - {""}):
                (self.root / folder).mkdir(parents=True, exist_ok=True)
            try:
                self.repo.export_blobs(targets, self.root.with_name(f"{self.root.name}.request"))
            except QualityError:
                for path in wanted:
                    (self.root / path).unlink(missing_ok=True)
                raise
            for path in wanted:
                del self.pending[path]

    def file(self, path: str) -> Path:
        """
        Args:
            path: A file of this snapshot.

        Returns:
            Where it lies on disk, its blob written first when no reader
            needed it before.
        """
        self.export([path])
        return self.root / path

    def data(self, path: str) -> bytes:
        return self.file(path).read_bytes()

    def text(self, path: str) -> bytes | None:
        return textual(self.data(path))

    def lines(self, path: str) -> list:
        """
        Args:
            path: The file.

        Returns:
            Its lines: split at LF, a CR before it dropped, any other CR kept
            inside its line.
        """
        if path not in self.line_cache:
            pieces = LINE_BREAK.split(self.data(path))
            if pieces and not pieces[-1]:
                pieces.pop()
            self.line_cache[path] = [piece.decode("utf-8", "replace") for piece in pieces]
        return self.line_cache[path]

    def next_blank(self, path: str, start: int) -> int:
        """
        Args:
            path: The file.
            start: Index of the first line to look at.

        Returns:
            The index of the first blank line at or after start, or the line
            count when none follows. The table behind it is built once per
            file.
        """
        if path not in self.blank_cache:
            lines = self.lines(path)
            table = [len(lines)] * (len(lines) + 1)
            for index in range(len(lines) - 1, -1, -1):
                table[index] = index if not lines[index].strip() else table[index + 1]
            self.blank_cache[path] = table
        table = self.blank_cache[path]
        return table[min(start, len(table) - 1)]

    def indent(self, path: str, index: int) -> int:
        """
        Args:
            path: The file.
            index: Index of one of its lines.

        Returns:
            How many blanks open the line, counted once per line.
        """
        key = (path, index)
        if key not in self.indent_cache:
            line = self.lines(path)[index]
            self.indent_cache[key] = len(line) - len(line.lstrip())
        return self.indent_cache[key]

    def line_count(self, path: str) -> int:
        data = self.data(path)
        breaks = data.count(b"\n")
        return breaks if not data or data.endswith(b"\n") else breaks + 1

    def source_key(self, path: str, row: int) -> str:
        key = (path, row)
        if key not in self.key_cache:
            lines = self.lines(path)
            self.key_cache[key] = (
                BLANKS.sub("", lines[row - 1]) if 0 < row <= len(lines) else ""
            )
        return self.key_cache[key]

    def kinds_of(self, path: str) -> frozenset:
        if path in self.links:
            return frozenset()
        first_line = b""
        if self.kind_map.needs_first_line(path):
            with self.file(path).open("rb") as stream:
                first_line = stream.readline(FIRST_LINE_BYTES)
        return self.kind_map.kinds_of(path, first_line)

    def census(self) -> Counter:
        """
        Returns:
            File count per kind. A file of no kind counts as `unclassified`
            with its extension, or with its name when it has none. An unread
            file is classified by its name alone.
        """
        counted = Counter()
        for path in self.paths():
            counted.update(labelled(self.kinds_of(path), path))
        for path in self.unchecked:
            counted.update(labelled(self.kind_map.kinds_of(path, b""), path))
        return counted

    def comment(self, path: str, row: int) -> str | None:
        return self.comments(path).get(row)

    def nocheck(self, path: str, row: int) -> tuple:
        """
        Args:
            path: The file.
            row: One of its lines, counted from 1.

        Returns:
            The rule or group a nocheck in the line's comment names, or None,
            and whether that comment stands alone on the line. Read once per
            line, however many findings ask for it.
        """
        key = (path, row)
        if key not in self.nocheck_cache:
            comment = self.comment(path, row)
            name = None if comment is None else nocheck_rule(comment)
            alone = name is not None and self.lines(path)[row - 1].strip() == comment.strip()
            self.nocheck_cache[key] = (name, alone)
        return self.nocheck_cache[key]

    def comments(self, path: str) -> dict:
        if path not in self.comment_cache:
            self.comment_cache[path] = self.comments_of(path)
        return self.comment_cache[path]

    def comments_of(self, path: str) -> dict:
        kinds = self.kinds_of(path)
        if PYTHON_KIND in kinds:
            return python_comments(self.data(path))
        for kind in sorted(kinds):
            if kind in self.kind_map.markers:
                return marker_comments(self.lines(path), self.kind_map.markers[kind])
        return {}

    def ignore_data(self) -> bytes | None:
        """
        Returns:
            The ignore file of this side, or None when the side holds no such file.

        Raises:
            QualityError: The file is a symlink or over the size limit.
        """
        return content(self, IGNORE_FILE)

    def nocheck_data(self) -> dict:
        """
        Returns:
            Folder relative to the root, "" for the root itself, to the
            content of the `.nocheck` file it holds on this side.

        Raises:
            QualityError: Such a file is a symlink or over the size limit.
        """
        found = [
            path
            for path in (*self.files, *self.unchecked, *self.irregular)
            if posixpath.basename(path) == NOCHECK_FILE
        ]
        for path in found:
            if path not in self.files:
                raise QualityError(f"{path} must be a regular file under the size limit")
        return {posixpath.dirname(path): self.data(path) for path in found}


def materialize(repo, entries: list, root: Path, blob_limit: int, kind_map: KindMap) -> Snapshot:
    """
    Returns:
        The catalogue() of the entries with every kept blob written.
    """
    snapshot = catalogue(repo, entries, root, blob_limit, kind_map)
    snapshot.export(snapshot.paths())
    return snapshot


def catalogue(repo, entries: list, root: Path, blob_limit: int, kind_map: KindMap) -> Snapshot:
    """
    Args:
        repo: Repository the objects come from.
        entries: Tree or index entries.
        root: Directory to create; it must not exist.
        blob_limit: Size above which a blob stays unread and is named unchecked.
        kind_map: File kind classification.

    Returns:
        The snapshot, every path checked, but no folder or blob written below
        the root: Snapshot.export writes a blob and the folders above it when
        a reader first needs it. Symlinks and gitlinks are recorded as
        irregular and never followed. A symlink's target text is written as
        a kindless file; a
        gitlink is named unread, and so is a name holding a control character,
        which no tool is given.

    Raises:
        QualityError: A path is unsafe, see safe_path.
    """
    root.mkdir(mode=0o700)
    readable = [entry for entry in entries if entry.mode in READABLE_MODES and not CONTROL.search(entry.path)]
    sizes = repo.sizes({entry.oid for entry in readable})
    kept, unchecked = split_by_size(readable, sizes, blob_limit)
    for path in kept:
        safe_path(path)
    links = {entry.path for entry in kept.values() if entry.mode == LINK_MODE}
    irregular = irregular_paths(entries)
    unread = unread_reasons(entries, unchecked)
    return Snapshot(root, kept, unchecked, irregular, kind_map, links, unread, repo, dict(kept))


def unread_reasons(entries: list, unchecked: list) -> dict:
    unread = {path: OVER_LIMIT for path in unchecked}
    unread |= {entry.path: SUBMODULE for entry in entries if entry.mode == GITLINK_MODE}
    return unread | {entry.path: CONTROL_NAME for entry in entries if CONTROL.search(entry.path)}


def control_notes(head: Snapshot, changes: list) -> list:
    """
    Args:
        head: Snapshot the run judges.
        changes: Changes of the run, each with a path and a status.

    Returns:
        One unchecked note per untouched file whose name holds a control character.

    Raises:
        QualityError: A changed file's name holds one, see refuse_control_names.
    """
    refuse_control_names(change.path for change in changes if change.status != "deleted")
    changed = {change.path for change in changes}
    named = sorted(path for path, reason in head.unread.items() if reason == CONTROL_NAME)
    return [f"unchecked: {path}: {CONTROL_NAME}" for path in named if path not in changed]


def refuse_control_names(paths) -> None:
    """
    Args:
        paths: Paths this run must judge.

    Raises:
        QualityError: One holds a control character.
    """
    named = sorted(path for path in paths if CONTROL.search(path))
    if named:
        raise QualityError(f"cannot check a file whose name holds a control character: {named[0]}")


def irregular_paths(entries: list) -> set:
    return {entry.path for entry in entries if entry.mode not in REGULAR_MODES}


def split_by_size(regular: list, sizes: dict, blob_limit: int) -> tuple:
    kept = {}
    unchecked = []
    for entry in regular:
        if sizes[entry.oid] > blob_limit:
            unchecked.append(entry.path)
        else:
            kept[entry.path] = entry
    return kept, sorted(unchecked)
