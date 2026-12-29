import os
from dataclasses import dataclass, replace

from quality import QualityError
from quality.ruledata import require

PARTIAL_SCAN = "security.partial-scan"
THREAD_VARIABLES = ("GOMAXPROCS", "RAYON_NUM_THREADS")


def thread_environment(threads: int) -> dict:
    """
    Args:
        threads: Most threads each tool may run.

    Returns:
        The variables through which the Go tools (gitleaks, trivy,
        osv-scanner, actionlint) and ruff take the cap.
    """
    return {name: str(threads) for name in THREAD_VARIABLES}


def thread_args(settings: dict, flag: str) -> list:
    """
    Args:
        settings: The tool's entry in tools.yml with the values of this run.
        flag: The tool's own option for its thread count.

    Returns:
        The option with the run's thread cap.
    """
    return [flag, str(require(settings, "threads", "runtime"))]


@dataclass(frozen=True, eq=False)
class Bound:
    """
    Args:
        binding: A rule bound to one tool.
        files: Paths the tool checks for that rule.
        kinds: Kinds of each of those paths, from extension, glob or shebang.
    """

    binding: object
    files: list
    kinds: dict


@dataclass(frozen=True, eq=False)
class Command:
    """
    Args:
        prefix: Arguments before the files.
        files: The files of this command.
        bound: The bindings the files came from.
        log: The tool's stderr once it ran.
        rescan: True for the second run over the files an adapter's first
            run could not read.
        regexes: Key and text of each regex the target declares for the
            rules the command runs.
        second: Arguments before the files of the second run, where they
            differ from the prefix.
        beside: True for a run over files an earlier command of the same tool
            reads too, which alone names those the tool cannot judge.
    """

    prefix: list
    files: list
    bound: list
    log: bytes = b""
    rescan: bool = False
    regexes: tuple = ()
    second: list | None = None
    beside: bool = False


def all_files(bound: list) -> list:
    return sorted({path for item in bound for path in item.files})


def checked_rules(command: Command) -> list:
    return [item.binding.rule for item in command.bound if item.binding.rule.id != PARTIAL_SCAN]


def gap_rule(command: Command, path: str):
    """
    Args:
        command: The command that was to read the file.
        path: File the tool read only in part or not at all.

    Returns:
        The security.partial-scan rule bound to the file, or None.
    """
    return next(
        (item.binding.rule for item in command.bound if item.binding.rule.id == PARTIAL_SCAN and path in item.files),
        None,
    )


def refuse_non_utf8(tool: str, files: list) -> None:
    """
    Args:
        tool: Name for the error.
        files: Paths the tool would receive.

    Raises:
        QualityError: A name is not UTF-8.
    """
    if not all(map(utf8_name, files)):
        raise QualityError(f"{tool} cannot read a file whose name is not UTF-8")


def utf8_name(path: str) -> bool:
    try:
        os.fsencode(path).decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


@dataclass(frozen=True)
class Skipped:
    """
    Args:
        path: File a tool was given but did not check, or checked only in part.
        reason: Why, without file content.
    """

    path: str
    reason: str


def tagged(hits: list, tool: str) -> list:
    """
    Args:
        hits: Findings and skipped files of one tool.
        tool: Its tools.yml key.

    Returns:
        The findings tagged with the tool, the skipped files unchanged.
    """
    return [item if isinstance(item, Skipped) else replace(item, tool=tool) for item in hits]


def relative(reported: str, root) -> str:
    return os.path.normpath(os.path.relpath(reported, root))


def known_path(reported: str, snapshot) -> str:
    """
    Args:
        reported: Path as a tool printed it, relative to the snapshot root.
        snapshot: Snapshot the tool ran on.

    Returns:
        The snapshot's own spelling of the path.

    Raises:
        KeyError: The tool named a path outside the snapshot.
    """
    if reported in snapshot.files:
        return reported
    lossy = {os.fsencode(path).decode("utf-8", "replace"): path for path in snapshot.files}
    return lossy[reported]


def chunked(files: list, budget: int) -> list:
    """
    Args:
        files: Paths for one tool.
        budget: Bytes one command line may hold for paths.

    Returns:
        Lists of paths in the original order.
    """
    return chunked_groups([[path] for path in files], budget)


def capped(chunks: list, size: int | None) -> list:
    """
    Args:
        chunks: Lists of paths of chunked().
        size: Most paths one command may hold, so each command's timeout
            covers a bounded share of the files; None keeps the chunks.

    Returns:
        The chunks, each split into runs of at most size paths, in order.

    Raises:
        QualityError: size is not a whole number above 0.
    """
    if size is None:
        return chunks
    if type(size) is not int or size < 1:
        raise QualityError(f"tools.yml: files_per_command must be a whole number above 0, got {size!r}")
    return [chunk[start : start + size] for chunk in chunks for start in range(0, len(chunk), size)]


def chunked_groups(groups: list, budget: int) -> list:
    """
    Args:
        groups: Lists of paths that must share one command line.
        budget: Bytes one command line may hold for paths.

    Returns:
        Lists of paths in the original order, no group split across two.
    """
    chunks = []
    current = []
    used = 0
    for group in groups:
        size = sum(len(os.fsencode(path)) + 1 for path in group)
        if current and used + size > budget:
            chunks.append(current)
            current = []
            used = 0
        current.extend(group)
        used += size
    if current:
        chunks.append(current)
    return chunks


def one_per_line(hits: list) -> list:
    """
    Args:
        hits: Findings of a tool that reports matching lines, not matches.

    Returns:
        The findings with one per rule, path and line.
    """
    seen = set()
    kept = []
    for hit in hits:
        key = (hit.rule.id, hit.path, hit.line)
        if key not in seen:
            seen.add(key)
            kept.append(hit)
    return kept
