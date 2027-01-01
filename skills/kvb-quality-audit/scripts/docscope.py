import fnmatch
import functools
import itertools
import json
import posixpath
import re
from collections.abc import Iterator
from glob import escape
from pathlib import Path
from typing import NamedTuple

from scope import UNSCANNED, Unreadable, Usage, changed, deleted, git, pointers, ran
from spelling import DOCS, GLOBSTAR, MARKS, globs_in

IMAGES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp"})
DOC_FOLDERS = frozenset({"docs", "doc", "documentation"})
DOC_NAMES = frozenset({"readme", "changelog", "changes", "history", "license", "licence", "notice", "authors", "contributing", "security", "code_of_conduct"})
BUILD_INPUTS = ("requirements", "constraints", "cmakelists")
MANIFEST_WORDS = ("requirements", "constraints")
INCLUDE = re.compile(r"^\s*(?:-[rc]\s*|--(?:requirement|constraint)(?:=|\s+))(\S+)", re.MULTILINE)
CONTINUED = re.compile(r"\\\r?\n")
COPY = re.compile(r"^\s*(?:COPY|ADD)\s+(.+)$", re.IGNORECASE | re.MULTILINE)
OPTIONS = re.compile(r"(?:--\S+\s+)*")
CONTAINER_FILES = ("dockerfile", "containerfile")
LINK_MODE = "120000"
INSTRUCTIONS = ("skill", "agent", "claude", "gemini", "copilot-instructions", "conventions")
INSTRUCTION_SUFFIXES = (".instructions.md", ".prompt.md", ".chatmode.md")
AGENT_DIRS = frozenset({"skills", "agents", ".claude", ".agents", ".codex", ".gemini", ".cursor", ".clinerules", ".windsurf", ".roo", ".kiro", ".junie"})
STAGE = "--from="
NO_MATCH = 1
NO_CATALOGUE = ":(exclude)*.po"
WILDCARD = re.compile(r"[]*?[]")
ROW = re.compile(rb"[^\n]+")
NO_TEXT = re.compile("[\0\udc80-\udcff]")


def manifest(name: str) -> bool:
    path = Path(name)
    lowered = path.name.lower()
    folders = [part.lower() for part in path.parts[:-1]]
    if path.suffix.lower() in IMAGES:
        return False
    if lowered.startswith(BUILD_INPUTS):
        return True
    in_folder = any(part.startswith(BUILD_INPUTS) for part in folders)
    return path.suffix.lower() in {".txt", ".in"} and (in_folder or any(word in lowered for word in MANIFEST_WORDS))


def container_file(name: str) -> bool:
    lowered = posixpath.basename(name).lower()
    if posixpath.splitext(lowered)[1] in IMAGES:
        return False
    return lowered.startswith(CONTAINER_FILES) or lowered.endswith(tuple(f".{kind}" for kind in CONTAINER_FILES))


def included(root: Path, refs: tuple[str, ...]) -> frozenset:
    """
    Args:
        root: The target's work tree.
        refs: The commits or trees whose manifests are read.

    Returns:
        Every path a dependency manifest of those commits pulls in with -r,
        -c, --requirement or --constraint, attached or continued with a
        backslash, resolved against the including file's folder and followed
        through every included file and symbolic link, plus what led_to()
        gives for every symbolic link of those commits, plus every source a
        Dockerfile or Containerfile copies in with COPY or ADD, as a path,
        folder or glob against both its own folder and the root.
    """
    found = set()
    for ref in refs:
        tree = entries(root, ref)
        found |= walked(root, ref, tree)
        for name in sorted(name for name in tree if container_file(name) and tree[name] != LINK_MODE):
            found |= copied(name, git(root, "cat-file", "blob", f"{ref}:{name}"))
    return frozenset(found)


def walked(root: Path, ref: str, tree: dict) -> set:
    links = {name: led_to(name, git(root, "cat-file", "blob", f"{ref}:{name}")) for name in tree if tree[name] == LINK_MODE}
    found = set(links.values())
    todo = sorted(name for name in tree if manifest(name))
    seen = set()
    while todo:
        name = todo.pop()
        if name in seen or name not in tree:
            continue
        seen.add(name)
        targets = {links[name]} if name in links else pulled(name, git(root, "cat-file", "blob", f"{ref}:{name}"))
        found |= targets
        todo += sorted(targets)
    return found


