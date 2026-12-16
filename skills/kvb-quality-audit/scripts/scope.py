import os
import posixpath
import re
import shlex
import stat
import subprocess
from pathlib import Path

TAGS = "v[0-9]*.[0-9]*.[0-9]*"
RELEASE = re.compile(r"v[0-9]+\.[0-9]+\.[0-9]+")
DOCS = frozenset({".md", ".txt", ".rst", ".png", ".jpg", ".jpeg", ".gif", ".webp"})
IMAGES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp"})
DOC_FOLDERS = frozenset({"docs", "doc", "documentation"})
DOC_NAMES = frozenset({"readme", "changelog", "changes", "history", "license", "licence", "notice", "authors", "contributing", "security", "code_of_conduct"})
BUILD_INPUTS = ("requirements", "constraints", "cmakelists")
MANIFEST_WORDS = ("requirements", "constraints")
INCLUDE = re.compile(r"^\s*(?:-[rc]\s*|--(?:requirement|constraint)(?:=|\s+))(\S+)", re.MULTILINE)
CONTINUED = re.compile(r"\\\r?\n")
LINK_MODE = "120000"
INSTRUCTIONS = ("skill", "agent", "claude", "gemini", "copilot-instructions")
AGENT_DIRS = frozenset({"skills", "agents", ".claude", ".agents", ".codex", ".gemini", ".cursor"})
SHARED_WRITE = 0o022
PRIVATE = 0o700
WRITTEN = 0o600


class Usage(Exception):
    pass


def git(root: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise Usage(f"git {' '.join(args)} exited {result.returncode}: {result.stderr.strip()}")
    return result.stdout


def toplevel(repo: str) -> Path:
    return Path(git(Path(repo), "rev-parse", "--show-toplevel").strip())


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


def output_dir(root: Path, out: str) -> Path:
    """
    Args:
        root: The target's work tree.
        out: The --out value.

    Returns:
        The directory, created private when missing. A path inside the tree
        must be ignored by git, the directory must belong to the caller, be
        writable by no one else and be no symbolic link, and no directory
        above it may be foreign(), so no other user can swap it once checked.
    """
    folder = Path(out).resolve()
    if folder.is_relative_to(root):
        ignored = subprocess.run(["git", "check-ignore", "-q", "--", str(folder)], cwd=root, check=False)
        if ignored.returncode != 0:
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


def put(folder: Path, name: str, text: str) -> None:
    """
    Args:
        folder: A directory output_dir() returned.
        name: The file name inside it.
        text: The content.

    Raises:
        Usage when the directory turned into a symbolic link or changed hands
        since output_dir() checked it: the write goes through a descriptor of
        the checked directory, never through its path again.
    """
    try:
        directory = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as error:
        raise Usage(f"--out {folder} changed since it was checked ({error.strerror})") from None
    try:
        owned(folder, os.fstat(directory))
        handle = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, WRITTEN, dir_fd=directory)
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
    finally:
        os.close(directory)


def release_start(root: Path) -> str:
    """
    Returns:
        The newest vX.Y.Z tag on the first-parent line of HEAD: a tag on a
        merged side commit never moves the start past that commit, and a
        prerelease, nightly or four-part tag never counts as a release.
    """
    line = set(git(root, "rev-list", "--first-parent", "HEAD").split())
    for tag in git(root, "tag", "--merged", "HEAD", "--list", TAGS, "--sort=-v:refname").split():
        if RELEASE.fullmatch(tag) and git(root, "rev-parse", f"{tag}^{{commit}}").strip() in line:
            return tag
    raise Usage("no vX.Y.Z tag lies on the first-parent line of HEAD: pass --range <a>..<b>")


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
        if not separator or not start or not end:
            raise Usage(f"--range wants <a>..<b>, got {option!r}")
    git(root, "rev-parse", "--verify", "--quiet", f"{start}^{{tree}}")
    git(root, "rev-parse", "--verify", "--quiet", f"{end}^{{commit}}")
    return start, end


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


