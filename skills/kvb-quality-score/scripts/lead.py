from __future__ import annotations

import re
from collections.abc import Callable

WORKTREE = "📁 Worktree"
BRANCH = "🌿 Branch"
DIFFSTAT = "📊 Diff stat"
COMMIT = "🔖 Commit"
SHORTSTAT = re.compile(
    r"(\d+) files? changed(?:, (\d+) insertions?\(\+\))?(?:, (\d+) deletions?\(-\))?"
)


def diffstat(shortstat: str) -> str:
    match = SHORTSTAT.search(shortstat)
    files, added, removed = (int(group) if group else 0 for group in match.groups()) if match else (0, 0, 0)
    return f"{files} file{'' if files == 1 else 's'} +{added}/-{removed}"


def branch_name(repo: str, git: Callable[..., str]) -> str:
    branch = git(repo, "branch", "--show-current")
    return branch if branch else f"detached at {git(repo, 'rev-parse', '--short', 'HEAD')}"


def commit_lines(repo: str, commit: str | None, git: Callable[..., str]) -> list[str]:
    """
    Args:
        repo: the --commit-table repository.
        commit: the --commit revision, None for the staged change.
        git: journal.git, the runner of git commands.

    Returns:
        The worktree, branch and diff stat lines, and the commit line with a commit.
    """
    branch = branch_name(repo, git)
    if commit is None:
        lines = [f"{BRANCH}: {branch}", f"{DIFFSTAT}: {diffstat(git(repo, 'diff', '--cached', '--shortstat'))}"]
    else:
        stat = git(repo, "show", "--shortstat", "--format=", commit)
        lines = [f"{BRANCH}: {branch}", f"{DIFFSTAT}: {diffstat(stat)}", f"{COMMIT}: {git(repo, 'rev-parse', '--short', commit)}"]
    return [f"{WORKTREE}: {git(repo, 'rev-parse', '--show-toplevel')}", *lines]