def led_to(name: str, target: str) -> str:
    """
    Args:
        name: The path of a symbolic link.
        target: What it holds.

    Returns:
        The path it leads to, or the root when the names alone do not tell:
        an absolute target, one that leaves the tree, or a `..` after a
        folder that may be a link itself.
    """
    path = joined(name, target)
    below = itertools.dropwhile(lambda part: part in {"", ".", ".."}, target.split("/"))
    return "." if path.split("/")[0] in {"", ".."} or ".." in below else path


def copied(name: str, text: str) -> set:
    found = set()
    for line in COPY.findall(CONTINUED.sub(" ", text)):
        words = sources(line)
        if any(word.startswith(STAGE) for word in words):
            continue
        kept = [word for word in words if not word.startswith("--")][:-1]
        found |= {joined(name, word) for word in kept} | {posixpath.normpath(word) for word in kept}
    return found


def sources(line: str) -> list[str]:
    """
    Args:
        line: The arguments of one COPY or ADD instruction.

    Returns:
        Its leading --options, then its sources and destination, read as a
        JSON list when one follows the options, else split on whitespace.
    """
    stripped = line.strip()
    options = OPTIONS.match(stripped).group()
    rest = stripped[len(options):]
    if rest.startswith("["):
        try:
            return options.split() + [str(word) for word in json.loads(rest)]
        except (ValueError, RecursionError):
            return stripped.split()
    return stripped.split()


def entries(root: Path, ref: str) -> dict:
    """
    Returns:
        The mode of every file and link of ref by its path; a submodule is
        none, since its bytes lie elsewhere.
    """
    listing = {}
    for row in git(root, "ls-tree", "-r", "-z", ref).split("\0"):
        if row:
            meta, _, name = row.partition("\t")
            mode, kind, _ = meta.split()
            if kind == "blob":
                listing[name] = mode
    return listing


def joined(name: str, target: str) -> str:
    return posixpath.normpath(posixpath.join(posixpath.dirname(name), target))


def pulled(name: str, text: str) -> set:
    return {joined(name, target) for target in INCLUDE.findall(CONTINUED.sub(" ", text))}


def pulled_in(name: str, inputs: frozenset) -> bool:
    return any(item == "." or name == item or name.startswith(f"{item}/") or fnmatch.fnmatchcase(name, item) for item in inputs)


def documentation(name: str, inputs: frozenset) -> bool:
    """
    Args:
        name: A path the range touches.
        inputs: The paths, folders and globs manifests and container files pull in.

    Returns:
        True for a documentation file: an image, a text under a docs, doc or
        documentation folder, or a top-level README, CHANGELOG, LICENSE,
        NOTICE, AUTHORS, CONTRIBUTING, SECURITY, CODE_OF_CONDUCT, CHANGES or
        HISTORY text. Every other .md, .txt or .rst path is not, nor is
        anything under a hidden folder or with a hidden name. Never for a
        build input (a file whose name starts with requirements, constraints
        or CMakeLists, a .txt or .in file whose name holds requirements or
        constraints or that lies under a folder named so, or a file a
        manifest or container file pulls in), an agent instruction (SKILL*,
        AGENT*, CLAUDE*, GEMINI*, CONVENTIONS*, copilot-instructions*,
        *.instructions.md, *.prompt.md or *.chatmode.md) or anything under
        an agent folder (skills, agents, .claude, .agents, .codex, .gemini,
        .cursor, .clinerules, .windsurf, .roo, .kiro, .junie).
    """
    path = Path(name)
    lowered = path.name.lower()
    folders = {part.lower() for part in path.parts[:-1]}
    build_input = manifest(name) or pulled_in(name, inputs)
    instruction = lowered.startswith(INSTRUCTIONS) or lowered.endswith(INSTRUCTION_SUFFIXES)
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


