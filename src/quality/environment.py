import os
import shutil
from collections.abc import Callable
from pathlib import Path

from quality import QualityError, db
from quality.adapters import refuse_inside
from quality.process import run
from quality.repo import PASSED_VARIABLES, Repo, hardened_env

COMMAND_KEYS = r"^(filter|hook)\."
SILENT = {
    "filter": {"clean": "", "smudge": "", "process": "", "required": "false"},
    "hook": {"enabled": "false"},
}


def git_hardening(repository_env: dict) -> dict:
    """
    Args:
        repository_env: The environment the run's own git gets, from
            hardened_env.

    Returns:
        Its git variables, the configuration overrides among them, without
        the repository location ones, so a tool starting git on the target
        runs none of the commands the target's git config names.
    """
    return {key: value for key, value in repository_env.items() if key.startswith("GIT_") and key not in PASSED_VARIABLES}


def validated_path(environ: dict) -> str:
    """
    Args:
        environ: The caller's environment.

    Returns:
        PATH with absolute entries only.

    Raises:
        QualityError: PATH is not set.
    """
    raw = environ.get("PATH")
    if raw is None:
        raise QualityError("environment is missing key 'PATH'")
    return os.pathsep.join(entry for entry in raw.split(os.pathsep) if os.path.isabs(entry))


def outside(path_value: str, roots: list) -> list:
    """
    Args:
        path_value: A search path such as PATH.
        roots: Resolved directories of the target.

    Returns:
        Its absolute entries that lie in none of roots, where neither they
        nor a folder above them leads there by a link.
    """
    folders = [folder for folder in path_value.split(os.pathsep) if os.path.isabs(folder)]
    return [folder for folder in folders if not any(place.is_relative_to(root) for place in places(folder) for root in roots)]


def places(folder: str) -> set:
    """
    Returns:
        Where folder and each folder above it lead.
    """
    path = Path(os.path.abspath(folder))
    return {Path(os.path.realpath(place)) for place in (path, *path.parents)}


def from_outside(tool: str, repository: str, fetch: Callable) -> Callable:
    """
    Args:
        tool: The program fetch starts from PATH.
        repository: Root of the checked repository.
        fetch: A function without arguments.

    Returns:
        A function that calls fetch, or raises the QualityError of
        refuse_inside() when that program lies in the repository.
    """
    def fetched():
        found = shutil.which(tool, path=validated_path(os.environ))
        if found is not None:
            refuse_inside(found, tool, [Path(repository).resolve()])
        return fetch()
    return fetched


def tool_environment(path_value: str, home: Path, bundle: db.Bundle | None) -> dict:
    """
    Args:
        path_value: Validated PATH.
        home: Scratch directory every tool gets as HOME, cache and folder of scancode's temporary files.
        bundle: Vulnerability database of the deep tier, or None.

    Returns:
        The only environment tools see: Semgrep without metrics and version
        check, osv-scanner on the bundle, no proxy.
    """
    env = {
        "PATH": path_value,
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home),
        "XDG_CACHE_HOME": str(home),
        "SCANCODE_TEMP": str(home),
        "LC_ALL": "C.UTF-8",
        "PYTHONSAFEPATH": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "RUFF_NO_CACHE": "true",
        "SEMGREP_ENABLE_VERSION_CHECK": "0",
        "SEMGREP_SEND_METRICS": "off",
        "EIO_BACKEND": "posix",
    }
    if bundle is not None:
        env["OSV_SCANNER_LOCAL_DB_CACHE_DIRECTORY"] = str(bundle.osv_cache())
    return env


def enclosing_roots(cwd: str) -> list:
    """
    Args:
        cwd: Directory the check runs in.

    Returns:
        That directory and the nearest ancestor holding `.git`, found without
        git.
    """
    start = Path(cwd).resolve()
    marked = [path for path in (start, *start.parents) if (path / ".git").exists()]
    return [start, *marked[:1]]


