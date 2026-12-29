import fnmatch
import itertools
import json
import posixpath
import re
from pathlib import Path
from typing import NamedTuple

from scope import UNSCANNED, Usage, changed, git, pointers, ran

DOCS = frozenset({".md", ".txt", ".rst", ".png", ".jpg", ".jpeg", ".gif", ".webp"})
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
GLOB = r"[]A-Za-z0-9_./*?[!-]*[*?[][]A-Za-z0-9_./*?[!-]*"
QUOTED_GLOB = "\"[^\"]*[*?[][^\"]*\"|'[^']*[*?[][^']*'"
BRACED = "[]A-Za-z0-9_./*?[!{},-]*[{][]A-Za-z0-9_./*?[!{},-]*,[]A-Za-z0-9_./*?[!{},-]*[}][]A-Za-z0-9_./*?[!{},-]*"
CHOICE = re.compile(r"\{([^{}]*)\}")
VARYING = re.compile(r"[\[{].*[\]}]", re.DOTALL)
MOST_CHOICES = 64
LONGEST = 4096
QUOTES = "\"'"
GLOB_ONLY = "*?[]!"
GLOBSTAR = "**/"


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
        except ValueError:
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


def grepped(root: Path, ref: str, *options: str) -> str:
    result = ran(root, "grep", "-z", "--no-line-number", "--no-column", "--no-color", *options, ref, "--", text=True)
    if result.returncode not in {0, NO_MATCH}:
        raise Usage(f"git grep in {ref} exited {result.returncode}: {result.stderr.strip()}")
    return result.stdout


def mentioning(root: Path, ref: str, name: str) -> list[str]:
    """
    Returns:
        Every text file of ref whose content holds the base name of name or,
        as a whole word, the name of a folder above it, as an instruction to
        read every file under docs/contributing/ does.
    """
    listing = grepped(root, ref, "-l", "-F", "-e", posixpath.basename(name))
    folders = [arg for folder in posixpath.dirname(name).split("/") if folder for arg in ("-e", folder)]
    if folders:
        listing += grepped(root, ref, "-l", "-w", "-F", *folders)
    return [found.removeprefix(f"{ref}:") for found in listing.split("\0") if found]


class Reach(NamedTuple):
    inputs: frozenset
    patterns: frozenset
    documents: dict


def choice(pattern: str) -> re.Match | None:
    return next((group for group in CHOICE.finditer(pattern) if "," in group[1]), None)


def width(group: re.Match | None) -> int:
    return group[1].count(",") + 1 if group else 1


def written_out(pattern: str, group: re.Match | None) -> list[str]:
    if group is None:
        return [pattern]
    return [pattern[: group.start()] + part + pattern[group.end() :] for part in group[1].split(",")]


def chosen(pattern: str) -> set[str]:
    """
    Args:
        pattern: A glob as a file holds it.

    Returns:
        The pattern itself, whose braces may stand for themselves, and every
        glob a shell makes of its choices such as `{md,txt}`. Where they give
        more than MOST_CHOICES, lie deeper than that or the pattern is longer
        than LONGEST, one `*` from the first bracket or brace to the last
        instead, which matches at least as much.
    """
    globs = {pattern}
    for _ in range(MOST_CHOICES):
        groups = {current: choice(current) for current in globs}
        if not any(groups.values()):
            return globs | {pattern}
        if len(pattern) > LONGEST or sum(map(width, groups.values())) > MOST_CHOICES:
            break
        globs = {glob for current, group in groups.items() for glob in written_out(current, group)}
    return {pattern, VARYING.sub("*", pattern)}


def spelled(token: str) -> set[str]:
    """
    Args:
        token: A glob as a file holds it, in quotes or not.

    Returns:
        What chosen() makes of it, relative to the root and without a leading
        ./ or /; nothing for one outside quotes that holds glob characters
        only.
    """
    quoted = len(token) > 1 and token[0] in QUOTES and token[-1] == token[0]
    pattern = (token[1:-1] if quoted else token).removeprefix("./").removeprefix("/")
    if not quoted and not pattern.strip(GLOB_ONLY):
        return set()
    return {choice.removeprefix("./").removeprefix("/") for choice in chosen(pattern)}


def globs(root: Path, refs: tuple[str, ...]) -> dict:
    """
    Args:
        root: The target's work tree.
        refs: The range's start and end.

    Returns:
        Every glob a text file of either end holds, as spelled() gives it,
        keyed by the path of the file that holds it.
    """
    found = {}
    for ref, expression in itertools.product(refs, (QUOTED_GLOB, GLOB, BRACED)):
        for row in grepped(root, ref, "-o", "-E", "-e", expression).split("\n"):
            other, separator, token = row.partition("\0")
            patterns = spelled(token)
            if separator and patterns:
                found.setdefault(other.removeprefix(f"{ref}:"), set()).update(patterns)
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


def globbed(name: str, patterns: frozenset) -> bool:
    return any(fnmatch.fnmatchcase(name, pattern) or fnmatch.fnmatchcase(name, pattern.replace(GLOBSTAR, "*")) for pattern in patterns)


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
        and every added, changed, deleted or renamed path is documentation:
        no build input, no agent instruction, nothing under an agent
        directory and nothing a non-documentation file names, names a folder
        of or matches with a glob; False when a manifest, container file or
        grep result of either end is no text it can decode.
    """
    if any(seed["rule"] != UNSCANNED for seed in plan["seeds"]):
        return False
    start, end = plan["pinned"]
    if pointers(root, start, end):
        return False
    try:
        return documented(root, start, end)
    except UnicodeDecodeError:
        return False


def documented(root: Path, start: str, end: str) -> bool:
    inputs = included(root, (start, end))
    touched = changed(root, start, end)
    if not all(documentation(name, inputs) for name in touched):
        return False
    scope = reach(root, (start, end), inputs)
    return not any(globbed(name, scope.patterns) or named(root, (start, end), name, scope) for name in touched)
