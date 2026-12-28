from __future__ import annotations

import ast
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import IO

from quality import QualityError
from quality.adapters import refuse_inside
from quality.environment import (
    COMMAND_KEYS,
    enclosing_roots,
    silencing,
    trusted_worktree,
    validated_path,
    with_overrides,
)
from quality.process import started
from quality.repo import hardened_env

HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
OWN_TREE = "--ignore-submodules=dirty"
SEEN = [
    ("core.fsmonitor", "false"),
    ("core.commitGraph", "false"),
    ("core.checkStat", "default"),
    ("core.ignoreCase", "false"),
    ("core.trustctime", "true"),
    ("sparse.expectFilesOutsideOfPatterns", "false"),
]
OPTIONS = (
    "--submodule=short",
    "--inter-hunk-context=0",
    "--no-color",
    "--no-ext-diff",
    "--no-textconv",
    "--find-renames",
    "--unified=0",
    "--src-prefix=a/",
    "--dst-prefix=b/",
)
QUIET = [
    ("core.fsmonitor", "false"),
    ("core.hooksPath", os.devnull),
    ("diff.autoRefreshIndex", "false"),
    ("safe.bareRepository", "explicit"),
]
ANY_REPOSITORY = [("safe.bareRepository", "all")]
MOVING = ("GIT_CONFIG", "GIT_DIFF_OPTS", "GIT_EXTERNAL_DIFF")
NO_COUNT = ("GIT_CONFIG_COUNT", "")
QUOTED = ("-c", "core.quotepath=true")
TOLD = 4096


class DiffError(RuntimeError):
    pass


def revisions(staged: bool, base: str | None) -> list[str]:
    """
    Args:
        staged: True compares the index, False the working tree.
        base: The revision compared against; None compares against HEAD.

    Returns:
        The git diff arguments that select those two sides; the index against
        HEAD is `--cached` alone, so an unborn branch diffs its index against
        the empty tree.

    Raises:
        DiffError: base starts with `-`, so git would read it as an option.
    """
    if base is not None and base.startswith("-"):
        raise DiffError(f"not a revision: {base!r}")
    if staged:
        return ["--cached"] if base is None else ["--cached", base]
    return ["HEAD"] if base is None else [base]


def resolved(repo: Path) -> tuple[str, str]:
    """
    Args:
        repo: Directory git runs in.

    Returns:
        PATH with absolute entries only and the git it names, which lies
        outside that repository, as open_repository resolves it.

    Raises:
        DiffError: PATH is not set or names no git, or the git it names lies
            inside the repository.
    """
    try:
        path = validated_path(os.environ)
        program = shutil.which("git", path=path)
        if program is None:
            raise DiffError("missing tool: git")
        refuse_inside(program, "git", enclosing_roots(str(repo)))
    except QualityError as error:
        raise DiffError(str(error)) from None
    return path, program


def own_env() -> dict:
    """
    Returns:
        The caller's environment for a git that keeps the caller's settings,
        with QUIET above every config file: it starts no hook file and no
        fsmonitor, leaves the index as it is and opens no git directory
        whose files merely lie in a tree.
    """
    own = {name: value for name, value in os.environ.items() if name not in MOVING and (name, value) != NO_COUNT}
    return with_overrides({"GIT_CONFIG_COUNT": "0", **own, "GIT_OPTIONAL_LOCKS": "0"}, QUIET)


def quiet(repo: Path, args: tuple, env: dict, **options) -> subprocess.CompletedProcess:
    """
    Args:
        repo: Directory git runs in.
        args: The git command and its arguments; one that reads no file of
            the work tree, whose filter drivers only unfiltered() silences.
        env: own_env(), or a dict over it.
        options: More arguments for subprocess.run, such as input.

    Returns:
        What the git resolved() names printed, and its exit code.

    Raises:
        DiffError: As resolved().
    """
    path, program = resolved(repo)
    return subprocess.run([program, *args], cwd=repo, env={**env, "PATH": path}, capture_output=True, check=False, **options)


