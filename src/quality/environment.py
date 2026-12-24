import os
import shutil
from pathlib import Path

from quality import QualityError, db
from quality.adapters import refuse_inside
from quality.process import run
from quality.repo import PASSED_VARIABLES, Repo, hardened_env

FILTER_KEYS = r"^filter\..+\.(clean|smudge|process|required)$"
NEUTRAL_FILTER = {"clean": "", "smudge": "", "process": "", "required": "false"}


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
        environment also emptying every filter driver its config sets.

    Raises:
        QualityError: git is missing or resolves inside the target, or cwd is
            no git work tree.
    """
    git = shutil.which("git", path=path_value)
    if git is None:
        raise QualityError("missing tool: git")
    refuse_inside(git, "git", enclosing_roots(cwd))
    env = hardened_env(path_value, inherited, trusted_worktree(cwd))
    repo = Repo.open(cwd, env, timeout, git)
    refuse_inside(git, "git", [Path(repo.root).resolve()])
    return Repo(repo.root, with_overrides(env, filter_overrides(repo)), timeout, git)


def filter_overrides(repo: Repo) -> list:
    """
    Args:
        repo: The target, opened with the hardened environment.

    Returns:
        Per command and per requirement a filter driver of the target's git
        config sets, the override that empties or lifts it, so neither a
        clean, smudge or process command of the target ever runs; the keys
        are read by `git config`, which runs no driver.

    Raises:
        QualityError: git could not read the config.
    """
    result = run([repo.git, "config", "-z", "--name-only", "--get-regexp", FILTER_KEYS], repo.root, repo.env, repo.timeout)
    if result.code not in (0, 1):
        raise QualityError(f"git config failed with exit {result.code}")
    keys = [os.fsdecode(key) for key in result.stdout.split(b"\0") if key]
    return [(key, NEUTRAL_FILTER[key.rsplit(".", 1)[1]]) for key in keys]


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