def grepped(root: Path, ref: str, options: list[str], paths: list[str]) -> bytes:
    """
    Raises:
        Usage: git fails, or names a file it cannot read, which it leaves out
            of its answer without an error at the end.
    """
    result = ran(root, "grep", "-z", "--no-line-number", "--no-column", "--no-color", *options, ref, "--", *paths)
    if result.returncode not in {0, NO_MATCH} or result.stderr:
        raise Usage(f"git grep in {ref} exited {result.returncode}: {read(result.stderr).strip()}")
    return result.stdout


def read(text: bytes) -> str:
    return text.decode("utf-8", "surrogateescape")


@functools.cache
def mentioning(root: Path, ref: str, name: str) -> list[str]:
    """
    Returns:
        Every text file of ref whose content holds the base name of name or,
        as a whole word, the name of a folder above it, as an instruction to
        read every file under docs/contributing/ does.
    """
    listing = grepped(root, ref, ["-l", "-F", "-e", posixpath.basename(name)], [])
    folders = [arg for folder in posixpath.dirname(name).split("/") if folder for arg in ("-e", folder)]
    if folders:
        listing += grepped(root, ref, ["-l", "-w", "-F", *folders], [])
    return [found.removeprefix(f"{ref}:") for found in read(listing).split("\0") if found]


class Reach(NamedTuple):
    inputs: frozenset
    patterns: frozenset
    documents: dict


def rows(root: Path, ref: str, options: list[str]) -> Iterator[tuple[str, str]]:
    """
    Yields:
        The path and the text of every line of ref that MARKS finds.
        No translation catalogue counts, since no program globs with its
        text. The rest of a path that holds a line break ends in one, so it
        never names a document.
    """
    for row in ROW.finditer(grepped(root, ref, [*options, "-E", "-e", MARKS], [NO_CATALOGUE])):
        other, found, line = read(row[0]).partition("\0")
        if found:
            yield other.removeprefix(f"{ref}:") if other.startswith(f"{ref}:") else f"{other}\n", line


def marked(root: Path, ref: str) -> Iterator[tuple[str, str]]:
    """
    Yields:
        What rows() gives of the files git takes for text, and of those it
        takes for binary, as an attribute or one NUL makes it, each line that
        is UTF-8 without a NUL, as few lines of a picture are. The lines
        under a path with a line break come both ways, since two such paths
        can end alike.
    """
    texts = set()
    for place, line in rows(root, ref, []):
        if not place.endswith("\n"):
            texts.add(place)
        yield place, line
    yield from ((place, line) for place, line in rows(root, ref, ["--text"]) if place not in texts and not NO_TEXT.search(line))


def both(root: Path, refs: tuple[str, ...]) -> Iterator[tuple[str, str]]:
    """
    Args:
        root: The target's work tree.
        refs: The range's start and end.

    Yields:
        What marked() gives for the end, and for the start of what the range
        touches, since every other file is the same. Both are read as trees,
        where git grep heeds no attribute that calls a script binary.
    """
    start, end = refs
    touched = frozenset(changed(root, start, end))
    yield from marked(root, git(root, "rev-parse", f"{end}^{{tree}}").strip())
    yield from ((place, line) for place, line in marked(root, start) if place in touched or place.endswith("\n"))


def beside(name: str, found: set[str]) -> set[str]:
    """
    Args:
        name: The path of a file.
        found: The globs it holds.

    Returns:
        Each of them, and those that start with a name also below the folder
        of the file, where a program that runs or searches there finds its
        matches; a bracket in the name of that folder is no wildcard. For
        the rest of a path that holds a line break that is any folder.
    """
    file = "*/" if name.endswith("\n") else escape(name)
    below = {place for glob in found if not glob.startswith("*") for place in (glob, f"*/{glob}")}
    return found | {joined(file, place) for place in below}


def globs(root: Path, refs: tuple[str, ...]) -> dict:
    """
    Args:
        root: The target's work tree.
        refs: The range's start and end.

    Returns:
        Every glob a line of either end holds, as globs_in() gives it, from
        the root and from the folder of the file, keyed by its path.
    """
    found = {}
    for other, line in both(root, refs):
        found.setdefault(other, set()).update(beside(other, globs_in(line)))
    return found