@contextmanager
def streamed(repo: Path, args: tuple, env: dict, asked: IO[bytes]) -> Iterator[IO[bytes]]:
    """
    Args:
        repo: Directory git runs in.
        args: The git command and its arguments, as quiet() takes them.
        env: own_env(), or a dict over it.
        asked: The file git reads as its standard input.

    Yields:
        What the git resolved() names prints, while it prints it.

    Raises:
        DiffError: As resolved(), or git does not start, or exits non-zero
            once all is read, told with the first TOLD bytes of its reason.
    """
    path, program = resolved(repo)
    with tempfile.TemporaryFile() as reason:
        try:
            running = started([program, *args], str(repo), {**env, "PATH": path}, (asked, subprocess.PIPE, reason))
        except QualityError as error:
            raise DiffError(str(error)) from None
        with running:
            yield running.stdout
        if running.returncode != 0:
            reason.seek(0)
            raise DiffError(f"git {command(args)}: {reason.read(TOLD).decode('utf-8', 'replace').strip()}")


def git(repo: Path, *args: str) -> str:
    return text(succeeded(quiet(repo, args, own_env()), args))


def toplevel(folder: Path, printed: str) -> Path:
    """
    Args:
        folder: A directory.
        printed: What `git rev-parse --show-toplevel` printed in it.

    Returns:
        The top level of the work tree that holds folder.

    Raises:
        DiffError: The repository's own config names another work tree than
            the one its .git lies in, whose files would be read in its place.
    """
    root, here = Path(printed.removesuffix("\n")), folder.resolve()
    if root.resolve() != next((place for place in (here, *here.parents) if (place / ".git").exists()), None):
        raise DiffError(f"git takes {root} for the work tree of {folder}: unset core.worktree in its config")
    return root


def unfiltered(program: str, repo: Path, args: tuple, env: dict) -> bytes:
    """
    Args:
        program: The git resolved() names.
        repo: Directory git runs in.
        args: The git command and its arguments.
        env: The environment git runs with.

    Returns:
        git's output, a name it quotes as unquote() reads it. git tells a
        changed file by its whole stat data whatever the config says, takes
        the tree of a commit from the commit and never from a commit graph, and
        gets silenced(), so reading the work tree runs no clean, process,
        hook or fsmonitor command the config names. git hands these
        overrides to no submodule, so a diff gets OWN_TREE and never
        enters one.

    Raises:
        DiffError: git exits non-zero or cannot start, such as when the
            filter overrides of a repository with very many drivers exceed
            the process environment limit.
    """
    if args[0] == "diff":
        args = ("diff", OWN_TREE, *args[1:])
    env = silenced(program, repo, with_overrides(env, SEEN))
    try:
        result = subprocess.run([program, *QUOTED, *args], cwd=repo, env=env, capture_output=True, check=False)
    except OSError as error:
        raise DiffError(f"git {args[0]}: {error}") from error
    return succeeded(result, args)


def isolated(repo: Path, args: tuple, inherited: dict) -> bytes:
    """
    Args:
        repo: Directory git runs in.
        args: The git command and its arguments.
        inherited: Environment whose git location variables pass to git.

    Returns:
        The unfiltered() output with repo.hardened_env: git neither fetches
        lazily nor follows replace objects. Another user's work tree is
        trusted only when repo is its exact root, as review trusts it.

    Raises:
        DiffError: As unfiltered(), or git is not resolved().
    """
    path, program = resolved(repo)
    return unfiltered(program, repo, args, hardened_env(path, inherited, trusted_worktree(str(repo))))


def isolated_git(repo: Path, *args: str) -> str:
    """
    Args:
        repo: Directory git runs in.
        args: The git command and its arguments.

    Returns:
        The text() isolated() gives for the repository at repo alone, with
        nothing inherited: no GIT_DIR may point it at another repository.

    Raises:
        DiffError: As isolated(), or a name git prints is no UTF-8.
    """
    return text(isolated(repo, args, {}))


def origin_git(repo: Path, *args: str) -> str:
    """
    Args:
        repo: The repository a clone's origin names on this machine.
        args: The git command and its arguments.

    Returns:
        What isolated_git() gives, for a bare repository too.

    Raises:
        DiffError: As isolated_git().
    """
    path, program = resolved(repo)
    env = with_overrides(hardened_env(path, {}, trusted_worktree(str(repo))), ANY_REPOSITORY)
    return text(unfiltered(program, repo, args, env))