def refuse_moved(root: str, folder: str, places: list) -> None:
    """
    Args:
        root: The work tree git names for folder.
        folder: The directory git ran in.
        places: Resolved directories that may be that work tree.

    Raises:
        QualityError: It is none of places, so the repository's own config
            names a work tree whose files would be read in its place, or the
            nearest .git is none git can use.
    """
    if Path(root).resolve() not in places:
        raise QualityError(f"git takes {root} for the work tree of {folder}: unset core.worktree in its config, or remove a .git there that is no repository")


def trusted_worktree(cwd: str) -> Path | None:
    """
    Args:
        cwd: Directory the check runs in.

    Returns:
        That directory when it holds `.git` itself, as git's one
        `safe.directory`; None otherwise and for a directory named `*`.
    """
    start = Path(cwd).resolve()
    if start.name == "*" or not (start / ".git").exists():
        return None
    return start


def open_repository(cwd: str, timeout: float, path_value: str, inherited: dict) -> Repo:
    """
    Args:
        cwd: Directory inside the work tree.
        timeout: Seconds each git command may take.
        path_value: Validated PATH git is resolved from.
        inherited: Environment whose git location variables pass to git.

    Returns:
        The repository, read by a git that lives outside it, its
        environment also silencing() every filter driver and every hook
        its config sets. Its root holds the `.git` nearest to cwd, is cwd
        itself where inherited names a GIT_DIR, and any directory where it
        names a GIT_WORK_TREE.

    Raises:
        QualityError: git is missing or resolves inside the target, or cwd is
            no git work tree or, as refuse_moved() tells, one of another
            directory.
    """
    git = shutil.which("git", path=path_value)
    if git is None:
        raise QualityError("missing tool: git")
    here, *holding = enclosing_roots(cwd)
    refuse_inside(git, "git", [here, *holding])
    env = hardened_env(os.pathsep.join(outside(path_value, [here, *holding])), inherited, trusted_worktree(cwd))
    repo = Repo.open(cwd, env, timeout, git)
    if "GIT_WORK_TREE" not in inherited:
        refuse_moved(repo.root, cwd, [here, *holding] if "GIT_DIR" in inherited else holding)
    refuse_inside(git, "git", [Path(repo.root).resolve()])
    return Repo(repo.root, with_overrides(env, command_overrides(repo)), timeout, git)


def silencing(printed: bytes) -> list:
    """
    Args:
        printed: The keys `git config --null --name-only --get-regexp` finds
            for COMMAND_KEYS.

    Returns:
        The overrides that empty the commands of each filter driver those
        keys name, lift its requirement, so git reads the file as it is
        instead of failing on the emptied command, and switch each hook off
        that the config itself names, which core.hooksPath does not reach.
        The names are decoded so that the environment hands git the same
        bytes back.
    """
    named = sorted({os.fsdecode(key).rpartition(".")[0] for key in printed.split(b"\0") if key})
    return [(f"{name}.{key}", value) for name in named for key, value in SILENT[name.partition(".")[0]].items()]


def command_overrides(repo: Repo) -> list:
    """
    Args:
        repo: The target, opened with the hardened environment.

    Returns:
        The overrides silencing() gives for the target's git config, so no
        filter driver and no hook it names ever runs; the keys are read by
        `git config`, which runs neither.

    Raises:
        QualityError: git could not read the config.
    """
    result = run([repo.git, "config", "-z", "--name-only", "--get-regexp", COMMAND_KEYS], repo.root, repo.env, repo.timeout)
    if result.code not in (0, 1):
        raise QualityError(f"git config failed with exit {result.code}")
    return silencing(result.stdout)


def with_overrides(env: dict, overrides: list) -> dict:
    """
    Args:
        env: An environment from hardened_env.
        overrides: (key, value) config pairs git applies above every config file.

    Returns:
        A copy of env that carries those overrides after its own.
    """
    start = int(env["GIT_CONFIG_COUNT"])
    keys = {f"GIT_CONFIG_KEY_{start + index}": key for index, (key, _) in enumerate(overrides)}
    values = {f"GIT_CONFIG_VALUE_{start + index}": value for index, (_, value) in enumerate(overrides)}
    return {**env, **keys, **values, "GIT_CONFIG_COUNT": str(start + len(overrides))}
