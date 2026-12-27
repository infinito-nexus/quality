import hashlib
import os
import subprocess
from pathlib import Path


def committed(path: Path, text: str) -> str:
    """
    Args:
        path: Directory to create as a git repository.
        text: Content of its one file, which also names its one commit.

    Returns:
        path as a string, a repository with that single commit.
    """
    path.mkdir()
    env = {"PATH": os.environ["PATH"], "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@e", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@e"}
    (path / "f").write_text(text)
    for args in (["init", "-q"], ["add", "f"], ["commit", "-qm", text]):
        subprocess.run(["git", *args], cwd=path, check=True, env=env)
    return str(path)


def submodule(outer: Path, name: str, mark: Path) -> Path:
    """
    Args:
        outer: A git repository with an identity to commit with.
        name: Folder of outer that becomes its checked-out submodule.
        mark: The file the submodule's clean filter creates once it runs.

    Returns:
        The submodule, which outer's one new commit pins, its one file
        edited since and under a filter driver of its own config.
    """
    inner = outer / name
    committed(inner, "one")
    for args in (["add", name], ["commit", "-qm", "submodule"]):
        subprocess.run(["git", *args], cwd=outer, check=True, capture_output=True)
    subprocess.run(["git", "config", "filter.inner.clean", f"touch '{mark}'; cat"], cwd=inner, check=True)
    (inner / ".git" / "info").mkdir(exist_ok=True)
    (inner / ".git" / "info" / "attributes").write_text("* filter=inner\n", encoding="utf-8")
    (inner / "f").write_text("two", encoding="utf-8")
    os.utime(inner / "f", (1, 1))
    return inner


def rename_in_index(repo: Path, held: bytes, other: bytes) -> None:
    """
    Args:
        repo: A git repository.
        held: Path its index holds.
        other: Path of the same length to put in its place, also one git
            itself refuses to add.
    """
    index = repo / ".git" / "index"
    body = index.read_bytes()[: -hashlib.sha1().digest_size].replace(held, other)
    index.write_bytes(body + hashlib.sha1(body).digest())


def left_out(repo: Path, env: dict, name: str, mark: Path) -> str:
    """
    Args:
        repo: A git repository.
        env: The environment of its git calls.
        name: A path its index holds and no commit does.
        mark: The file the repository's remote creates once git asks it.

    Returns:
        The id of the blob of name, missing now as in a partial clone, with
        the file itself.
    """
    found = subprocess.run(["git", "rev-parse", f":{name}"], cwd=repo, env=env, capture_output=True, text=True, check=True)
    blob = found.stdout.strip()
    for path in (repo / ".git/objects" / blob[:2] / blob[2:], repo / name):
        path.unlink()
    remote = {"url": str(repo), "promisor": "true", "uploadpack": f": >'{mark}'; false"}
    settings = {"core.repositoryformatversion": "1", "extensions.partialClone": "origin"} | {f"remote.origin.{key}": value for key, value in remote.items()}
    for key, value in settings.items():
        subprocess.run(["git", "config", key, value], cwd=repo, env=env, check=True)
    return blob


class GitCase:
    """
    Attributes:
        repo: the fixture repository, set by the test's setUp.
        env: the environment of every git call, set there too.
    """

    def git(self, *args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=self.repo, env=self.env, capture_output=True, text=True, check=True
        ).stdout

    def write(self, files: dict[str, str]) -> None:
        for name, text in files.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def commit(self, files: dict[str, str]) -> None:
        self.write(files)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")