def manifest(name: str) -> bool:
    path = Path(name)
    lowered = path.name.lower()
    folders = [part.lower() for part in path.parts[:-1]]
    if lowered.startswith(BUILD_INPUTS):
        return True
    in_folder = any(part.startswith(BUILD_INPUTS) for part in folders)
    return path.suffix.lower() in {".txt", ".in"} and (in_folder or any(word in lowered for word in MANIFEST_WORDS))


def included(root: Path, refs: tuple[str, ...]) -> frozenset:
    """
    Args:
        root: The target's work tree.
        refs: The commits or trees whose manifests are read.

    Returns:
        Every path a dependency manifest of those commits pulls in with -r,
        -c, --requirement or --constraint, attached or continued with a
        backslash, resolved against the including file's folder and followed
        through every included file and symbolic link.
    """
    found = set()
    for ref in refs:
        tree = entries(root, ref)
        todo = sorted(name for name in tree if manifest(name))
        seen = set()
        while todo:
            name = todo.pop()
            if name in seen or name not in tree:
                continue
            seen.add(name)
            text = git(root, "show", f"{ref}:{name}")
            targets = {joined(name, text.strip())} if tree[name] == LINK_MODE else pulled(name, text)
            found |= targets
            todo += sorted(targets)
    return frozenset(found)


def entries(root: Path, ref: str) -> dict:
    listing = {}
    for row in git(root, "ls-tree", "-r", "-z", ref).split("\0"):
        if row:
            meta, _, name = row.partition("\t")
            listing[name] = meta.split()[0]
    return listing


def joined(name: str, target: str) -> str:
    return posixpath.normpath(posixpath.join(posixpath.dirname(name), target))


def pulled(name: str, text: str) -> set:
    return {joined(name, target) for target in INCLUDE.findall(CONTINUED.sub(" ", text))}


def documentation(name: str, inputs: frozenset) -> bool:
    """
    Args:
        name: A path the range touches.
        inputs: The paths dependency manifests pull in.

    Returns:
        True for a documentation file: an image, a text under a docs, doc or
        documentation folder, or a top-level README, CHANGELOG, LICENSE,
        NOTICE, AUTHORS, CONTRIBUTING, SECURITY, CODE_OF_CONDUCT, CHANGES or
        HISTORY text. Every other .md, .txt or .rst path is not, nor is
        anything under a hidden folder or with a hidden name. Never for a build input (a file whose
        name starts with requirements, constraints or CMakeLists, a .txt or
        .in file whose name holds requirements or constraints or that lies
        under a folder named so, or a file a manifest pulls in), an agent
        instruction (SKILL*, AGENT*, CLAUDE*, GEMINI*, copilot-instructions*
        or *.instructions.md) or anything under an agent folder (skills,
        agents, .claude, .agents, .codex, .gemini, .cursor).
    """
    path = Path(name)
    lowered = path.name.lower()
    folders = {part.lower() for part in path.parts[:-1]}
    build_input = manifest(name) or name in inputs
    instruction = lowered.startswith(INSTRUCTIONS) or lowered.endswith(".instructions.md")
    return listed(path, folders) and not build_input and not instruction and not AGENT_DIRS & folders


def listed(path: Path, folders: set) -> bool:
    """
    Args:
        path: A path the range touches.
        folders: The lower-cased folder names above it.

    Returns:
        True when the path is a documentation type in a documentation place:
        an image, a text under a docs folder or a named top-level text, and
        nothing hidden.
    """
    suffix = path.suffix.lower()
    top_level = len(path.parts) == 1 and path.stem.lower() in DOC_NAMES
    kept = suffix in IMAGES or bool(DOC_FOLDERS & folders) or top_level
    return suffix in DOCS and kept and not any(part.startswith(".") for part in path.parts)


def docs_only(root: Path, plan: dict) -> bool:
    """
    Args:
        root: The target's work tree.
        plan: The derived plan.

    Returns:
        True when the range has no seed and every added, changed, deleted or
        renamed path is documentation: no build input, no agent instruction
        and nothing under an agent directory.
    """
    if plan["seeds"]:
        return False
    start, end = plan["range"].split("..")
    inputs = included(root, (start, end))
    return all(documentation(name, inputs) for name in changed(root, start, end))