def reach(root: Path, refs: tuple[str, ...], inputs: frozenset) -> Reach:
    """
    Args:
        root: The target's work tree.
        refs: The range's start and end.
        inputs: The paths, folders and globs manifests and container files pull in.

    Returns:
        The inputs, every glob a file that is no documentation holds, and the
        globs of each documentation file by its path.
    """
    held = globs(root, refs)
    patterns = frozenset(pattern for path, found in held.items() if not documentation(path, inputs) for pattern in found)
    return Reach(inputs, patterns, {path: frozenset(found) for path, found in held.items() if documentation(path, inputs)})


def framed(name: str, glob: str) -> bool:
    """
    Returns:
        Whether name starts and ends with what glob holds before its first
        and after its last wildcard or bracket, as every match does.
    """
    parts = WILDCARD.split(glob)
    return name.startswith(parts[0]) and name.endswith(parts[-1])


def globbed(name: str, patterns: frozenset) -> bool:
    """
    Args:
        name: The path of a document.
        patterns: Globs as globs_in() gives them.

    Returns:
        Whether one of them matches it as both are written, where a class
        such as `[!A-Z]` tells the case, or both in lower case.
    """
    return any(matched(name, pattern) or matched(name.lower(), pattern.lower()) for pattern in patterns)


def matched(name: str, pattern: str) -> bool:
    """
    Returns:
        Whether pattern matches name, a `**/` in it also no folder at all.
    """
    short = pattern.replace(GLOBSTAR, "*")
    return framed(name, short) and any(fnmatch.fnmatchcase(name, glob) for glob in (pattern, short))


def referrers(root: Path, refs: tuple[str, ...], name: str, scope: Reach) -> set:
    named_by = {other for ref in refs for other in mentioning(root, ref, name)}
    return named_by | {path for path, found in scope.documents.items() if globbed(name, found)}


def named(root: Path, refs: tuple[str, ...], name: str, scope: Reach) -> bool:
    """
    Args:
        root: The target's work tree.
        refs: The range's start and end.
        name: A documentation path the range touches.
        scope: The inputs and globs of both ends.

    Returns:
        True when a file of either end that is no documentation names the
        path, its base name or a folder above it, as code that reads the
        file at run time, a CI step, tox.ini, pyproject.toml or an agent
        instruction that binds a whole folder does, directly or through a
        chain of documentation files that each name or glob the next, as an
        instruction to read CONTRIBUTING.md that names docs/style/ does;
        a chain document a glob of such a file matches binds it too.
    """
    seen = {name}
    todo = [name]
    while todo:
        current = todo.pop()
        for other in referrers(root, refs, current, scope) - seen:
            if not documentation(other, scope.inputs) or globbed(other, scope.patterns):
                return True
            seen.add(other)
            todo.append(other)
    return False


def docs_only(root: Path, plan: dict) -> bool:
    """
    Args:
        root: The target's work tree.
        plan: The derived plan, whose pinned ids are read, so a ref that
            moved since the scan changes no answer.

    Returns:
        True when MEDUSA found nothing in the range, the range adds, changes
        or moves no symbolic link or submodule, whose bytes lie elsewhere,
        it deletes and renames no path, and every added or changed one is
        documentation: no build input, no agent instruction, nothing under an
        agent directory and nothing a non-documentation file names, names a
        folder of or matches with a glob; False when a manifest or container
        file of either end is no text it can decode.
    """
    if any(seed["rule"] != UNSCANNED for seed in plan["seeds"]):
        return False
    start, end = plan["pinned"]
    if pointers(root, start, end) or deleted(root, start, end):
        return False
    try:
        return documented(root, start, end)
    except Unreadable:
        return False


def documented(root: Path, start: str, end: str) -> bool:
    inputs = included(root, (start, end))
    touched = changed(root, start, end)
    if not all(documentation(name, inputs) for name in touched):
        return False
    scope = reach(root, (start, end), inputs)
    return not any(globbed(name, scope.patterns) or named(root, (start, end), name, scope) for name in touched)