def silenced(program: str, repo: Path, env: dict) -> dict:
    """
    Args:
        program: The git resolved() names.
        repo: Directory git runs in.
        env: The environment git runs with.

    Returns:
        A copy of env with the overrides silencing() gives for the config of
        the repository, its includes followed.

    Raises:
        DiffError: git config fails other than by finding no key.
    """
    args = ("config", "--includes", "--null", "--name-only", "--get-regexp", COMMAND_KEYS)
    result = subprocess.run([program, *args], cwd=repo, env=env, capture_output=True, check=False)
    return env if result.returncode == 1 else with_overrides(env, silencing(succeeded(result, args)))


def command(args: tuple) -> str:
    """
    Returns:
        The git command args start, whatever -c settings stand before it.
    """
    return next(arg for arg in args if arg != "-c" and "=" not in arg)


def succeeded(result: subprocess.CompletedProcess, args: tuple) -> bytes:
    if result.returncode != 0:
        raise DiffError(f"git {command(args)}: {result.stderr.decode('utf-8', 'replace').strip()}")
    return result.stdout


def named(name: bytes) -> str:
    """
    Args:
        name: A path or another name as git holds it.

    Returns:
        That name as text.

    Raises:
        DiffError: The name is no UTF-8. Text with replaced bytes would be
            the name of something else, so the name is told instead.
    """
    try:
        return name.decode("utf-8")
    except UnicodeDecodeError:
        raise DiffError(f"the name {repr(name)[1:]} is no UTF-8, rename what bears it") from None


def text(printed: bytes) -> str:
    """
    Args:
        printed: What git printed, names only.

    Returns:
        That text, each name as named() has it.

    Raises:
        DiffError: A name is no UTF-8.
    """
    end = b"\0" if b"\0" in printed else b"\n"
    return end.decode().join(map(named, printed.split(end)))


def unquote(name: str) -> bytes:
    """
    Args:
        name: A path as git prints it in a diff header with QUOTED: plain
            ASCII, or C-quoted when it holds other bytes.

    Returns:
        The bytes of the path.
    """
    if name.startswith('"'):
        return ast.literal_eval(f"b{name}")
    return name.encode("utf-8")


def new_path(row: str) -> str | None:
    """
    Args:
        row: A `+++ ` header line of a diff with OPTIONS.

    Returns:
        The path on the new side, None for /dev/null.

    Raises:
        DiffError: The path is no UTF-8.
    """
    target = unquote(row[4:].removesuffix("\t"))
    return named(target[2:]) if target.startswith(b"b/") else None


def parse(diff: str) -> dict[str, set[int]]:
    """
    Args:
        diff: Output of git diff with OPTIONS.

    Returns:
        Each path on the new side to the 1-based numbers of the lines the
        diff adds there; a deleted file and a binary change add none.
    """
    added: dict[str, set[int]] = {}
    path, line, header = None, 0, False
    for row in diff.split("\n"):
        if row.startswith("diff "):
            path, header = None, True
        elif header and row.startswith("+++ "):
            path = new_path(row)
        elif row.startswith("@@"):
            header = False
            hunk = HUNK.match(row)
            if hunk:
                line = int(hunk.group(1))
            else:
                path = None
        elif path and not header and row.startswith("+"):
            added.setdefault(path, set()).add(line)
            line += 1
    return added


def added_lines(repo: Path, *, staged: bool, base: str | None) -> dict[str, set[int]]:
    """
    Args:
        repo: A directory inside the git work tree.
        staged: True diffs the index (`git diff --cached`), False the working
            tree; untracked files are in neither diff.
        base: The revision the diff starts from; None starts from HEAD.

    Returns:
        Each changed path, relative to the work tree root, to the 1-based
        numbers of the lines the diff adds there; an edit inside a
        submodule is none of them, and its work tree is never read. git
        leaves the index as it is and runs
        unfiltered() with the caller's own settings, such as core.autocrlf,
        and may fetch what a partial clone left out, unless the environment
        holds OFFLINE of quality.repo.

    Raises:
        DiffError: git fails, base starts with `-`, or a changed path is no
            UTF-8.
    """
    path, program = resolved(repo)
    args = ("diff", *OPTIONS, *revisions(staged, base), "--")
    return parse(unfiltered(program, repo, args, {**own_env(), "PATH": path}).decode("utf-8", "replace"))
